"""
data_pipeline.py - STEP 1
===========================
Reads the three Project CCHAIN files, cleans them, joins weather to disease, finds
outbreak weeks and weather-to-disease delays, and saves everything the web app needs
(CSV files, an SQLite database and a data-quality report).

Run:   python data_pipeline.py     (takes about 30 seconds)
"""
# [CELL 0] IMPORTS, SETTINGS AND HELPERS
# Objective: everything the cells below share: libraries, the notes shown to readers, and a
# helper that prints each cell's header. (The error type and the log that remembers every
# check and every fix are in models_oop.py, cell [OOP 2].)
import json
import shutil
import sqlite3
import sys
import textwrap
import time
from datetime import datetime

import numpy as np
import pandas as pd

import config
from models_oop import ClimateAnalyticsMath, PipelineError, QualityLog, pipeline_logger

CLIMATE_KEYS = list(config.CLIMATE_VARS)      # rain_mm, tave, tmax, tmin, heat_index, ...

EXPECTED_COLUMNS = {
    "disease": ["date", "adm3_pcode", "disease_common_name", "case_total"],
    "location": ["adm1_en", "adm2_en", "adm3_en", "adm3_pcode", "adm4_pcode", "brgy_total_area"],
    "climate": ["adm3_pcode", "date", "n_barangays"] + config.CLIMATE_RAW_COLUMNS,
}

# Things a reader of the dashboard must know. Saved in the quality report and shown on the page.
LIMITATIONS = [
    "Case counts are raw. The files contain no population numbers, so a bigger city naturally reports "
    "more cases. Compare a city with its own history, not with another city.",
    "A zero can mean no cases or no report. The file cannot tell the two apart.",
    "Two Mondays, 31 Dec 2012 and 1 Jan 2018, are missing from every series, so each year has exactly 52 "
    "weeks. We leave them out instead of inventing numbers, and we do not know whether their cases were "
    "added to the following week.",
    "Rotaviral enteritis is only tracked from 2015 and chikungunya from 2016. Earlier weeks are "
    "missing, not zero.",
    "City weather is the plain average of all of the city's barangays. It is not weighted by population.",
    "Weeks are dated on Mondays. We treat each date as the first day of a Monday-to-Sunday week. The "
    "documentation does not say whether the date marks the start or the end of the reporting week, so "
    "the best delay could shift by about one week if it marks the end.",
    "A rank correlation shows that two things move together, not that one causes the other. Rain and "
    "many diseases both follow the seasons.",
    "The documentation does not list the units of wind, solar and UV radiation, so none are shown.",
    "The last week of 2022 has only 6 days of weather, so its weather values are left blank.",
    "These are reported cases that may be suspected, probable or confirmed. Real infections are likely higher.",
]


def banner(number, title):
    print(f"\n{'=' * 78}\n[CELL {number}] {title}\n{'=' * 78}")


# [CELL 1] ANALYSIS SETTINGS
# Objective: print the numbers that drive the analysis, and stop at once if they make no
# sense (for example a "critical" level that is lower than the "elevated" level).
@pipeline_logger
def show_settings():
    banner(1, "ANALYSIS SETTINGS")
    if not 0 < config.Z_ELEVATED < config.Z_CRITICAL:
        raise PipelineError("In config.py, Z_ELEVATED must be above 0 and below Z_CRITICAL.")
    if config.MIN_ALERT_CASES < 1 or config.MAX_LAG_WEEKS < 1:
        raise PipelineError("In config.py, MIN_ALERT_CASES and MAX_LAG_WEEKS must be at least 1.")
    print(f"  Elevated week : z of {config.Z_ELEVATED} or more")
    print(f"  Critical week : z of {config.Z_CRITICAL} or more")
    print(f"  Minimum cases : {config.MIN_ALERT_CASES} before a week can be flagged")
    print(f"  Delay window  : weather from 0 to {config.MAX_LAG_WEEKS} weeks earlier")


# [CELL 2] LOAD THE THREE FILES
# Objective: read each CSV and stop with a clear message if a file is missing, empty
# or does not have the columns we need.
def read_table(path, name, hint=""):
    try:
        table = pd.read_csv(path)
    except FileNotFoundError:
        raise PipelineError(f"{path.name} was not found in {path.parent}. {hint}")
    except pd.errors.EmptyDataError:
        raise PipelineError(f"{path.name} is empty.")
    missing = [column for column in EXPECTED_COLUMNS[name] if column not in table.columns]
    if missing:
        raise PipelineError(f"{path.name} is missing the columns {missing}.")
    print(f"  {path.name:<28} {len(table):>9,} rows x {table.shape[1]:>2} columns")
    return table


@pipeline_logger
def load_tables():
    banner(2, "LOAD THE THREE FILES")
    disease = read_table(config.DISEASE_CSV, "disease", "Download it from the Kaggle page (see README).")
    location = read_table(config.LOCATION_CSV, "location", "Download it from the Kaggle page (see README).")
    climate = read_table(config.CLIMATE_CITY_CSV, "climate",
                         "Create it first with: python prepare_climate.py --download")
    return disease, location, climate


# [CELL 3] CLEAN THE DISEASE TABLE
# Objective: make sure every row is one valid (city, disease, week) count, using plain names.
@pipeline_logger
def clean_disease(raw, log):
    banner(3, "CLEAN THE DISEASE TABLE")
    table = raw.rename(columns={"adm3_pcode": "city_code", "date": "week_start",
                                "case_total": "cases", "disease_common_name": "raw_name"})
    table = table[["city_code", "week_start", "raw_name", "cases"]].copy()
    table["week_start"] = pd.to_datetime(table["week_start"], errors="coerce")

    # 1) a case count cannot be missing, negative, or a date we cannot read
    invalid = table["cases"].isna() | (table["cases"] < 0) | table["week_start"].isna()
    log.action(f"Removed {int(invalid.sum())} rows with a missing/negative case count or an unreadable date")
    table = table[~invalid]

    # 2) translate the source spelling into our short names (and refuse anything unexpected)
    unknown = set(table["raw_name"]) - set(config.DISEASE_SLUG_BY_SOURCE_NAME)
    if unknown:
        raise PipelineError(f"Unknown disease names in the file: {sorted(unknown)}")
    table["disease"] = table["raw_name"].map(config.DISEASE_SLUG_BY_SOURCE_NAME)
    if "CHIKUNGUYA VIRAL DISEASE" in set(table["raw_name"]):
        log.action("Renamed the source's misspelled 'CHIKUNGUYA VIRAL DISEASE' to 'Chikungunya'")

    # 3) one row per city + disease + week
    before = len(table)
    table = table.drop_duplicates(["city_code", "disease", "week_start"])
    log.action(f"Removed {before - len(table)} duplicate (city, disease, week) rows")

    # 4) our weekly weather join relies on every week starting on a Monday
    log.check("every week starts on a Monday", (table["week_start"].dt.day_of_week == 0).all())
    table["cases"] = table["cases"].astype(int)
    table["year"] = table["week_start"].dt.year
    table["month"] = table["week_start"].dt.month          # month of the week's Monday

    # 5) gaps: list the Mondays that are absent inside each disease's run. We leave them as
    #    gaps and never fill them with zeros, because "no row" is not the same as "no cases".
    gaps = set()
    for slug, group in table.groupby("disease"):
        run = pd.date_range(group["week_start"].min(), group["week_start"].max(), freq="7D")
        gaps |= set(run.difference(group["week_start"].unique()).strftime("%Y-%m-%d"))
    gaps = sorted(gaps)
    log.action(f"Found {len(gaps)} Mondays missing from the file ({', '.join(gaps)}). Left as gaps, not filled")

    # 6) the file holds exactly 52 weeks per year, so yearly totals are fair to compare
    weeks_per_year = table.groupby(["disease", "city_code", "year"]).size()
    log.check("every city, disease and year has exactly 52 weeks", (weeks_per_year == 52).all(),
              f"{weeks_per_year.shape[0]} city-disease-years")

    for slug in config.DISEASES:
        rows = table[table["disease"] == slug]
        print(f"  {slug:<14} {rows['week_start'].min().date()} to {rows['week_start'].max().date()} "
              f"{int(rows['cases'].sum()):>8,} cases")
    return table.sort_values(["disease", "city_code", "week_start"]).reset_index(drop=True)


# [CELL 4] BUILD THE CITY TABLE
# Objective: one tidy row per city (name, province, region, number of barangays, area).
@pipeline_logger
def build_city_table(location, disease, climate, log):
    banner(4, "BUILD THE CITY TABLE")
    cities = (location.groupby(["adm3_pcode", "adm3_en", "adm2_en", "adm1_en"], as_index=False)
              .agg(barangays=("adm4_pcode", "nunique"), area_km2=("brgy_total_area", "sum")))
    cities.columns = ["city_code", "full_name", "province", "region", "barangays", "area_km2"]
    cities["city_name"] = cities["full_name"].str.replace(r"^City of | City$", "", regex=True)
    cities["area_km2"] = cities["area_km2"].round(1)
    cities = cities.sort_values("city_name").reset_index(drop=True)
    log.check("every city in the disease table is in location.csv", set(disease["city_code"]) <= set(cities["city_code"]))
    log.check("every city in the climate table is in location.csv", set(climate["adm3_pcode"]) <= set(cities["city_code"]))
    print(cities[["city_name", "province", "barangays", "area_km2"]].to_string(index=False))
    return cities


# [CELL 5] DAILY WEATHER -> WEEKLY WEATHER
# Objective: disease is counted per week, weather per day. Put them on the same footing
# by grouping each city's days into the same Monday-to-Sunday weeks (rain is added up,
# everything else is averaged).
@pipeline_logger
def make_weekly_climate(climate, log):
    banner(5, "DAILY WEATHER -> WEEKLY WEATHER")
    climate = climate.rename(columns={"adm3_pcode": "city_code"})
    climate["date"] = pd.to_datetime(climate["date"])
    climate["week_start"] = climate["date"] - pd.to_timedelta(climate["date"].dt.day_of_week, unit="D")
    rules = {key: (spec["raw"], spec["how"]) for key, spec in config.CLIMATE_VARS.items()}
    weekly = climate.groupby(["city_code", "week_start"]).agg(**rules, n_days=("date", "count")).reset_index()
    # a week with fewer than 7 days of weather would under-count rain, so blank it instead
    partial = weekly["n_days"] < 7
    weekly.loc[partial, CLIMATE_KEYS] = np.nan
    log.action(f"Blanked the weather of {int(partial.sum())} partial weeks "
               f"(the first and last week of the record, per city)")
    log.check("every city has the same number of weeks", weekly.groupby("city_code").size().nunique() == 1,
              f"{weekly.groupby('city_code').size().iloc[0]} weeks each")
    print(weekly.head(3).to_string(index=False, float_format="{:.2f}".format))
    return weekly


# [CELL 6] JOIN DISEASE AND WEATHER
# Objective: attach each city-week's weather to its disease count (a "left join": every
# disease row is kept, and must find exactly one weather row).
@pipeline_logger
def join_disease_and_weather(disease, weekly_climate, log):
    banner(6, "JOIN DISEASE AND WEATHER")
    panel = disease.merge(weekly_climate.drop(columns="n_days"), on=["city_code", "week_start"],
                          how="left", validate="many_to_one")
    log.check("the join kept every disease row", len(panel) == len(disease), f"{len(panel):,} rows")
    blank_rows = int(panel[CLIMATE_KEYS].isna().any(axis=1).sum())
    last_week = panel["week_start"].max()
    log.check("the only weeks without weather are the last week of 2022",
              panel.loc[panel[CLIMATE_KEYS].isna().any(axis=1), "week_start"].eq(last_week).all(),
              f"{blank_rows} rows")
    return panel


# [CELL 7] ADD THE "ALL 12 CITIES" ROWS
# Objective: build one extra series per disease for the 12 cities together
# (cases are added up, weather is averaged across the cities).
@pipeline_logger
def add_all_cities(panel, weekly_climate, log):
    banner(7, 'ADD THE "ALL 12 CITIES" ROWS')
    totals = panel.groupby(["disease", "week_start", "year", "month"], as_index=False)["cases"].sum()
    average_weather = weekly_climate.groupby("week_start")[CLIMATE_KEYS].mean().reset_index()
    everything = totals.merge(average_weather, on="week_start", how="left", validate="many_to_one")
    everything["city_code"] = config.ALL_CITIES
    cities_per_week = panel.groupby(["disease", "week_start"]).size()
    log.check("every disease-week has all 12 cities", (cities_per_week == 12).all())
    combined = pd.concat([panel, everything], ignore_index=True)
    print(f"  panel: {len(panel):,} city rows + {len(everything):,} 'ALL' rows = {len(combined):,}")
    return combined


# [CELL 8] OUTBREAK DETECTION
# Objective: flag weeks that are unusually high for that city and disease.
# z-score = how many standard deviations a week is above the city's own average.
# This is vectorized: one calculation for all 82,000 rows instead of a Python loop.
@pipeline_logger
def detect_outbreaks(panel):
    banner(8, "OUTBREAK DETECTION")
    series = panel.groupby(["city_code", "disease"])["cases"]
    panel["mean_cases"] = series.transform("mean")
    panel["std_cases"] = series.transform("std")                  # sample SD, like Lab 7
    safe_std = np.where(panel["std_cases"] > 0, panel["std_cases"], 1.0)   # Lab 7 Task 10: never divide by 0
    panel["z_score"] = ((panel["cases"] - panel["mean_cases"]) / safe_std).round(3)
    enough_cases = panel["cases"] >= config.MIN_ALERT_CASES
    panel["alert"] = np.select(
        [enough_cases & (panel["z_score"] >= config.Z_CRITICAL),
         enough_cases & (panel["z_score"] >= config.Z_ELEVATED)],
        ["critical", "elevated"], default="normal")
    city_rows = panel[panel["city_code"] != config.ALL_CITIES]
    counts = (city_rows.groupby(["disease", "alert"]).size().unstack(fill_value=0)
              .reindex(index=list(config.DISEASES), columns=["elevated", "critical"], fill_value=0))
    print(f"  Rule: z >= {config.Z_ELEVATED} elevated, z >= {config.Z_CRITICAL} critical, "
          f"and at least {config.MIN_ALERT_CASES} cases.\n  City-weeks flagged:")
    print(counts.to_string())
    return panel


# [CELL 9] HOW MANY WEEKS DOES WEATHER LEAD DISEASE?
# Objective: for every weather variable, compare this week's cases with the weather
# 0, 1, 2 ... 12 weeks EARLIER. The lag with the strongest match hints at the delay.
# We use Spearman rank correlation: it compares rankings instead of raw numbers,
# so a few giant epidemic weeks cannot dominate the answer.
@pipeline_logger
def lag_correlations(panel, weekly_climate, log):
    banner(9, "HOW MANY WEEKS DOES WEATHER LEAD DISEASE?")
    weather = {city: group.set_index("week_start")[CLIMATE_KEYS].sort_index()
               for city, group in weekly_climate.groupby("city_code")}
    weather[config.ALL_CITIES] = weekly_climate.groupby("week_start")[CLIMATE_KEYS].mean().sort_index()
    # shifting by "lag rows" only means "lag weeks" if no week is missing in between
    one_week = pd.Timedelta(days=7)
    consecutive = all((table.index.to_series().diff().dropna() == one_week).all() for table in weather.values())
    log.check("every weather series has consecutive weeks", consecutive, f"{len(weather)} series")
    rows = []
    for (city, disease), group in panel.groupby(["city_code", "disease"]):
        cases = group.set_index("week_start")["cases"].sort_index()
        if cases.nunique() < 2:                                   # all-zero series have nothing to correlate
            continue
        for lag in range(config.MAX_LAG_WEEKS + 1):
            earlier = weather[city].shift(lag).reindex(cases.index)   # weather from `lag` weeks before
            aligned = earlier.assign(cases=cases).dropna()            # only weeks where both sides exist
            ranked = aligned.rank()                                   # swap every value for its rank (ties share)
            rho = ranked[CLIMATE_KEYS].corrwith(ranked["cases"])      # ordinary correlation of ranks = Spearman
            for key in CLIMATE_KEYS:
                if pd.notna(rho[key]):                                # a constant column has no correlation
                    rows.append((city, disease, key, lag, round(float(rho[key]), 3), len(aligned)))
    table = pd.DataFrame(rows, columns=["city_code", "disease", "climate_var", "lag_weeks", "rho", "n_weeks"])
    print(f"  {len(table):,} correlations from {table.groupby(['city_code', 'disease']).ngroups} series")
    return table


# [CELL 10] ONE-LINE INSIGHT PER DISEASE
# Objective: boil the 12-city results down to the facts you would say out loud, and
# measure the one pattern a reader will spot at once: the drop in 2020 and 2021.
def covid_years_note(panel):
    """Measure how many diseases fall below half of their usual yearly total in 2020 and 2021,
    and return one sentence for the limitations list. Measured, not assumed."""
    yearly = (panel[panel["city_code"] == config.ALL_CITIES]
              .groupby(["disease", "year"])["cases"].sum().unstack())
    usual = yearly.drop(columns=[2020, 2021]).median(axis=1)     # the median of all the other years
    low_2020 = yearly[2020] < usual / 2
    low_2021 = low_2020 & (yearly[2021] < usual / 2)
    steady = [config.DISEASES[slug]["label"] for slug in config.DISEASES if not low_2020[slug]]
    return (f"In 2020, {int(low_2020.sum())} of the {len(low_2020)} diseases fall below half of their usual yearly total "
            f"(the median of the other years), and {int(low_2021.sum())} of those are still below half in 2021. "
            f"The file does not say why. The COVID-19 pandemic is one possible reason, but this data cannot confirm it. "
            f"These do not drop: {', '.join(steady)}.")


@pipeline_logger
def summarize_diseases(panel, lags):
    banner(10, "ONE-LINE INSIGHT PER DISEASE")
    everything = panel[panel["city_code"] == config.ALL_CITIES]
    cities_only = panel[panel["city_code"] != config.ALL_CITIES]
    rows = []
    for slug, spec in config.DISEASES.items():
        one = everything[everything["disease"] == slug]
        yearly = one.groupby("year")["cases"].sum()
        monthly = one.groupby("month")["cases"].mean()
        found = lags[(lags["city_code"] == config.ALL_CITIES) & (lags["disease"] == slug)]
        rain = found[found["climate_var"] == "rain_mm"]
        best_any = found.loc[found["rho"].abs().idxmax()]
        best_rain = rain.loc[rain["rho"].abs().idxmax()]
        rows.append({
            "disease": spec["label"], "total_cases": int(one["cases"].sum()),
            "peak_year": int(yearly.idxmax()), "peak_month": int(monthly.idxmax()),
            "critical_city_weeks": int(((cities_only["disease"] == slug) & (cities_only["alert"] == "critical")).sum()),
            "rain_best_lag_weeks": int(best_rain["lag_weeks"]), "rain_rank_corr": float(best_rain["rho"]),
            "strongest_variable": config.CLIMATE_VARS[best_any["climate_var"]]["label"],
            "strongest_lag_weeks": int(best_any["lag_weeks"]), "strongest_rank_corr": float(best_any["rho"]),
        })
    insights = pd.DataFrame(rows)
    print(insights[["disease", "total_cases", "peak_year", "peak_month", "critical_city_weeks"]].to_string(index=False))
    print()          # two narrower tables read better than one very wide one
    print(insights[["disease", "rain_best_lag_weeks", "rain_rank_corr", "strongest_variable",
                    "strongest_lag_weeks", "strongest_rank_corr"]].to_string(index=False))
    note = covid_years_note(panel)
    print("\n" + textwrap.fill(f"NOTE: {note}", width=100, initial_indent="  ", subsequent_indent="  "))
    return insights, note


# [CELL 11] SAVE THE RESULTS
# Objective: write CSV files (for people) and an SQLite database (for the web app).
# The database is rebuilt from scratch each run, and a copy is kept in backup/.
WEEKLY_COLUMNS = (["city_code", "disease", "week_start", "year", "month", "cases", "z_score", "alert"] + CLIMATE_KEYS)

SCHEMA = """
CREATE TABLE cities (
    city_code TEXT PRIMARY KEY, city_name TEXT NOT NULL, full_name TEXT NOT NULL,
    province TEXT, region TEXT, barangays INTEGER, area_km2 REAL);
CREATE TABLE diseases (
    slug TEXT PRIMARY KEY, label TEXT NOT NULL, group_name TEXT, blurb TEXT,
    first_week TEXT, last_week TEXT, first_year INTEGER, last_year INTEGER, total_cases INTEGER);
CREATE TABLE weekly (
    city_code TEXT NOT NULL, disease TEXT NOT NULL, week_start TEXT NOT NULL,
    year INTEGER NOT NULL, month INTEGER NOT NULL, cases INTEGER NOT NULL,
    z_score REAL, alert TEXT NOT NULL,
    rain_mm REAL, tave REAL, tmax REAL, tmin REAL, heat_index REAL, rh REAL,
    wind_speed REAL, solar_rad REAL, uv_rad REAL,
    PRIMARY KEY (city_code, disease, week_start));
CREATE INDEX idx_weekly_disease_year ON weekly (disease, year);
CREATE TABLE lag_corr (
    city_code TEXT NOT NULL, disease TEXT NOT NULL, climate_var TEXT NOT NULL,
    lag_weeks INTEGER NOT NULL, rho REAL, n_weeks INTEGER,
    PRIMARY KEY (city_code, disease, climate_var, lag_weeks));
"""


def disease_catalogue(panel):
    """One row per disease: label, text, and the weeks it covers."""
    everything = panel[panel["city_code"] == config.ALL_CITIES]
    rows = []
    for slug, spec in config.DISEASES.items():
        one = everything[everything["disease"] == slug]
        rows.append({"slug": slug, "label": spec["label"], "group_name": spec["group"], "blurb": spec["blurb"],
                     "first_week": one["week_start"].min().strftime("%Y-%m-%d"),
                     "last_week": one["week_start"].max().strftime("%Y-%m-%d"),
                     "first_year": int(one["year"].min()), "last_year": int(one["year"].max()),
                     "total_cases": int(one["cases"].sum())})
    return pd.DataFrame(rows)


@pipeline_logger
def save_results(panel, cities, lags, insights):
    banner(11, "SAVE THE RESULTS")
    for folder in (config.OUTPUT_DIR, config.BACKUP_DIR, config.INSTANCE_DIR):
        folder.mkdir(exist_ok=True)
    weekly = panel.copy()
    weekly["week_start"] = weekly["week_start"].dt.strftime("%Y-%m-%d")
    weekly[CLIMATE_KEYS] = weekly[CLIMATE_KEYS].round(2)
    weekly = weekly[WEEKLY_COLUMNS].sort_values(["disease", "city_code", "week_start"])
    catalogue = disease_catalogue(panel)
    # --- CSV files ---
    weekly.to_csv(config.OUTPUT_DIR / "weekly_panel.csv", index=False)
    lags.to_csv(config.OUTPUT_DIR / "lag_correlations.csv", index=False)
    cities.to_csv(config.OUTPUT_DIR / "cities.csv", index=False)
    insights.to_csv(config.OUTPUT_DIR / "disease_insights.csv", index=False)
    # --- SQLite database (Lab 11) ---
    if config.DB_PATH.exists():
        config.DB_PATH.unlink()
    with sqlite3.connect(config.DB_PATH) as conn:
        conn.executescript(SCHEMA)
        cities.to_sql("cities", conn, if_exists="append", index=False)
        catalogue.to_sql("diseases", conn, if_exists="append", index=False)
        weekly.to_sql("weekly", conn, if_exists="append", index=False)
        lags.to_sql("lag_corr", conn, if_exists="append", index=False)
    shutil.copy2(config.DB_PATH, config.BACKUP_DIR / "cchain_backup.db")     # Lab 6, Task 14
    for path in sorted(config.OUTPUT_DIR.iterdir()):
        print(f"  output/{path.name:<28} {path.stat().st_size / 1e6:6.2f} MB")
    print(f"  instance/{config.DB_PATH.name:<26} {config.DB_PATH.stat().st_size / 1e6:6.2f} MB (+ copy in backup/)")


# [CELL 12] VERIFY WHAT WAS SAVED
# Objective: re-open the database and prove nothing was lost or invented on the way.
@pipeline_logger
def verify_results(panel, disease_raw, log):
    banner(12, "VERIFY WHAT WAS SAVED")
    with sqlite3.connect(config.DB_PATH) as conn:
        saved = conn.execute("SELECT COUNT(*) FROM weekly").fetchone()[0]
        log.check("database row count matches the table in memory", saved == len(panel), f"{saved:,} rows")
        per_city = dict(conn.execute("SELECT disease, SUM(cases) FROM weekly WHERE city_code != ? GROUP BY disease",
                                     (config.ALL_CITIES,)).fetchall())
        per_all = dict(conn.execute("SELECT disease, SUM(cases) FROM weekly WHERE city_code = ? GROUP BY disease",
                                    (config.ALL_CITIES,)).fetchall())
    log.check("'ALL' rows equal the sum of the 12 cities, for every disease", per_city == per_all)
    raw_totals = (disease_raw.assign(disease=disease_raw["disease_common_name"].map(config.DISEASE_SLUG_BY_SOURCE_NAME))
                  .groupby("disease")["case_total"].sum().to_dict())
    log.check("database case totals equal the original CSV, for every disease",
              {k: int(v) for k, v in per_city.items()} == {k: int(v) for k, v in raw_totals.items()},
              f"{sum(raw_totals.values()):,} cases in both")
    # the NumPy rule in cell 8 and the Python rule in models_oop.py must agree on every row
    by_function = [ClimateAnalyticsMath.classify_outbreak(z, c) for z, c in zip(panel["z_score"], panel["cases"])]
    log.check("vectorized alert levels equal classify_outbreak() on every row", by_function == panel["alert"].tolist())


# [CELL 13] WRITE THE DATA-QUALITY REPORT
# Objective: keep a record of every check and every fix, for the README and for the web page.
# It is written last so that it includes the checks from cell 12 too.
@pipeline_logger
def write_quality_report(log, inputs, outputs, limitations, seconds):
    banner(13, "WRITE THE DATA-QUALITY REPORT")
    report = {
        "generated": datetime.now().isoformat(timespec="seconds"),
        "pipeline_seconds": round(seconds, 1),
        "inputs": inputs,
        "outputs": outputs,
        "settings": {"z_elevated": config.Z_ELEVATED, "z_critical": config.Z_CRITICAL,
                     "min_alert_cases": config.MIN_ALERT_CASES, "max_lag_weeks": config.MAX_LAG_WEEKS},
        "checks": log.checks,
        "cleaning_actions": log.actions,
        "limitations": limitations,
    }
    path = config.OUTPUT_DIR / "data_quality_report.json"
    path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(f"  {len(log.checks)} checks and {len(log.actions)} fixes written to output/{path.name}")


# [CELL 14] RUN EVERYTHING IN ORDER
# Objective: call cells 1 to 13 in order. If any check fails, stop and say why.
def main():
    started = time.perf_counter()
    log = QualityLog()
    try:
        show_settings()
        disease_raw, location, climate_raw = load_tables()
        disease = clean_disease(disease_raw, log)
        cities = build_city_table(location, disease, climate_raw, log)
        weekly_climate = make_weekly_climate(climate_raw, log)
        panel = join_disease_and_weather(disease, weekly_climate, log)
        panel = add_all_cities(panel, weekly_climate, log)
        panel = detect_outbreaks(panel)
        lags = lag_correlations(panel, weekly_climate, log)
        insights, covid_note = summarize_diseases(panel, lags)
        meta = json.loads(config.CLIMATE_META_JSON.read_text()) if config.CLIMATE_META_JSON.exists() else {}
        inputs = {"disease_rows": len(disease_raw), "location_rows": len(location),
                  "climate_city_day_rows": len(climate_raw), "climate_raw_barangay_rows": meta.get("raw_rows_read")}
        save_results(panel, cities, lags, insights)
        verify_results(panel, disease_raw, log)
        write_quality_report(log, inputs,
                             {"weekly_rows": len(panel), "lag_rows": len(lags), "cities": len(cities)},
                             LIMITATIONS + [covid_note], time.perf_counter() - started)
    except PipelineError as error:
        sys.exit(f"\nPIPELINE STOPPED: {error}")
    print(f"\nAll {len(log.checks)} checks passed. Finished in {time.perf_counter() - started:.1f}s. "
          f"Next step: python app.py")


if __name__ == "__main__":
    main()
