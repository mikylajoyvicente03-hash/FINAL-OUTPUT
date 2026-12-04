"""
app.py - STEP 2
=================
The web server. The browser asks questions ("dengue, Davao, 2015-2019, monthly"),
this file looks the answer up in the SQLite database that data_pipeline.py built,
and sends it back as JSON. The page itself (HTML, CSS, JavaScript) lives in
templates/ and static/.

Run:   python app.py     then open http://127.0.0.1:5000
"""
import json
import os
import sqlite3
from contextlib import closing

from flask import Flask, jsonify, render_template, request

import config
from models_oop import ClimateAnalyticsMath, DiseaseClimateRecord

app = Flask(__name__)
app.json.sort_keys = False                          # keep our key order in the JSON
app.config["SEND_FILE_MAX_AGE_DEFAULT"] = 0         # always send fresh CSS/JS while you are editing them
app.config["TEMPLATES_AUTO_RELOAD"] = True          # ...and a fresh index.html, without restarting the server

FREQUENCIES = ("weekly", "monthly", "yearly")


# [API 1] TALK TO THE DATABASE
# Objective: one small function runs every query. Values are never pasted into the SQL
# text; they go in through `params` (Lab 11: parameterized queries stop SQL injection).
class ApiError(Exception):
    """A problem we can explain to the browser (bad input, missing database)."""
    def __init__(self, message, status=400):
        super().__init__(message)
        self.message = message
        self.status = status


def query(sql, params=()):
    if not config.DB_PATH.exists():
        raise ApiError("Database not found. Run python data_pipeline.py first.", status=503)
    try:
        # mode=ro opens the file read-only, so the web app can never change the data
        with closing(sqlite3.connect(f"{config.DB_PATH.as_uri()}?mode=ro", uri=True)) as conn:
            conn.row_factory = sqlite3.Row
            return [dict(row) for row in conn.execute(sql, params)]
    except sqlite3.Error:
        app.logger.exception("database error")
        raise ApiError("The database could not be read.", status=500)


@app.errorhandler(ApiError)
def send_api_error(error):
    return jsonify({"error": error.message}), error.status


@app.errorhandler(404)
def not_found(_error):
    if request.path.startswith("/api/"):
        return jsonify({"error": "No such API address."}), 404
    return "Page not found.", 404


# [API 2] CHECK WHAT THE BROWSER ASKED FOR
# Objective: never trust the address bar. Every filter is checked against the real list of
# diseases, cities and weather variables before it touches a query.
def read_filters():
    diseases = {row["slug"]: row for row in query("SELECT slug, first_year, last_year FROM diseases")}
    disease = request.args.get("disease", "dengue")
    if disease not in diseases:
        raise ApiError(f"Unknown disease '{disease}'. Choose one of: {', '.join(diseases)}.")
    cities = {row["city_code"] for row in query("SELECT city_code FROM cities")} | {config.ALL_CITIES}
    city = request.args.get("city", config.ALL_CITIES)
    if city not in cities:
        raise ApiError(f"Unknown city code '{city}'.")
    climate = request.args.get("climate", "rain_mm")
    if climate not in config.CLIMATE_VARS:          # this check is what makes the f-string SQL below safe
        raise ApiError(f"Unknown climate variable '{climate}'. Choose one of: {', '.join(config.CLIMATE_VARS)}.")
    freq = request.args.get("freq", "weekly")
    if freq not in FREQUENCIES:
        raise ApiError(f"freq must be one of: {', '.join(FREQUENCIES)}.")
    try:
        year_from = int(request.args.get("year_from", diseases[disease]["first_year"]))
        year_to = int(request.args.get("year_to", diseases[disease]["last_year"]))
    except ValueError:
        raise ApiError("year_from and year_to must be whole numbers.")
    if year_from > year_to:
        raise ApiError("year_from must not be later than year_to.")
    year_from = max(year_from, diseases[disease]["first_year"])   # a disease cannot be shown before it was tracked
    year_to = min(year_to, diseases[disease]["last_year"])
    if year_from > year_to:                                       # the whole period was before/after coverage
        raise ApiError(f"No data in that period. {disease} covers "
                       f"{diseases[disease]['first_year']}-{diseases[disease]['last_year']}.")
    return {"disease": disease, "city": city, "climate": climate, "freq": freq,
            "year_from": year_from, "year_to": year_to}


def where_clause(f):
    """The WHERE part shared by most queries, and the values that go with it."""
    return ("disease = ? AND city_code = ? AND year BETWEEN ? AND ?",
            (f["disease"], f["city"], f["year_from"], f["year_to"]))


def rounded(values, digits=2):
    return [None if v is None else round(v, digits) for v in values]


# [API 3] THE PAGE AND ITS CATALOGUE
# Objective: "/" sends the page. "/api/meta" tells the page which diseases, cities and
# weather variables exist, plus the data-quality notes to show in the footer.
def credit_line():
    """The line in the page footer. Members and section only appear if config.py lists them."""
    parts = [", ".join(config.GROUP_MEMBERS), config.SECTION, "TUP Manila, COMPROG 1 final project"]
    return " · ".join(part for part in parts if part)


@app.route("/")
def home():
    return render_template("index.html")


@app.route("/api/meta")
def api_meta():
    order = list(config.DISEASES)
    diseases = sorted(query("SELECT * FROM diseases"), key=lambda row: order.index(row["slug"]))
    cities = query("SELECT city_code, city_name, full_name, province, region, barangays, area_km2 "
                   "FROM cities ORDER BY city_name")
    report_path = config.OUTPUT_DIR / "data_quality_report.json"
    report = json.loads(report_path.read_text(encoding="utf-8")) if report_path.exists() else {}
    return jsonify({
        "credit": credit_line(),
        "diseases": diseases,
        "cities": cities,
        "all_cities_code": config.ALL_CITIES,
        "climate": [{"key": key, "label": spec["label"], "unit": spec["unit"]}
                    for key, spec in config.CLIMATE_VARS.items()],
        "settings": {"z_elevated": config.Z_ELEVATED, "z_critical": config.Z_CRITICAL,
                     "min_alert_cases": config.MIN_ALERT_CASES, "max_lag_weeks": config.MAX_LAG_WEEKS},
        "quality": {"generated": report.get("generated"),
                    "checks_passed": sum(1 for c in report.get("checks", []) if c["passed"]),
                    "checks_total": len(report.get("checks", [])),
                    "cleaning_actions": report.get("cleaning_actions", []),
                    "limitations": report.get("limitations", []),
                    "inputs": report.get("inputs", {})},
    })


# [API 4] THE NUMBERS ABOVE THE CHARTS
# Objective: totals, the worst week, the worst year and how many weeks were flagged.
@app.route("/api/summary")
def api_summary():
    f = read_filters()
    where, params = where_clause(f)
    totals = query("SELECT COUNT(*) AS weeks, SUM(cases) AS total_cases, "
                   "SUM(alert != 'normal') AS flagged_weeks, SUM(alert = 'critical') AS critical_weeks "
                   f"FROM weekly WHERE {where}", params)[0]
    peak_week = query(f"SELECT week_start, cases FROM weekly WHERE {where} "
                      "ORDER BY cases DESC, week_start LIMIT 1", params)[0]
    worst_year = query(f"SELECT year, SUM(cases) AS cases FROM weekly WHERE {where} "
                       "GROUP BY year ORDER BY cases DESC, year LIMIT 1", params)[0]
    # the single strongest weather match (any variable, any delay), from the pipeline's cell 9
    link = query("SELECT climate_var, lag_weeks, rho FROM lag_corr WHERE disease = ? AND city_code = ? "
                 "ORDER BY ABS(rho) DESC, lag_weeks LIMIT 1", (f["disease"], f["city"]))
    strongest = {**link[0], "label": config.CLIMATE_VARS[link[0]["climate_var"]]["label"]} if link else None
    return jsonify({"filters": f, **totals,
                    "average_per_week": round(totals["total_cases"] / totals["weeks"], 1),
                    "peak_week": peak_week, "worst_year": worst_year, "strongest_link": strongest})


# [API 5] THE MAIN CHART
# Objective: cases and one weather variable over time, grouped by week, month or year.
@app.route("/api/timeseries")
def api_timeseries():
    f = read_filters()
    where, params = where_clause(f)
    column = f["climate"]                           # safe: validated against config.CLIMATE_VARS
    if f["freq"] == "weekly":
        sql = (f"SELECT week_start AS label, cases, alert, {column} AS climate FROM weekly "
               f"WHERE {where} ORDER BY week_start")
    elif f["freq"] == "monthly":
        sql = (f"SELECT year || '-' || printf('%02d', month) AS label, SUM(cases) AS cases, "
               f"AVG({column}) AS climate FROM weekly WHERE {where} GROUP BY year, month ORDER BY year, month")
    else:
        sql = (f"SELECT CAST(year AS TEXT) AS label, SUM(cases) AS cases, AVG({column}) AS climate "
               f"FROM weekly WHERE {where} GROUP BY year ORDER BY year")
    rows = query(sql, params)
    spec = config.CLIMATE_VARS[column]
    return jsonify({
        "filters": f,
        "climate_label": spec["label"], "climate_unit": spec["unit"],
        "labels": [r["label"] for r in rows],
        "cases": [r["cases"] for r in rows],
        "climate": rounded([r["climate"] for r in rows]),
        "alerts": [r["alert"] for r in rows] if f["freq"] == "weekly" else [],
    })


# [API 6] THE SEASON CHART
# Objective: the average week in each calendar month, to show when the season peaks.
@app.route("/api/seasonality")
def api_seasonality():
    f = read_filters()
    where, params = where_clause(f)
    rows = query(f"SELECT month, AVG(cases) AS avg_cases, AVG({f['climate']}) AS climate "
                 f"FROM weekly WHERE {where} GROUP BY month ORDER BY month", params)
    return jsonify({"filters": f,
                    "months": [r["month"] for r in rows],
                    "avg_cases": rounded([r["avg_cases"] for r in rows], 2),
                    "climate": rounded([r["climate"] for r in rows])})


# [API 7] THE CITY RANKING
# Objective: total cases per city, biggest first. The sorting is the Lab 5 selection sort.
@app.route("/api/cities")
def api_cities():
    f = read_filters()
    rows = query("SELECT w.city_code, c.city_name, SUM(w.cases) AS total_cases "
                 "FROM weekly w JOIN cities c ON c.city_code = w.city_code "
                 "WHERE w.disease = ? AND w.city_code != ? AND w.year BETWEEN ? AND ? "
                 "GROUP BY w.city_code, c.city_name",
                 (f["disease"], config.ALL_CITIES, f["year_from"], f["year_to"]))
    ranked, comparisons, swaps = ClimateAnalyticsMath.selection_sort_desc(rows, "total_cases")
    return jsonify({"filters": f, "cities": ranked, "comparisons": comparisons, "swaps": swaps})


# [API 8] THE WEATHER-DELAY CHART
# Objective: how strongly cases match the weather of 0, 1, 2 ... 12 weeks earlier.
# These numbers were worked out once by data_pipeline.py (cell 9) and are only read here.
@app.route("/api/lags")
def api_lags():
    f = read_filters()
    rows = query("SELECT lag_weeks, rho, n_weeks FROM lag_corr "
                 "WHERE disease = ? AND city_code = ? AND climate_var = ? ORDER BY lag_weeks",
                 (f["disease"], f["city"], f["climate"]))
    result = {"filters": f, "climate_label": config.CLIMATE_VARS[f["climate"]]["label"],
              "lags": [r["lag_weeks"] for r in rows], "rho": [r["rho"] for r in rows],
              "n_weeks": rows[0]["n_weeks"] if rows else 0,
              "max_lag": config.MAX_LAG_WEEKS, "best_lag": None}
    if rows:
        best = max(rows, key=lambda r: abs(r["rho"]))      # strongest match, positive or negative
        result["best_lag"] = best["lag_weeks"]
    return jsonify(result)


# [API 9] THE OUTBREAK TABLE
# Objective: the weeks with the highest z-score. Each row is a DiseaseClimateRecord object
# (Lab 9), which also writes its own one-line summary.
@app.route("/api/alerts")
def api_alerts():
    f = read_filters()
    try:
        limit = min(max(int(request.args.get("limit", 10)), 1), 50)
    except ValueError:
        raise ApiError("limit must be a whole number.")
    if f["city"] == config.ALL_CITIES:              # "all cities": list the single worst city-weeks
        city_test, city_value = "w.city_code != ?", config.ALL_CITIES
    else:
        city_test, city_value = "w.city_code = ?", f["city"]
    base = (f"FROM weekly w JOIN cities c ON c.city_code = w.city_code "
            f"WHERE w.disease = ? AND {city_test} AND w.year BETWEEN ? AND ? AND w.alert != 'normal'")
    params = (f["disease"], city_value, f["year_from"], f["year_to"])
    flagged = query(f"SELECT COUNT(*) AS n {base}", params)[0]["n"]
    rows = query(f"SELECT w.week_start, c.city_name, w.cases, w.z_score, w.rain_mm, w.tave {base} "
                 "ORDER BY w.z_score DESC, w.week_start LIMIT ?", params + (limit,))
    label = next(r["label"] for r in query("SELECT label FROM diseases WHERE slug = ?", (f["disease"],)))
    records = [DiseaseClimateRecord(r["week_start"], r["city_name"], label, r["cases"],
                                    r["z_score"], r["rain_mm"], r["tave"]) for r in rows]
    return jsonify({"filters": f, "flagged_total": flagged, "alerts": [rec.to_dict() for rec in records]})


# [API 10] START THE SERVER
# Objective: run the app. HOST and PORT can be changed without editing the file.
if __name__ == "__main__":
    if not config.DB_PATH.exists():
        raise SystemExit("Database not found. Run python data_pipeline.py first.")
    app.run(host=os.environ.get("HOST", "127.0.0.1"), port=int(os.environ.get("PORT", 5000)),
            debug=os.environ.get("FLASK_DEBUG") == "1")
