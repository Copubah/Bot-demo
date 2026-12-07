import requests
import json
import os
import time
from datetime import datetime
from zoneinfo import ZoneInfo

# --- Load config ---
CONFIG_FILE = "config.json"

def load_config():
    if os.path.exists(CONFIG_FILE):
        with open(CONFIG_FILE) as f:
            return json.load(f)
    # Fallback defaults
    return {
        "city": "Nairobi",
        "latitude": -1.2864,
        "longitude": 36.8172,
        "timezone": "Africa/Nairobi",
        "dashboard_file": "dashboard.md",
        "history_dir": "history"
    }

# --- Weather code mapping (full WMO codes) ---
WEATHER_CODES = {
    0: "Clear sky",
    1: "Mainly clear",
    2: "Partly cloudy",
    3: "Overcast",
    45: "Foggy",
    48: "Icy fog",
    51: "Light drizzle",
    53: "Moderate drizzle",
    55: "Dense drizzle",
    61: "Slight rain",
    63: "Moderate rain",
    65: "Heavy rain",
    71: "Slight snowfall",
    73: "Moderate snowfall",
    75: "Heavy snowfall",
    80: "Slight rain showers",
    81: "Moderate rain showers",
    82: "Violent rain showers",
    85: "Slight snow showers",
    86: "Heavy snow showers",
    95: "Thunderstorm",
    96: "Thunderstorm with slight hail",
    99: "Thunderstorm with heavy hail",
}

def fetch_weather(lat, lon, timezone="Africa/Nairobi"):
    url = "https://api.open-meteo.com/v1/forecast"
    params = {
        "latitude": lat,
        "longitude": lon,
        "current_weather": "true",
        "hourly": "relativehumidity_2m,precipitation_probability,uv_index",
        "timezone": timezone,
    }
    max_attempts = 3
    for attempt in range(max_attempts):
        try:
            response = requests.get(url, params=params, timeout=(5, 20))
            response.raise_for_status()
            return response.json()
        except requests.exceptions.HTTPError as error:
            status = error.response.status_code if error.response is not None else None
            retryable = status == 429 or (status is not None and status >= 500)
            if not retryable or attempt == max_attempts - 1:
                raise
        except (requests.exceptions.Timeout, requests.exceptions.ConnectionError):
            if attempt == max_attempts - 1:
                raise

        # Back off between transient failures; don't retry malformed requests.
        if attempt < max_attempts - 1:
            time.sleep(2 ** attempt)

def parse_weather(data):
    if data.get("error"):
        raise ValueError(f"Weather API error: {data.get('reason', 'unknown error')}")
    current = data.get("current_weather")
    if not isinstance(current, dict):
        raise ValueError("Weather API response is missing current_weather data")
    required = ("temperature", "windspeed", "weathercode", "time")
    missing = [key for key in required if key not in current]
    if missing:
        raise ValueError(f"Weather API current_weather is missing: {', '.join(missing)}")

    hourly = data.get("hourly", {})
    times = hourly.get("time", [])
    if not isinstance(times, list):
        times = []
    try:
        hour_index = times.index(current["time"])
    except ValueError:
        hour_index = None

    def hourly_value(name):
        values = hourly.get(name, [])
        if hour_index is None or hour_index >= len(values):
            return None
        return values[hour_index]

    humidity = hourly_value("relativehumidity_2m")
    precip_prob = hourly_value("precipitation_probability")
    uv_index = hourly_value("uv_index")

    return {
        "temperature": current["temperature"],
        "windspeed": current["windspeed"],
        "weathercode": current["weathercode"],
        "condition": WEATHER_CODES.get(current["weathercode"], f"Code {current['weathercode']}"),
        "humidity": humidity,
        "precip_probability": precip_prob,
        "uv_index": uv_index,
    }

def build_report(city, weather, date_str):
    return f"""## Weather Dashboard — {city}

**Date:** {date_str}

| Metric | Value |
|---|---|
| Temperature | {weather['temperature']}°C |
| Wind Speed | {weather['windspeed']} km/h |
| Condition | {weather['condition']} |
| Humidity | {weather['humidity']}% |
| Precipitation Chance | {weather['precip_probability']}% |
| UV Index | {weather['uv_index']} |

---
"""

def write_dashboard(report, filepath):
    with open(filepath, "w") as f:
        f.write(report)

def append_summary_to_log(weather, city, date_str, history_dir):
    os.makedirs(history_dir, exist_ok=True)
    log_file = os.path.join(history_dir, "log.md")
    # Write header if file is new
    if not os.path.exists(log_file) or os.path.getsize(log_file) == 0:
        with open(log_file, "w") as f:
            f.write("# Weather History Log\n\n")
            f.write("| Date | Temp (°C) | Wind (km/h) | Condition | Humidity | Precip % | UV |\n")
            f.write("|---|---|---|---|---|---|---|\n")
    with open(log_file) as f:
        lines = f.readlines()
    header = lines[:3]
    rows = [line for line in lines[3:] if line.startswith("| ") and len(line) > 13]
    rows = [line for line in rows if not line.startswith(f"| {date_str} |")]
    rows.append(
        f"| {date_str} | {weather['temperature']} | {weather['windspeed']} "
        f"| {weather['condition']} | {weather['humidity']}% "
        f"| {weather['precip_probability']}% | {weather['uv_index']} |\n"
    )
    rows.sort(key=lambda line: line.split("|", 2)[1].strip())
    with open(log_file, "w") as f:
        f.writelines(header + rows)

def main():
    config = load_config()
    city        = config["city"]
    lat         = config["latitude"]
    lon         = config["longitude"]
    timezone    = config.get("timezone", "Africa/Nairobi")
    dashboard   = config["dashboard_file"]
    history_dir = config["history_dir"]

    today = datetime.now(ZoneInfo(timezone)).strftime("%Y-%m-%d")

    try:
        raw_data = fetch_weather(lat, lon, timezone)
        weather  = parse_weather(raw_data)
        report   = build_report(city, weather, today)

        # 1. Overwrite dashboard.md with latest
        write_dashboard(report, dashboard)

        # 2. Save daily file to history/YYYY-MM-DD.md
        daily_path = os.path.join(history_dir, f"{today}.md")
        os.makedirs(history_dir, exist_ok=True)
        write_dashboard(report, daily_path)

        # 3. Append one-line summary to history/log.md
        append_summary_to_log(weather, city, today, history_dir)

        print(f"Weather report written for {city} on {today}")

    except requests.exceptions.Timeout:
        error_msg = f"Weather fetch failed on {today}: Request timed out.\n"
        with open(dashboard, "w") as f:
            f.write(error_msg)
        print(error_msg)
        raise

    except requests.exceptions.RequestException as e:
        error_msg = f"Weather fetch failed on {today}: {e}\n"
        with open(dashboard, "w") as f:
            f.write(error_msg)
        print(error_msg)
        raise

    except Exception as e:
        error_msg = f" Weather fetch failed on {today}: {e}\n"
        with open(dashboard, "w") as f:
            f.write(error_msg)
        print(error_msg)
        raise

if __name__ == "__main__":
    main()
