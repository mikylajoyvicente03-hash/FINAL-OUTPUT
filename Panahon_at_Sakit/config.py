"""
config.py
=========
One place for every path, setting and label used by the project.
Both data_pipeline.py (the processing) and app.py (the web server) import from here,
so a change made once is picked up everywhere (Lab 3: custom modules).
"""
from pathlib import Path

# ------------------------------------------------------------------------------
# FOLDERS AND FILES (built from this file's location, so they work on any computer)
# ------------------------------------------------------------------------------
BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
OUTPUT_DIR = BASE_DIR / "output"
BACKUP_DIR = BASE_DIR / "backup"
INSTANCE_DIR = BASE_DIR / "instance"

LOCATION_CSV = DATA_DIR / "location.csv"
DISEASE_CSV = DATA_DIR / "disease_pidsr_totals.csv"
CLIMATE_RAW_CSV = DATA_DIR / "raw" / "climate_atmosphere.csv"   # 570 MB original (not in Git)
CLIMATE_CITY_CSV = DATA_DIR / "climate_city_daily.csv"          # made by prepare_climate.py
CLIMATE_META_JSON = DATA_DIR / "climate_city_daily.meta.json"
DB_PATH = INSTANCE_DIR / "cchain.db"

# ------------------------------------------------------------------------------
# WHO MADE THIS (both optional: this is group work, so no student ID or surname is needed)
# ------------------------------------------------------------------------------
GROUP_MEMBERS = []   # e.g. ["Ana Reyes", "Ben Cruz"]. Shown in the page footer once you fill it in.
SECTION = ""         # e.g. "BSECE 1A". Shown in the page footer once you fill it in.

# ------------------------------------------------------------------------------
# ANALYSIS SETTINGS
# ------------------------------------------------------------------------------
Z_ELEVATED = 2.0      # a week this many standard deviations above a city's own average = "elevated"
Z_CRITICAL = 3.0      # ... and this many = "critical"
MIN_ALERT_CASES = 5   # never call it an outbreak when fewer cases than this were reported
MAX_LAG_WEEKS = 12    # how far back (in weeks) we look for a weather -> disease delay
ALL_CITIES = "ALL"    # code used for the "all 12 cities together" rows

# ------------------------------------------------------------------------------
# CLIMATE VARIABLES
# key   = column name in our weekly table
# raw   = column name in climate_atmosphere.csv
# how   = how daily values become a weekly value ("sum" for rain, "mean" for the rest)
# unit  = only filled in where the unit is certain (the public docs do not list the
#         units of wind, solar or UV radiation, so we do not guess them)
# ------------------------------------------------------------------------------
CLIMATE_VARS = {
    "rain_mm":    {"raw": "pr",         "how": "sum",  "label": "Rainfall",             "unit": "mm"},
    "tave":       {"raw": "tave",       "how": "mean", "label": "Average temperature",  "unit": "°C"},
    "tmax":       {"raw": "tmax",       "how": "mean", "label": "Maximum temperature",  "unit": "°C"},
    "tmin":       {"raw": "tmin",       "how": "mean", "label": "Minimum temperature",  "unit": "°C"},
    "heat_index": {"raw": "heat_index", "how": "mean", "label": "Heat index",           "unit": "°C"},
    "rh":         {"raw": "rh",         "how": "mean", "label": "Relative humidity",    "unit": "%"},
    "wind_speed": {"raw": "wind_speed", "how": "mean", "label": "Wind speed",           "unit": ""},
    "solar_rad":  {"raw": "solar_rad",  "how": "mean", "label": "Solar radiation",      "unit": ""},
    "uv_rad":     {"raw": "uv_rad",     "how": "mean", "label": "UV radiation",         "unit": ""},
}
CLIMATE_RAW_COLUMNS = [spec["raw"] for spec in CLIMATE_VARS.values()]

# ------------------------------------------------------------------------------
# DISEASES (order = order of the tabs on the dashboard)
# source_name must match the spelling used inside disease_pidsr_totals.csv
# (yes, the file really spells it "CHIKUNGUYA")
# ------------------------------------------------------------------------------
DISEASES = {
    "dengue": {
        "source_name": "DENGUE FEVER", "label": "Dengue fever", "group": "Mosquito-borne",
        "blurb": "Spread by Aedes mosquitoes, which breed in standing water. "
                 "Cases tend to climb some weeks after the rains begin.",
    },
    "leptospirosis": {
        "source_name": "LEPTOSPIROSIS", "label": "Leptospirosis", "group": "Flood-linked",
        "blurb": "Bacteria from animal urine, rats especially, wash into floodwater. "
                 "People catch it by wading through that water.",
    },
    "typhoid": {
        "source_name": "TYPHOID FEVER", "label": "Typhoid fever", "group": "Food and water-borne",
        "blurb": "Salmonella Typhi spreads through food or water contaminated with human waste.",
    },
    "cholera": {
        "source_name": "CHOLERA", "label": "Cholera", "group": "Water-borne",
        "blurb": "Spread by water or food carrying the Vibrio cholerae bacterium. "
                 "Outbreaks follow floods and failed sanitation.",
    },
    "diarrhea": {
        "source_name": "ACUTE BLOODY DIARRHEA", "label": "Acute bloody diarrhea", "group": "Food and water-borne",
        "blurb": "A dysentery-type illness spread by contaminated food and water.",
    },
    "hepatitis-a": {
        "source_name": "HEPATITIS A", "label": "Hepatitis A", "group": "Food and water-borne",
        "blurb": "A liver virus passed on through food or water contaminated with an infected person's stool.",
    },
    "rotavirus": {
        "source_name": "ROTAVIRAL ENTERITIS", "label": "Rotaviral enteritis", "group": "Person-to-person",
        "blurb": "A virus that causes severe diarrhea, mostly in young children. "
                 "It spreads from hand to mouth and on dirty surfaces. This file tracks it from 2015.",
    },
    "chikungunya": {
        "source_name": "CHIKUNGUYA VIRAL DISEASE", "label": "Chikungunya", "group": "Mosquito-borne",
        "blurb": "Also carried by Aedes mosquitoes. Causes fever and severe joint pain. "
                 "This file tracks it from 2016.",
    },
    "rabies": {
        "source_name": "RABIES", "label": "Rabies", "group": "Animal-borne",
        "blurb": "Passed on by the bite of an infected animal, mostly dogs. "
                 "Weather does not drive it, so it is here as a contrast.",
    },
}
DISEASE_SLUG_BY_SOURCE_NAME = {spec["source_name"]: slug for slug, spec in DISEASES.items()}
