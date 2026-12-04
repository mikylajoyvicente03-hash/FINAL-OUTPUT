# Panahon at Sakit

Weather and illness in 12 Philippine cities, 2008 to 2022.
COMPROG 1 final practical project, Technological University of the Philippines - Manila, Electronics Engineering Department.

*(Add your group's names and section here, and in `config.py` as `GROUP_MEMBERS` and `SECTION`.)*

A Python, Flask, HTML, CSS and JavaScript data dashboard that asks: in 12 Philippine cities, how do weekly disease cases line up with the weather, and when did cases jump far above normal?

## Dataset context

Three public files from [Project CCHAIN](https://www.kaggle.com/datasets/thinkdatasci/project-cchain) (Thinking Machines Data Science, CC BY 4.0):

| File | One row per | Notes |
|---|---|---|
| `location.csv` | barangay | gives each barangay's city |
| `disease_pidsr_totals.csv` | city, disease, week | DOH PIDSR reported cases, 9 diseases |
| `climate_atmosphere.csv` | barangay, day | ERA5 temperature/humidity, CHIRPS rainfall (570 MB) |

## Transformation method

1. **Step 0, `prepare_climate.py`** averages every barangay of each city into one city-day row (chunked, sum and count per chunk) and checks the result. 6,421,095 raw rows become 87,660 city-day rows.
2. **Step 1, `data_pipeline.py`** (13 cells) cleans the disease table, joins weekly weather (rain summed, others averaged, Monday-to-Sunday weeks), adds "ALL 12 cities" rows, flags outbreak weeks with a per-city z-score (>= 2 elevated, >= 3 critical, at least 5 cases), computes Spearman rank correlations of cases against weather 0 to 12 weeks earlier, saves CSVs and an SQLite database, verifies it against the original CSV, and writes a data-quality report. 13 checks stop the run if anything looks wrong.
3. **Step 2, `app.py`** serves the database as JSON (read-only, parameterized queries, validated filters).
4. **The page** (`templates/`, `static/`) draws five panels with Chart.js and gives every disease its own photo, palette and particle animation.

## Dependencies

Python 3.10 or newer; `pip install -r requirements.txt` (flask, pandas, numpy). Chart.js 4.4.7 and the fonts are already saved in `static/`.

## Launch steps

```
python -m venv .venv
.venv\Scripts\activate            # Mac/Linux: source .venv/bin/activate
pip install -r requirements.txt

# 1. put location.csv and disease_pidsr_totals.csv in data/
# 2. get the 570 MB climate file (once) and build the city-daily weather:
python prepare_climate.py --download      # or place climate_atmosphere.csv in data/raw/ and omit --download
# 3. build the database (about 10 seconds):
python data_pipeline.py
# 4. start the server and open http://127.0.0.1:5000
python app.py
```

Tests: `python -m unittest discover -v` (the database must exist first).

## Notes

* The nine background images in `static/img/plates/` are placeholders. Replace them with 16:9 dark images you have the right to use (the original project used AI-generated images, credited as such).
* Case counts are raw (no population data), so compare a city with its own history, not with other cities. A rank correlation shows that two things move together, not that one causes the other. The page's "About this data and its limits" section lists every caveat.
