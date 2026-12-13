"""Live system date/time and privacy-safe Open-Meteo weather awareness."""

from __future__ import annotations

from datetime import datetime
import json
import re
import urllib.parse
import urllib.request

_WMO_CODES = {
    0: "Clear sky", 1: "Mainly clear", 2: "Partly cloudy", 3: "Overcast",
    45: "Foggy", 48: "Depositing rime fog",
    51: "Light drizzle", 53: "Moderate drizzle", 55: "Dense drizzle",
    61: "Slight rain", 63: "Moderate rain", 65: "Heavy rain",
    71: "Slight snow", 73: "Moderate snow", 75: "Heavy snow",
    80: "Rain showers", 81: "Moderate rain showers", 82: "Violent rain showers",
    95: "Thunderstorm", 96: "Thunderstorm with hail", 99: "Severe thunderstorm with hail",
}


def get_local_datetime_summary() -> str:
    now = datetime.now().astimezone()
    tz_name = now.tzname() or "Local Time"
    return (
        f"Local Date & Time: {now.strftime('%A, %B %d, %Y at %I:%M %p')} ({tz_name})"
    )


def needs_time_context(prompt: str) -> bool:
    return bool(re.search(
        r"\b(what\s+time|current\s+time|today'?s?\s+date|what\s+day|what\s+date|"
        r"how\s+many\s+days\s+until|is\s+it\s+tomorrow|happened\s+today|how\s+long\s+until|release)\b",
        prompt or "", re.I,
    ))


def needs_weather(prompt: str) -> bool:
    return bool(re.search(r"\b(weather|forecast|temperature\s+outside|raining|humidity\s+today|আবহাওয়া)\b", prompt or "", re.I))


def extract_weather_location(prompt: str, configured_default: str = "") -> str:
    m = re.search(r"\b(?:weather|forecast|temperature)\s+(?:in|for|at)\s+([A-Za-z][A-Za-z0-9 ,.-]{1,50})", prompt or "", re.I)
    if m:
        loc = re.sub(r"\b(today|tomorrow|now|right now|this week)\b.*$", "", m.group(1), flags=re.I).strip(" ?.,")
        if loc:
            return loc
    return (configured_default or "").strip()


def fetch_weather(location: str, timeout: float = 4.5) -> dict:
    """Fetch current conditions & 3-day forecast for explicit location via Open-Meteo (no silent geolocation)."""
    loc = (location or "").strip()
    if not loc:
        return {"ok": False, "needs_location": True, "summary": "", "error": "No weather location configured."}

    try:
        geo_url = "https://geocoding-api.open-meteo.com/v1/search?" + urllib.parse.urlencode({
            "name": loc, "count": 1, "language": "en", "format": "json"
        })
        req = urllib.request.Request(geo_url, headers={"User-Agent": "AI-Toolkit/1.0"})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            geo = json.load(resp)
        results = geo.get("results") or []
        if not results:
            return {"ok": False, "needs_location": False, "summary": "", "error": f"Location '{loc}' not found."}

        place = results[0]
        lat, lon = place["latitude"], place["longitude"]
        resolved_name = f"{place.get('name', loc)}, {place.get('country', '')}".strip(", ")

        wx_url = "https://api.open-meteo.com/v1/forecast?" + urllib.parse.urlencode({
            "latitude": lat,
            "longitude": lon,
            "current": "temperature_2m,relative_humidity_2m,apparent_temperature,weather_code,wind_speed_10m",
            "daily": "weather_code,temperature_2m_max,temperature_2m_min",
            "timezone": "auto",
            "forecast_days": 3,
        })
        req2 = urllib.request.Request(wx_url, headers={"User-Agent": "AI-Toolkit/1.0"})
        with urllib.request.urlopen(req2, timeout=timeout) as resp2:
            wx = json.load(resp2)

        cur = wx.get("current", {})
        daily = wx.get("daily", {})
        cond = _WMO_CODES.get(int(cur.get("weather_code", -1)), "Unknown conditions")
        obs_time = cur.get("time", "")
        summary_lines = [
            f"Live Weather Observation for {resolved_name} (Observed at {obs_time}, local timezone {wx.get('timezone', '')}):",
            f"- Current: {cond}, {cur.get('temperature_2m')}°C (Feels like {cur.get('apparent_temperature')}°C), "
            f"Humidity {cur.get('relative_humidity_2m')}%, Wind {cur.get('wind_speed_10m')} km/h",
        ]
        dates = daily.get("time", [])
        hi = daily.get("temperature_2m_max", [])
        lo = daily.get("temperature_2m_min", [])
        codes = daily.get("weather_code", [])
        if dates:
            fc = []
            for d, h, l, c in zip(dates, hi, lo, codes):
                fc.append(f"{d}: {_WMO_CODES.get(int(c), '')} ({l}–{h}°C)")
            summary_lines.append("- Forecast: " + " | ".join(fc))

        return {
            "ok": True,
            "needs_location": False,
            "location": resolved_name,
            "source_url": "https://open-meteo.com/",
            "summary": "\n".join(summary_lines),
            "error": "",
        }
    except Exception as exc:
        return {"ok": False, "needs_location": False, "summary": "", "error": f"Weather fetch unavailable ({exc})."}
