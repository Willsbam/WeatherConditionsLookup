"""
weather_common.py

Shared helpers for the Open-Meteo Historical Weather scripts
(nearest_point.py and weather_at_point.py).

Open-Meteo's archive API is free and requires no API key or email, and
only returns hourly data (no 5/15/30 minute resolution). Timestamps are
returned in the timezone requested via the `timezone` argument (default:
UTC) - make sure your input timestamps are in the same timezone, or pass
"auto" to have Open-Meteo use the local timezone of each point.
"""

import time

import pandas as pd
import requests

BASE_URL = "https://archive-api.open-meteo.com/v1/archive"

DEFAULT_ATTRIBUTES = "temperature_2m,wind_speed_10m,wind_direction_10m,shortwave_radiation,direct_normal_irradiance,diffuse_radiation"


def fetch_weather_data(lat, lon, start_date, end_date, attributes,
                       timezone="UTC", session=None, retries=3):
    """
    Calls the Open-Meteo Historical Weather API for a single point over an
    inclusive [start_date, end_date] range and returns a DataFrame with a
    proper 'timestamp' column, plus the actual grid-cell lat/lon Open-Meteo
    matched us to.

    start_date and end_date are date strings ("YYYY-MM-DD").
    """
    session = session or requests.Session()
    params = {
        "latitude": lat,
        "longitude": lon,
        "start_date": start_date,
        "end_date": end_date,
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
                raise ValueError(f"Open-Meteo error for {lat},{lon},{start_date}..{end_date}: {payload.get('reason')}")

            hourly = payload.get("hourly")
            if not hourly or "time" not in hourly:
                raise ValueError(f"Unexpected response for {lat},{lon},{start_date}..{end_date}: {payload}")

            site_lat = payload["latitude"]
            site_lon = payload["longitude"]

            data = pd.DataFrame(hourly)
            data["timestamp"] = pd.to_datetime(data["time"])
            return data, site_lat, site_lon

        except Exception as e:
            last_err = e
            time.sleep(2 ** attempt)  # backoff: 1s, 2s, 4s

    raise RuntimeError(f"Failed after {retries} attempts for {lat},{lon},{start_date}..{end_date}: {last_err}")


def nearest_data_row(data, target_timestamp):
    """
    Given a DataFrame with a 'timestamp' column and a target timestamp,
    returns (nearest_row, time_diff) where time_diff is a pandas Timedelta
    (absolute) between the target and the matched row.
    """
    time_diffs = (data["timestamp"] - target_timestamp).abs()
    nearest_idx = time_diffs.idxmin()
    return data.loc[nearest_idx], time_diffs.loc[nearest_idx]


def write_output_file(df, output_path):
    """
    Writes df to Excel if output_path ends in .xlsx/.xls (timestamps become
    real datetime cells), otherwise writes CSV.
    """
    if output_path.lower().endswith((".xlsx", ".xls")):
        df.to_excel(output_path, index=False)
    else:
        df.to_csv(output_path, index=False)
