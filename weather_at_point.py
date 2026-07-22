"""
weather_at_point.py

For a single point (lat, lon) and a time range (start date/time to end
date/time), queries the Open-Meteo Historical Weather API and reports the
same weather conditions as nearest_point.py at each hourly step, matched to
the nearest data row (in time) that the API returns for that point.

Open-Meteo's archive API only returns hourly data, so reported timestamps
step one hour at a time. The 'time_diff_minutes' column tells you how far
each match was from the requested step.

Timestamps are returned in the timezone requested via --timezone
(default: UTC) - make sure your start/end times are in the same timezone,
or pass "auto" to have Open-Meteo use the local timezone of the point.

The output format follows the extension of the output path: .xlsx/.xls
writes an Excel file (timestamps become real datetime cells), anything
else writes CSV.

Usage:
    python weather_at_point.py 33.89 35.50 2022-06-02 06:00 2022-06-02 18:00 out.csv
    python weather_at_point.py 33.89 35.50 2022-06-02 00:00 2022-06-03 00:00 out.xlsx
    python weather_at_point.py 33.89 35.50 2022-06-02 06:00 2022-06-02 18:00 out.csv --timezone auto
"""

import argparse
import sys

import pandas as pd
import requests

from weather_common import (
    DEFAULT_ATTRIBUTES,
    fetch_weather_data,
    nearest_data_row,
    write_output_file,
)


def build_target_timestamps(start_dt, end_dt, interval):
    """
    Returns a list of timestamps from start_dt to end_dt (inclusive of the
    end when it lands exactly on a step) stepped by `interval`, a pandas
    Timedelta.
    """
    if interval <= pd.Timedelta(0):
        raise ValueError("interval must be a positive duration (e.g. 1h, 30min, 15min)")
    if end_dt < start_dt:
        raise ValueError("end datetime must not be before start datetime")

    targets = []
    current = start_dt
    while current <= end_dt:
        targets.append(current)
        current += interval
    return targets


def weather_at_point(lat, lon, start_dt, end_dt, output_path,
                     attributes=DEFAULT_ATTRIBUTES, timezone="UTC",
                     rate_limit_sec=0.0):
    # Open-Meteo's archive API is hourly, so we step one hour at a time.
    targets = build_target_timestamps(start_dt, end_dt, pd.Timedelta("1h"))

    session = requests.Session()

    # Open-Meteo takes a date range; the hourly response covers whole days,
    # so fetch from the start date through the end date inclusive.
    start_date = start_dt.strftime("%Y-%m-%d")
    end_date = end_dt.strftime("%Y-%m-%d")

    print(f"Fetching {lat}, {lon} for {start_date}..{end_date}...", file=sys.stderr)
    data, site_lat, site_lon = fetch_weather_data(
        lat, lon, start_date, end_date, attributes,
        timezone=timezone, session=session,
    )

    results = []
    for target in targets:
        nearest_row, time_diff = nearest_data_row(data, target)

        result = {
            "input_lat": lat,
            "input_lon": lon,
            "target_timestamp": target,
            "matched_site_lat": site_lat,
            "matched_site_lon": site_lon,
            "matched_timestamp": nearest_row["timestamp"],
            "time_diff_minutes": time_diff.total_seconds() / 60,
        }
        for attr_col in data.columns:
            if attr_col not in ("time", "timestamp"):
                result[attr_col] = nearest_row[attr_col]

        results.append(result)

    out_df = pd.DataFrame(results)
    write_output_file(out_df, output_path)
    print(f"Wrote {len(out_df)} rows to {output_path}", file=sys.stderr)
    return out_df


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Report Open-Meteo historical weather for a single point over a time range at hourly steps."
    )
    parser.add_argument("lat", type=float, help="Latitude of the point")
    parser.add_argument("lon", type=float, help="Longitude of the point")
    parser.add_argument("start_date", help="Start date, YYYY-MM-DD")
    parser.add_argument("start_time", help="Start time, HH:MM (24-hour)")
    parser.add_argument("end_date", help="End date, YYYY-MM-DD")
    parser.add_argument("end_time", help="End time, HH:MM (24-hour)")
    parser.add_argument("output_path",
                        help="Output path; writes XLSX if it ends in .xlsx/.xls, otherwise CSV")
    parser.add_argument("--attributes", default=DEFAULT_ATTRIBUTES,
                        help=f"Comma-separated Open-Meteo hourly variables (default: {DEFAULT_ATTRIBUTES})")
    parser.add_argument("--timezone", default="UTC",
                        help="Timezone for returned timestamps, e.g. UTC, auto, or an IANA name (default: UTC). "
                             "Must match the timezone of your start/end times.")
    parser.add_argument("--rate-limit-sec", type=float, default=0.0,
                        help="Seconds to sleep between API calls (default: 0, no delay needed for Open-Meteo)")
    args = parser.parse_args()

    start_dt = pd.to_datetime(f"{args.start_date} {args.start_time}")
    end_dt = pd.to_datetime(f"{args.end_date} {args.end_time}")

    weather_at_point(
        args.lat, args.lon, start_dt, end_dt, args.output_path,
        attributes=args.attributes, timezone=args.timezone,
        rate_limit_sec=args.rate_limit_sec,
    )
