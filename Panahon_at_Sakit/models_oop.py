"""
models_oop.py
=============
Small reusable pieces shared by data_pipeline.py and app.py.

Course connections:
  Lab 2  conditional branching            -> classify_outbreak()
  Lab 3  decorators and custom modules    -> pipeline_logger
  Lab 5  selection sort                   -> ClimateAnalyticsMath.selection_sort_desc()
  Lab 9  classes, encapsulation,
         properties, inheritance,
         polymorphism, @staticmethod      -> everything else in this file
"""
import functools
import time

import config


# ==============================================================================
# [OOP 1] DECORATOR THAT TIMES EACH PIPELINE STEP (Lab 3, Task 12)
# A decorator wraps a function to add behaviour without touching the function itself.
# ==============================================================================
def pipeline_logger(func):
    @functools.wraps(func)          # keeps the original function's name and docstring
    def wrapper(*args, **kwargs):
        print(f"[LOG] {func.__name__}() started")
        started = time.perf_counter()
        result = func(*args, **kwargs)
        print(f"[LOG] {func.__name__}() finished in {time.perf_counter() - started:.2f}s")
        return result
    return wrapper


# ==============================================================================
# [OOP 2] A LOG THAT NOBODY CAN EDIT BY ACCIDENT (Lab 9, Task 2: encapsulation)
# Every check and every fix the pipeline makes is written into this log, and the log is
# saved in the quality report. Its two lists are PRIVATE (double underscore): other code can
# add to them only through check() and action(), and can only READ them through the
# properties below, which hand out copies. So the record of what was checked cannot be
# changed by mistake.
# ==============================================================================
class PipelineError(Exception):
    """Raised when the data breaks an assumption the analysis depends on (Lab 9, Appendix B)."""


class QualityLog:
    def __init__(self):
        self.__checks = []
        self.__actions = []

    @property
    def checks(self):
        return [dict(item) for item in self.__checks]   # copies: editing them does not edit the log

    @property
    def actions(self):
        return list(self.__actions)

    def check(self, name, passed, detail=""):
        self.__checks.append({"name": name, "passed": bool(passed), "detail": detail})
        print(f"  [{'PASS' if passed else 'FAIL'}] {name}" + (f" ({detail})" if detail else ""))
        if not passed:
            raise PipelineError(f"Check failed: {name}. {detail}")

    def action(self, text):
        self.__actions.append(text)
        print(f"  [FIX ] {text}")


# ==============================================================================
# [OOP 3] ONE ROW OF SURVEILLANCE DATA AS AN OBJECT (Lab 9, Tasks 3 and 4)
# DiseaseClimateRecord INHERITS from BaseSurveillanceRecord and OVERRIDES describe().
# Code that calls record.describe() does not care which class the record belongs to
# (polymorphism).
# ==============================================================================
class BaseSurveillanceRecord:
    def __init__(self, week_start, city_name):
        self.week_start = week_start
        self.city_name = city_name

    def describe(self):
        return f"{self.week_start} - {self.city_name}"


class DiseaseClimateRecord(BaseSurveillanceRecord):
    def __init__(self, week_start, city_name, disease_label, cases, z_score, rain_mm, tave):
        super().__init__(week_start, city_name)      # reuse the parent's __init__
        self.disease_label = disease_label
        self.cases = int(cases)
        self.z_score = round(float(z_score), 2)
        self.rain_mm = None if rain_mm is None else round(float(rain_mm), 1)
        self.tave = None if tave is None else round(float(tave), 1)
        self.alert = ClimateAnalyticsMath.classify_outbreak(self.z_score, self.cases)

    def describe(self):                              # overrides the parent's version
        return (f"{self.week_start} - {self.city_name} - {self.disease_label}: "
                f"{self.cases} cases ({self.alert}, z = {self.z_score})")

    def to_dict(self):
        return {**vars(self), "summary": self.describe()}   # vars() = all attributes as a dict


# ==============================================================================
# [OOP 4] HELPER FUNCTIONS THAT NEED NO OBJECT (Lab 9, Task 6: @staticmethod)
# ==============================================================================
class ClimateAnalyticsMath:
    @staticmethod
    def classify_outbreak(z_score, cases):
        """Lab 2 conditional branching. The same rule is applied to the whole table
        with NumPy in data_pipeline.py, and checked against this version."""
        if cases < config.MIN_ALERT_CASES:
            return "normal"
        if z_score >= config.Z_CRITICAL:
            return "critical"
        if z_score >= config.Z_ELEVATED:
            return "elevated"
        return "normal"

    @staticmethod
    def selection_sort_desc(rows, key):
        """Lab 5, Task 16: selection sort, biggest first.
        Returns (sorted copy, number of comparisons, number of swaps)."""
        items = list(rows)                           # copy, so the caller's list is untouched
        comparisons = swaps = 0
        for i in range(len(items) - 1):
            biggest = i
            for j in range(i + 1, len(items)):
                comparisons += 1
                if items[j][key] > items[biggest][key]:
                    biggest = j
            if biggest != i:
                items[i], items[biggest] = items[biggest], items[i]
                swaps += 1
        return items, comparisons, swaps
