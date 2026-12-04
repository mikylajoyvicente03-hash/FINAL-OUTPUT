"""
prepare_climate.py - STEP 0 (run once)
=========================================
PROBLEM
  The disease data is per CITY, but climate_atmosphere.csv is per BARANGAY:
  879 barangays x 7,305 days = 6.4 million rows (570 MB). Too big for Git, and the
  two tables cannot be compared until they describe the same place.

WHAT THIS SCRIPT DOES
  1. (optional) downloads the 570 MB original file
  2. reads it in chunks of 500,000 rows (so it never needs 570 MB of RAM)
  3. averages ALL barangays of each city into one row per city per day
  4. checks the result and saves data/climate_city_daily.csv (12 cities x 7,305 days)

WHY AVERAGE EVERY BARANGAY (and not just one)
  We tested it: rainfall (from CHIRPS, a fine grid) differs a lot between barangays of
  the same big city, e.g. Davao's barangays correlate only r = 0.88 week to week.
  Temperature and humidity (from ERA5, a coarse grid) are often identical inside a city.
  So a single barangay would misrepresent the city's rainfall.

USAGE
  python prepare_climate.py --download     # fetch the file, then process it
  python prepare_climate.py                # file already in data/raw/
"""
import argparse
import json
import sys
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

import pandas as pd

import config

HDX_URL = (
    "https://data.humdata.org/dataset/5b580664-365e-4d7e-b5e5-2990df8f12a5/"
    "resource/8bf5b884-77af-4c38-aeee-3380a4d8e029/download/climate_atmosphere.csv"
)
KAGGLE_URL = "https://www.kaggle.com/datasets/thinkdatasci/project-cchain"
CHUNK_ROWS = 500_000                 # rows pandas reads at a time
SEGMENT_BYTES = 32 * 1024 * 1024     # size of each parallel download piece
FIRST_DAY, LAST_DAY = "2003-01-01", "2022-12-31"


# [PREP 1] DOWNLOAD THE ORIGINAL FILE IN PARALLEL PIECES
# Objective: fetch 570 MB quickly by asking the server for 32 MB pieces at the same time
# (an HTTP "Range" request) and writing each piece into the right place in one file.
def download_raw(dest):
    request = urllib.request.Request(HDX_URL, headers={"User-Agent": "Mozilla/5.0", "Range": "bytes=0-0"})
    with urllib.request.urlopen(request, timeout=30) as response:
        file_url = response.url                                   # the real (temporary) link
        total = int(response.headers["Content-Range"].split("/")[-1])
    dest.parent.mkdir(parents=True, exist_ok=True)
    with open(dest, "wb") as f:
        f.truncate(total)                                         # reserve the full size first
    pieces = [(start, min(start + SEGMENT_BYTES, total) - 1) for start in range(0, total, SEGMENT_BYTES)]

    def fetch_piece(piece):
        start, end = piece
        for attempt in range(1, 4):                               # try each piece up to 3 times
            try:
                req = urllib.request.Request(file_url, headers={"Range": f"bytes={start}-{end}"})
                data = urllib.request.urlopen(req, timeout=120).read()
                if len(data) != end - start + 1:
                    raise OSError("short read")
                with open(dest, "r+b") as f:
                    f.seek(start)
                    f.write(data)
                return
            except OSError:
                time.sleep(2 * attempt)
        raise RuntimeError(f"Could not download bytes {start}-{end}")

    print(f"Downloading {total / 1e6:.0f} MB in {len(pieces)} pieces ...")
    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(fetch_piece, pieces))
    if dest.stat().st_size != total:
        raise RuntimeError("Downloaded file has the wrong size")
    print(f"Saved {dest}")


# [PREP 2] AVERAGE EVERY BARANGAY INTO ITS CITY
# Objective: turn 6.4 million barangay-day rows into 87,660 city-day rows.
# The trick for chunked averaging: keep each chunk's SUM and COUNT, add them up at the
# end, then divide. That gives the exact same answer as loading everything at once.
def aggregate_to_city_daily(raw_path, location_csv):
    location = pd.read_csv(location_csv, usecols=["adm4_pcode", "adm3_pcode"])
    city_of = dict(zip(location["adm4_pcode"], location["adm3_pcode"]))   # barangay -> city
    keys = ["adm3_pcode", "date"]
    columns = config.CLIMATE_RAW_COLUMNS
    partials, rows_read = [], 0
    reader = pd.read_csv(raw_path, usecols=["adm4_pcode", "date"] + columns, chunksize=CHUNK_ROWS)
    for number, chunk in enumerate(reader, start=1):
        chunk["adm3_pcode"] = chunk["adm4_pcode"].map(city_of)
        if chunk["adm3_pcode"].isna().any():
            unknown = chunk.loc[chunk["adm3_pcode"].isna(), "adm4_pcode"].unique()[:5]
            raise ValueError(f"These barangay codes are not in location.csv: {list(unknown)}")
        grouped = chunk.groupby(keys)
        partials.append(pd.concat([
            grouped[columns].sum(),                         # sum of each variable
            grouped[columns].count().add_suffix("_n"),      # how many real values (skips blanks)
            grouped.size().rename("n_barangays"),           # how many barangays contributed
        ], axis=1))
        rows_read += len(chunk)
        print(f"  chunk {number:>2}: {rows_read:>9,} rows read", end="\r")
    print()
    total = pd.concat(partials).groupby(level=keys).sum()
    for column in columns:
        total[column] = (total[column] / total[column + "_n"]).round(3)
    city_daily = total[columns + ["n_barangays"]].reset_index().sort_values(keys)
    return city_daily, rows_read


# [PREP 3] SELF-CHECK BEFORE SAVING
# Objective: prove the average used every barangay on every day, with no gaps or blanks.
def verify(city_daily, location_csv):
    location = pd.read_csv(location_csv, usecols=["adm4_pcode", "adm3_pcode"])
    barangays_per_city = location.groupby("adm3_pcode").size()
    calendar = set(pd.date_range(FIRST_DAY, LAST_DAY).strftime("%Y-%m-%d"))
    problems = []
    if city_daily["adm3_pcode"].nunique() != len(barangays_per_city):
        problems.append("a city is missing")
    for city, group in city_daily.groupby("adm3_pcode"):
        if set(group["date"]) != calendar or len(group) != len(calendar):
            problems.append(f"{city}: days do not match the {FIRST_DAY}..{LAST_DAY} calendar")
        if not (group["n_barangays"] == barangays_per_city[city]).all():
            problems.append(f"{city}: some days did not average all {barangays_per_city[city]} barangays")
    if city_daily[config.CLIMATE_RAW_COLUMNS].isna().any().any():
        problems.append("blank climate values remain")
    if problems:
        raise AssertionError("Self-check failed:\n - " + "\n - ".join(problems))
    print("Self-check passed: every city-day averaged all of its barangays.")


# [PREP 4] RUN THE STEPS IN ORDER
# Objective: read the command-line options, run cells 1 to 3 and save the result.
def main():
    parser = argparse.ArgumentParser(description="Average the barangay climate file into city-daily values.")
    parser.add_argument("--raw", default=str(config.CLIMATE_RAW_CSV), help="path to the 570 MB climate_atmosphere.csv")
    parser.add_argument("--download", action="store_true", help="download the original file first")
    args = parser.parse_args()
    raw_path = Path(args.raw)
    started = time.time()
    try:
        if args.download:
            download_raw(raw_path)
        if not raw_path.exists():
            sys.exit(f"Cannot find {raw_path}\n"
                     f"Download climate_atmosphere.csv from {KAGGLE_URL}\n"
                     f"and put it there, or re-run with --download.")
        city_daily, rows_read = aggregate_to_city_daily(raw_path, config.LOCATION_CSV)
        verify(city_daily, config.LOCATION_CSV)
    except (OSError, ValueError, AssertionError, RuntimeError) as error:
        sys.exit(f"STOPPED: {error}")
    city_daily.to_csv(config.CLIMATE_CITY_CSV, index=False)
    config.CLIMATE_META_JSON.write_text(json.dumps({
        "source": "climate_atmosphere.csv (Project CCHAIN)",
        "raw_rows_read": rows_read,
        "city_day_rows": len(city_daily),
        "method": "simple mean of all barangays in each city, per day",
        "created": datetime.now().isoformat(timespec="seconds"),
    }, indent=2), encoding="utf-8")
    print(f"Saved {len(city_daily):,} rows from {rows_read:,} raw rows "
          f"to {config.CLIMATE_CITY_CSV.name} in {time.time() - started:.0f}s")


if __name__ == "__main__":
    main()
