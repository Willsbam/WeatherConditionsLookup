"""
nearest_point.py

Given a CSV or XLSX of (object_id, lat, lon, timestamp) rows, queries the
Open-Meteo Historical Weather API for each unique (lat, lon, year) and
finds the nearest valid data row (in time) returned by the API for that
point.

Input file must have columns: object_id, lat, lon (or long), and either
  - a single "time" column holding a full datetime (recommended; this is
    what you get natively from an .xlsx file), or
  - separate "date" and "time" columns that combine into a single
    timestamp (each should be parseable by pandas, e.g. date="2022-06-15",
    time="13:00").
  object_id is any identifier (string or number) that should be carried
  through to the output so results can be matched back to their source.

Note: if your source data lives in Excel with a "time" cell format like
mm:ss (rather than hh:mm:ss), exporting to CSV bakes in the *displayed*
text and silently drops the hour. Pass the .xlsx file directly to avoid
this - reading it with pandas.read_excel() uses the real underlying
datetime value regardless of how the cell is formatted for display.

Open-Meteo's archive API is free and requires no API key or email, and
only returns hourly data (no 5/15/30 minute resolution). Timestamps are
returned in the timezone requested via --timezone (default: UTC) - make
sure your input timestamps are in the same timezone, or pass "auto" to
have Open-Meteo use the local timezone of each point.

Usage:
    python nearest_point.py input.xlsx output.csv
    python nearest_point.py input.csv output.csv --timezone auto
"""

import argparse
import sys
import time

import pandas as pd
import requests

BASE_URL = "https://archive-api.open-meteo.com/v1/archive"

DEFAULT_ATTRIBUTES = "temperature_2m,wind_speed_10m,wind_direction_10m,shortwave_radiation,direct_normal_irradiance,diffuse_radiation"


def fetch_year_data(lat, lon, year, attributes, timezone="UTC", session=None, retries=3):
    """
    Calls the Open-Meteo Historical Weather API for a single point/year and
    returns a DataFrame with a proper 'timestamp' column, plus the actual
    grid-cell lat/lon Open-Meteo matched us to.
    """
    session = session or requests.Session()
    params = {
        "latitude": lat,
        "longitude": lon,
        "start_date": f"{year}-06-02",
        "end_date": f"{year}-06-02",
        "hourly": attributes,
        "timezone": timezone,
    }

    last_err = None
    for attempt in range(retries):
        try:
            resp = session.get(BASE_URL, params=params, timeout=60)
            resp.raise_for_status()
            payload = resp.json()

            if payload.get("error"):
                raise ValueError(f"Open-Meteo error for {lat},{lon},{year}: {payload.get('reason')}")

            hourly = payload.get("hourly")
            if not hourly or "time" not in hourly:
                raise ValueError(f"Unexpected response for {lat},{lon},{year}: {payload}")

            site_lat = payload["latitude"]
            site_lon = payload["longitude"]

            data = pd.DataFrame(hourly)
            data["timestamp"] = pd.to_datetime(data["time"])
            return data, site_lat, site_lon

        except Exception as e:
            last_err = e
            time.sleep(2 ** attempt)  # backoff: 1s, 2s, 4s

    raise RuntimeError(f"Failed after {retries} attempts for {lat},{lon},{year}: {last_err}")


def read_input_file(input_path):
    if input_path.lower().endswith((".xlsx", ".xls")):
        df = pd.read_excel(input_path)
    else:
        df = pd.read_csv(input_path, sep=None, engine="python", encoding="utf-8-sig")  # auto-detects comma or tab delimiter; strips BOM if present

    if "lon" not in df.columns and "long" in df.columns:
        df = df.rename(columns={"long": "lon"})

    if {"object_id", "lat", "lon"}.difference(df.columns):
        raise ValueError("Input file must contain columns: object_id, lat, lon (or long)")

    if "date" in df.columns and "time" in df.columns:
        df["timestamp"] = pd.to_datetime(
            df["date"].astype(str) + " " + df["time"].astype(str)
        )
    elif "time" in df.columns:
        df["timestamp"] = pd.to_datetime(df["time"])
    else:
        raise ValueError("Input file must contain a 'time' column (full datetime), optionally paired with a 'date' column")

    return df


def find_nearest_point(input_csv, output_csv, attributes=DEFAULT_ATTRIBUTES,
                        timezone="UTC", rate_limit_sec=0.0):
    df = read_input_file(input_csv)
    df["year"] = df["timestamp"].dt.year

    session = requests.Session()
    cache = {}  # (lat, lon, year) -> (data_df, site_lat, site_lon)
    results = []

    for idx, row in df.iterrows():
        key = (row["lat"], row["lon"], row["year"])

        if key not in cache:
            print(f"Fetching {row['lat']}, {row['lon']} for {row['year']}...", file=sys.stderr)
            data, site_lat, site_lon = fetch_year_data(
                row["lat"], row["lon"], row["year"],
                attributes, timezone, session
            )
            cache[key] = (data, site_lat, site_lon)
            if rate_limit_sec:
                time.sleep(rate_limit_sec)
        else:
            data, site_lat, site_lon = cache[key]

        # Find nearest timestamp
        time_diffs = (data["timestamp"] - row["timestamp"]).abs()
        nearest_idx = time_diffs.idxmin()
        nearest_row = data.loc[nearest_idx]

        result = {
            "object_id": row["object_id"],
            "input_lat": row["lat"],
            "input_lon": row["lon"],
            "input_timestamp": row["timestamp"],
            "matched_site_lat": site_lat,
            "matched_site_lon": site_lon,
            "matched_timestamp": nearest_row["timestamp"],
            "time_diff_minutes": time_diffs.loc[nearest_idx].total_seconds() / 60,
        }
        for attr_col in data.columns:
            if attr_col not in ("time", "timestamp"):
                result[attr_col] = nearest_row[attr_col]

        results.append(result)

    out_df = pd.DataFrame(results)
    out_df.to_csv(output_csv, index=False)
    print(f"Wrote {len(out_df)} rows to {output_csv}", file=sys.stderr)
    return out_df


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Find nearest Open-Meteo historical weather data point for lat/lon/time rows.")
    parser.add_argument("input_csv", help="Input CSV or XLSX with columns: object_id, lat, lon, time (or date+time)")
    parser.add_argument("output_csv", help="Output CSV path")
    parser.add_argument("--attributes", default=DEFAULT_ATTRIBUTES,
                         help=f"Comma-separated Open-Meteo hourly variables (default: {DEFAULT_ATTRIBUTES})")
    parser.add_argument("--timezone", default="UTC",
                         help="Timezone for returned timestamps, e.g. UTC, auto, or an IANA name (default: UTC). "
                              "Must match the timezone of your input 'time' column.")
    parser.add_argument("--rate-limit-sec", type=float, default=0.0,
                         help="Seconds to sleep between API calls (default: 0, no delay needed for Open-Meteo)")
    args = parser.parse_args()

    find_nearest_point(
        args.input_csv, args.output_csv,
        attributes=args.attributes, timezone=args.timezone,
        rate_limit_sec=args.rate_limit_sec,
    )
