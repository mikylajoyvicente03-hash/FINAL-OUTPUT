"""
tests/test_data.py
==================
Checks the pipeline's numbers against an independent calculation in plain Python.
If both agree, the pandas code did what we think it did.

Run from the project folder:  python -m unittest discover -v
(the database must exist first: python data_pipeline.py)
"""
import contextlib
import csv
import io
import sqlite3
import statistics
import unittest
from collections import defaultdict
from datetime import date, timedelta

import config
from models_oop import ClimateAnalyticsMath, PipelineError, QualityLog


def setUpModule():
    if not config.DB_PATH.exists():
        raise unittest.SkipTest("Run python data_pipeline.py first.")


def query(sql, params=()):
    with sqlite3.connect(config.DB_PATH) as conn:
        return conn.execute(sql, params).fetchall()


def monday_of(iso):
    day = date.fromisoformat(iso)
    return day - timedelta(days=day.weekday())


def weekly_weather(column):
    """Weekly weather per city, rebuilt straight from the daily CSV with no pandas.
    Returns {city: {monday: value}} and leaves out weeks with fewer than 7 days."""
    days, total = defaultdict(int), defaultdict(float)
    with open(config.CLIMATE_CITY_CSV, encoding="utf-8") as f:
        for row in csv.DictReader(f):
            key = (row["adm3_pcode"], monday_of(row["date"]))
            days[key] += 1
            total[key] += float(row[column])
    result = defaultdict(dict)
    for (city, monday), n in days.items():
        if n == 7:
            result[city][monday] = total[(city, monday)]      # a weekly sum (rain)
    return result


def spearman(xs, ys):
    """Spearman = ordinary correlation of the ranks (tied values share their average rank)."""
    def ranks(values):
        order = sorted(range(len(values)), key=lambda i: values[i])
        out, i = [0.0] * len(values), 0
        while i < len(order):
            j = i
            while j + 1 < len(order) and values[order[j + 1]] == values[order[i]]:
                j += 1
            for k in range(i, j + 1):
                out[order[k]] = (i + j) / 2 + 1
            i = j + 1
        return out
    rx, ry = ranks(xs), ranks(ys)
    mx, my = statistics.fmean(rx), statistics.fmean(ry)
    covariance = sum((a - mx) * (b - my) for a, b in zip(rx, ry))
    return covariance / (sum((a - mx) ** 2 for a in rx) * sum((b - my) ** 2 for b in ry)) ** 0.5


class TestPipelineNumbers(unittest.TestCase):
    def test_case_totals_match_the_original_csv(self):
        raw = defaultdict(int)
        with open(config.DISEASE_CSV, encoding="utf-8") as f:
            for row in csv.DictReader(f):
                raw[config.DISEASE_SLUG_BY_SOURCE_NAME[row["disease_common_name"]]] += int(row["case_total"])
        saved = dict(query("SELECT disease, SUM(cases) FROM weekly WHERE city_code != ? GROUP BY disease",
                           (config.ALL_CITIES,)))
        self.assertEqual(dict(raw), saved)

    def test_all_cities_row_is_the_sum_of_the_twelve_cities(self):
        for disease in config.DISEASES:
            by_city = query("SELECT SUM(cases) FROM weekly WHERE disease = ? AND city_code != ?", (disease, config.ALL_CITIES))[0][0]
            combined = query("SELECT SUM(cases) FROM weekly WHERE disease = ? AND city_code = ?", (disease, config.ALL_CITIES))[0][0]
            self.assertEqual(by_city, combined, disease)

    def test_every_year_has_52_weeks(self):
        rows = query("SELECT COUNT(*) FROM weekly WHERE disease = 'dengue' AND city_code = 'PH112402000' GROUP BY year")
        self.assertTrue(all(n == 52 for (n,) in rows))

    def test_z_score_matches_a_plain_python_calculation(self):
        rows = query("SELECT cases, z_score FROM weekly WHERE city_code = 'PH112402000' AND disease = 'dengue' ORDER BY week_start")
        cases = [c for c, _ in rows]
        mean, sd = statistics.fmean(cases), statistics.stdev(cases)    # stdev = sample SD, like the pipeline
        for cases_in_week, z in rows:                                  # every one of the 780 weeks
            self.assertAlmostEqual((cases_in_week - mean) / sd, z, places=2)

    def test_weekly_rain_equals_the_sum_of_seven_daily_values(self):
        rain = weekly_weather("pr")
        saved_weeks = query("SELECT week_start, rain_mm FROM weekly WHERE city_code = 'PH097332000' AND disease = 'dengue' "
                            "AND rain_mm IS NOT NULL ORDER BY week_start")
        self.assertEqual(len(saved_weeks), 779)                        # 780 weeks, minus the partial last one
        for week, saved in saved_weeks:
            self.assertAlmostEqual(rain["PH097332000"][date.fromisoformat(week)], saved, places=1)

    def test_last_week_of_2022_has_no_weather(self):
        value = query("SELECT rain_mm FROM weekly WHERE city_code = 'PH097332000' AND disease = 'dengue' AND week_start = '2022-12-26'")[0][0]
        self.assertIsNone(value)

    def test_lag_correlation_matches_a_plain_python_spearman(self):
        city, disease, lag = "PH112402000", "dengue", 5
        rain = weekly_weather("pr")[city]
        weeks = query("SELECT week_start, cases FROM weekly WHERE city_code = ? AND disease = ? ORDER BY week_start", (city, disease))
        pairs = [(cases, rain[monday_of(week) - timedelta(weeks=lag)]) for week, cases in weeks
                 if monday_of(week) - timedelta(weeks=lag) in rain]
        expected = spearman([c for c, _ in pairs], [r for _, r in pairs])
        saved = query("SELECT rho, n_weeks FROM lag_corr WHERE city_code = ? AND disease = ? AND climate_var = 'rain_mm' AND lag_weeks = ?",
                      (city, disease, lag))[0]
        self.assertEqual(saved[1], len(pairs))
        self.assertAlmostEqual(expected, saved[0], places=3)


class TestHelpers(unittest.TestCase):
    def test_alert_rule_boundaries(self):
        rule = ClimateAnalyticsMath.classify_outbreak
        self.assertEqual(rule(2.0, 5), "elevated")
        self.assertEqual(rule(3.0, 5), "critical")
        self.assertEqual(rule(1.99, 500), "normal")
        self.assertEqual(rule(9.0, config.MIN_ALERT_CASES - 1), "normal")   # too few cases to call it an outbreak

    def test_selection_sort_orders_biggest_first_and_counts_comparisons(self):
        rows = [{"n": v} for v in (3, 9, 1, 7, 5)]
        ranked, comparisons, _ = ClimateAnalyticsMath.selection_sort_desc(rows, "n")
        self.assertEqual([r["n"] for r in ranked], [9, 7, 5, 3, 1])
        self.assertEqual(comparisons, 10)                                  # 5 items: 4+3+2+1 comparisons
        self.assertEqual([r["n"] for r in rows], [3, 9, 1, 7, 5])          # the original list is untouched

    def test_quality_log_keeps_its_record_safe(self):
        log = QualityLog()
        with contextlib.redirect_stdout(io.StringIO()):                    # the log prints each line as it goes
            log.check("first check", True)
            log.action("a fix")
        log.checks.append({"name": "forged", "passed": True})              # editing what we were handed ...
        log.checks[0]["passed"] = False
        log.actions.clear()
        self.assertEqual(len(log.checks), 1)                               # ... must not change the log itself
        self.assertTrue(log.checks[0]["passed"])
        self.assertEqual(log.actions, ["a fix"])
        with self.assertRaises(AttributeError):
            log.checks = []                                                # the properties are read-only

    def test_a_failed_check_stops_the_pipeline_but_is_still_recorded(self):
        log = QualityLog()
        with contextlib.redirect_stdout(io.StringIO()):
            with self.assertRaises(PipelineError):
                log.check("this must be true", False, "it was false")
        self.assertFalse(log.checks[0]["passed"])


if __name__ == "__main__":
    unittest.main()
