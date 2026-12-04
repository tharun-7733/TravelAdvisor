"""Direct weather retrieval from Open-Meteo with wttr.in and climate guide fallbacks."""

from agents.tools import _now_utc_iso, fetch_climate_fallback, fetch_weather_data_structured, parse_trip_dates


def _climate_citation(climate: dict, detail: str) -> dict:
    return {
        "section": "weather",
        "agent": "weather_agent",
        "provider": climate["provider"],
        "title": climate["title"],
        "detail": detail,
        "url": climate["url"],
        "retrieved_at": _now_utc_iso(),
    }


def run_weather_agent(state: dict) -> dict:
    destination = state["destination"]
    ctx = state.get("trip_context") or {}
    geo = ctx.get("geo")
    dates = ctx.get("parsed_dates") or parse_trip_dates(state["travel_dates"])

    if geo and dates:
        try:
            data = fetch_weather_data_structured(
                geo["latitude"], geo["longitude"], dates["start_date"], dates["end_date"]
            )
            daily = data.get("daily") or {}
            units = data.get("daily_units") or {}
            source = data.get("source", "Open-Meteo")
            low = daily.get("temperature_2m_min") or []
            high = daily.get("temperature_2m_max") or []
            rain = daily.get("precipitation_sum") or []
            wind = daily.get("wind_speed_10m_max") or []
            conditions = daily.get("conditions") or []

            lines = [f"Daily forecast / historical weather for {destination} ({source}):"]
            for i, day in enumerate(daily.get("time") or []):
                parts = [day]
                if i < len(low) and i < len(high) and low[i] is not None and high[i] is not None:
                    parts.append(f"{low[i]}–{high[i]}{units.get('temperature_2m_max', '°C')}")
                if i < len(conditions) and conditions[i]:
                    parts.append(str(conditions[i]))
                if i < len(rain) and rain[i] is not None:
                    parts.append(f"precipitation {rain[i]} {units.get('precipitation_sum', 'mm')}")
                if i < len(wind) and wind[i] is not None:
                    parts.append(f"wind up to {wind[i]} {units.get('wind_speed_10m_max', 'km/h')}")
                lines.append(" — ".join(parts))

            if data.get("note"):
                lines.append(data["note"])

            citations = [
                {
                    "section": "weather",
                    "agent": "weather_agent",
                    "provider": source,
                    "title": f"Daily weather data ({dates['start_date']} to {dates['end_date']})",
                    "detail": f"{len(daily.get('time') or [])} day(s); timezone {data.get('timezone') or 'local'}",
                    "url": data.get("source_url", "https://open-meteo.com/"),
                    "retrieved_at": _now_utc_iso(),
                }
            ]

            if source == "wttr.in Fallback Forecast":
                climate = fetch_climate_fallback(destination, ctx)
                if climate:
                    lines.append("")
                    lines.append(f"Seasonal climate overview ({climate['provider']}):")
                    lines.append(climate["content"])
                    citations.append(_climate_citation(climate, "Seasonal climate context supplementing short-range fallback"))

            return {"weather_info": "\n".join(lines), "citations": citations}
        except Exception as exc:
            climate = fetch_climate_fallback(destination, ctx)
            if climate:
                lines = [
                    f"Seasonal climate guide for {destination} ({climate['provider']}):",
                    climate["content"],
                    f"Note: Live daily forecast was temporarily unavailable ({exc}).",
                ]
                return {
                    "weather_info": "\n".join(lines),
                    "citations": [_climate_citation(climate, "Seasonal climate reference (live API unavailable)")],
                }
            return {"weather_info": f"Weather data could not be retrieved for {destination}: {exc}"}

    climate = fetch_climate_fallback(destination, ctx)
    if climate:
        lines = [
            f"Seasonal climate guide for {destination} ({climate['provider']}):",
            climate["content"],
            "Note: Destination coordinates or valid trip dates were unavailable for daily Open-Meteo lookups.",
        ]
        return {
            "weather_info": "\n".join(lines),
            "citations": [_climate_citation(climate, "Seasonal climate reference")],
        }
    return {"weather_info": "Weather data could not be retrieved: destination coordinates or valid trip dates are unavailable."}
