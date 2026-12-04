"""Live weather report via Open-Meteo (keyless, fast, personalized via encrypted memory)."""
from __future__ import annotations

import re
import httpx

from ..memory import MEMORY
from .base import ask, done, failed, tool

WMO_CODES: dict[int, str] = {
    0: "Clear sky",
    1: "Mainly clear",
    2: "Partly cloudy",
    3: "Overcast",
    45: "Foggy",
    48: "Rime fog",
    51: "Light drizzle",
    53: "Moderate drizzle",
    55: "Dense drizzle",
    61: "Slight rain",
    63: "Moderate rain",
    65: "Heavy rain",
    71: "Slight snow",
    73: "Moderate snow",
    75: "Heavy snow",
    80: "Rain showers",
    81: "Moderate showers",
    82: "Heavy showers",
    95: "Thunderstorm",
}


def _infer_city_from_memory() -> str:
    for q in ("home city", "city", "lives in", "location"):
        hits = MEMORY.search(q, limit=5)
        for h in hits:
            m = re.search(
                r"(?:city is|lives in|located in|location is|in)\s+([A-Za-z][A-Za-z \-]{1,35})",
                h.fact,
                flags=re.IGNORECASE,
            )
            if m:
                return m.group(1).strip()
    return ""


@tool(
    "get_weather",
    "Fetch current weather and 3-day forecast for a city. If city is omitted, checks WALCOM's memory "
    "for the user's home city.",
    params={"city": {"type": "string", "description": "City name, e.g. 'Johannesburg' or 'London'"}},
)
def get_weather(city: str = ""):
    target_city = city.strip() or _infer_city_from_memory()
    if not target_city:
        return ask("Which city should I check the weather for? (Tell me once and I can remember it.)")

    try:
        with httpx.Client(timeout=8.0) as client:
            geo = client.get(
                "https://geocoding-api.open-meteo.com/v1/search",
                params={"name": target_city, "count": 1, "language": "en", "format": "json"},
            )
            geo.raise_for_status()
            results = geo.json().get("results") or []
            if not results:
                return ask(f"Couldn't find a city matching '{target_city}'.")

            loc = results[0]
            lat, lon = loc["latitude"], loc["longitude"]
            place = f"{loc['name']}, {loc.get('country', '')}".strip(", ")

            wx = client.get(
                "https://api.open-meteo.com/v1/forecast",
                params={
                    "latitude": lat,
                    "longitude": lon,
                    "current": "temperature_2m,apparent_temperature,relative_humidity_2m,wind_speed_10m,weather_code",
                    "daily": "temperature_2m_max,temperature_2m_min,precipitation_probability_max",
                    "forecast_days": 3,
                    "timezone": "auto",
                },
            )
            wx.raise_for_status()
            payload = wx.json()
    except Exception as e:
        return failed(f"Couldn't reach the weather service: {e}")

    cur = payload.get("current") or {}
    temp = cur.get("temperature_2m")
    feels = cur.get("apparent_temperature")
    hum = cur.get("relative_humidity_2m")
    wind = cur.get("wind_speed_10m")
    cond = WMO_CODES.get(int(cur.get("weather_code", -1)), "Variable conditions")

    daily = payload.get("daily") or {}
    forecast = []
    dates = daily.get("time") or []
    highs = daily.get("temperature_2m_max") or []
    lows = daily.get("temperature_2m_min") or []
    rain = daily.get("precipitation_probability_max") or []
    for i in range(min(3, len(dates))):
        forecast.append(
            {
                "date": dates[i],
                "high_c": highs[i] if i < len(highs) else None,
                "low_c": lows[i] if i < len(lows) else None,
                "rain_prob_pct": rain[i] if i < len(rain) else None,
            }
        )

    summary = f"{place}: {temp}°C ({cond}, feels like {feels}°C, humidity {hum}%, wind {wind} km/h)."
    return done(
        summary,
        {
            "location": place,
            "temperature_c": temp,
            "feels_like_c": feels,
            "condition": cond,
            "humidity_pct": hum,
            "wind_kmh": wind,
            "forecast_3d": forecast,
        },
    )
