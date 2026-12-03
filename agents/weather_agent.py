"""Direct weather retrieval from Open-Meteo (no API key required)."""

from agents.tools import fetch_weather_data_structured, parse_trip_dates


def run_weather_agent(state: dict) -> dict:
    destination = state["destination"]
    ctx = state.get("trip_context") or {}
    geo = ctx.get("geo")
    dates = ctx.get("parsed_dates") or parse_trip_dates(state["travel_dates"])
    if not geo or not dates:
        return {"weather_info": "Weather data could not be retrieved: destination coordinates or valid trip dates are unavailable."}

    try:
        data = fetch_weather_data_structured(
            geo["latitude"], geo["longitude"], dates["start_date"], dates["end_date"]
        )
        daily = data.get("daily") or {}
        units = data.get("daily_units") or {}
        lines = [f"Daily forecast / historical weather for {destination} ({data.get('source', 'Open-Meteo')}):"]
        for i, day in enumerate(daily.get("time") or []):
            low = (daily.get("temperature_2m_min") or [None] * 0)
            high = (daily.get("temperature_2m_max") or [None] * 0)
            rain = (daily.get("precipitation_sum") or [None] * 0)
            wind = (daily.get("wind_speed_10m_max") or [None] * 0)
            parts = [day]
            if i < len(low) and i < len(high) and low[i] is not None and high[i] is not None:
                parts.append(f"{low[i]}–{high[i]}{units.get('temperature_2m_max', '°C')}")
            if i < len(rain) and rain[i] is not None:
                parts.append(f"precipitation {rain[i]} {units.get('precipitation_sum', 'mm')}")
            if i < len(wind) and wind[i] is not None:
                parts.append(f"wind up to {wind[i]} {units.get('wind_speed_10m_max', 'km/h')}")
            lines.append(" — ".join(parts))
        if data.get("note"):
            lines.append(data["note"])
        citation = {
            "section": "weather", "agent": "weather_agent", "provider": data.get("source", "Open-Meteo"),
            "title": f"Daily weather data ({dates['start_date']} to {dates['end_date']})",
            "detail": f"{len(daily.get('time') or [])} day(s); timezone {data.get('timezone') or 'local'}",
            "url": data.get("source_url", "https://open-meteo.com/"),
        }
        return {"weather_info": "\n".join(lines), "citations": [citation]}
    except Exception as exc:
        return {"weather_info": f"Weather data could not be retrieved for {destination}: {exc}"}
