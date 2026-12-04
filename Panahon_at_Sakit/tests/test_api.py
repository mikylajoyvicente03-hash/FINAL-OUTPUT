"""
tests/test_api.py
=================
Calls every web address of the app the way a browser would (Flask's test client),
including bad input, which must produce a clear error and never a crash.
"""
import json
import sqlite3
import unittest
from unittest import mock

import config
from app import app, credit_line


def setUpModule():
    if not config.DB_PATH.exists():
        raise unittest.SkipTest("Run python data_pipeline.py first.")


class TestApi(unittest.TestCase):
    def setUp(self):
        self.client = app.test_client()

    def get(self, url, status=200):
        response = self.client.get(url)
        self.assertEqual(response.status_code, status, f"{url} -> {response.get_data(as_text=True)[:200]}")
        return response.get_json()

    def test_home_page(self):
        response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        self.assertIn("Panahon at Sakit", response.get_data(as_text=True))

    def test_meta_lists_everything_the_page_needs(self):
        meta = self.get("/api/meta")
        self.assertEqual(len(meta["diseases"]), 9)
        self.assertEqual(len(meta["cities"]), 12)
        self.assertEqual(len(meta["climate"]), 9)
        self.assertEqual(meta["quality"]["checks_passed"], meta["quality"]["checks_total"])
        self.assertGreaterEqual(meta["quality"]["checks_total"], 13)   # the report must include the verification checks too
        self.assertIn("COMPROG 1", meta["credit"])
        self.assertNotIn("TUPM", json.dumps(meta))                     # no student ID anywhere in the page's data
        self.assertGreaterEqual(len(meta["quality"]["limitations"]), 9)

    def test_footer_credit_lists_members_and_section_only_when_given(self):
        self.assertEqual(credit_line(), "TUP Manila, COMPROG 1 final project")
        with mock.patch.object(config, "GROUP_MEMBERS", ["Ana Reyes", "Ben Cruz"]), mock.patch.object(config, "SECTION", "BSECE 1A"):
            self.assertEqual(credit_line(), "Ana Reyes, Ben Cruz · BSECE 1A · TUP Manila, COMPROG 1 final project")

    def test_summary(self):
        data = self.get("/api/summary?disease=dengue")
        self.assertEqual(data["total_cases"], 265372)
        self.assertEqual(data["worst_year"]["year"], 2019)
        self.assertIsNotNone(data["strongest_link"])

    def test_timeseries_for_each_frequency(self):
        self.assertEqual(len(self.get("/api/timeseries?disease=dengue&freq=weekly")["labels"]), 780)
        self.assertEqual(len(self.get("/api/timeseries?disease=dengue&freq=monthly")["labels"]), 180)
        self.assertEqual(len(self.get("/api/timeseries?disease=dengue&freq=yearly")["labels"]), 15)

    def test_series_arrays_are_the_same_length(self):
        data = self.get("/api/timeseries?disease=leptospirosis&city=PH112402000&climate=tave")
        self.assertEqual(len(data["labels"]), len(data["cases"]))
        self.assertEqual(len(data["labels"]), len(data["climate"]))
        self.assertEqual(len(data["labels"]), len(data["alerts"]))

    def test_seasonality_has_twelve_months(self):
        self.assertEqual(self.get("/api/seasonality?disease=dengue")["months"], list(range(1, 13)))

    def test_cities_are_ranked_biggest_first(self):
        totals = [c["total_cases"] for c in self.get("/api/cities?disease=dengue")["cities"]]
        self.assertEqual(totals, sorted(totals, reverse=True))
        self.assertEqual(len(totals), 12)

    def test_lags(self):
        data = self.get("/api/lags?disease=leptospirosis&climate=rain_mm")
        self.assertEqual(data["lags"], list(range(13)))
        self.assertEqual(data["best_lag"], 3)

    def test_alerts_are_sorted_by_z(self):
        alerts = self.get("/api/alerts?disease=dengue&limit=5")["alerts"]
        self.assertEqual(len(alerts), 5)
        zs = [a["z_score"] for a in alerts]
        self.assertEqual(zs, sorted(zs, reverse=True))
        self.assertIn("cases", alerts[0]["summary"])

    def test_rabies_has_nothing_flagged(self):
        self.assertEqual(self.get("/api/alerts?disease=rabies")["alerts"], [])

    def test_years_are_clamped_to_what_a_disease_covers(self):
        data = self.get("/api/summary?disease=chikungunya&year_from=2008&year_to=2022")
        self.assertEqual(data["filters"]["year_from"], 2016)

    def test_bad_input_gets_a_clear_error(self):
        bad = ["/api/summary?disease=ebola", "/api/summary?city=PH000", "/api/timeseries?climate=x;DROP TABLE weekly",
               "/api/timeseries?freq=hourly", "/api/summary?year_from=abc", "/api/summary?year_from=2020&year_to=2010",
               "/api/summary?disease=rotavirus&year_from=2008&year_to=2010", "/api/alerts?limit=x",
               "/api/summary?disease=dengue' OR '1'='1"]
        for url in bad:
            self.assertIn("error", self.get(url, status=400), url)

    def test_unknown_api_address_is_json_404(self):
        self.assertIn("error", self.get("/api/nothing", status=404))

    def test_the_database_cannot_be_changed_through_the_app_connection(self):
        with sqlite3.connect(f"{config.DB_PATH.as_uri()}?mode=ro", uri=True) as conn:
            with self.assertRaises(sqlite3.OperationalError):
                conn.execute("DELETE FROM weekly")

    def test_missing_database_gives_a_helpful_message(self):
        with mock.patch.object(config, "DB_PATH", config.DB_PATH.with_name("does_not_exist.db")):
            self.assertIn("data_pipeline.py", self.get("/api/meta", status=503)["error"])


if __name__ == "__main__":
    unittest.main()
