"""Direct weather retrieval from Open-Meteo with wttr.in and climate guide fallbacks."""

from agents.tools import _now_utc_iso, fetch_climate_fallback, fetch_weather_data_structured, parse_trip_dates

_WMO_CODES = {
    0: "Clear sky",
    1: "Mainly clear",
    2: "Partly cloudy",
    3: "Overcast",
    45: "Fog",
    48: "Rime fog",
    51: "Light drizzle",
    53: "Moderate drizzle",
    55: "Dense drizzle",
    56: "Freezing drizzle",
    57: "Dense freezing drizzle",
    61: "Light rain",
    63: "Moderate rain",
    65: "Heavy rain",
    66: "Light freezing rain",
    67: "Heavy freezing rain",
    71: "Light snow",
    73: "Moderate snow",
    75: "Heavy snow",
    77: "Snow grains",
    80: "Light rain showers",
    81: "Moderate rain showers",
    82: "Heavy rain showers",
    85: "Light snow showers",
    86: "Heavy snow showers",
    95: "Thunderstorm",
    96: "Thunderstorm with hail",
    99: "Severe thunderstorm",
}


def _describe_condition(code_val, text_val) -> str:
    if text_val:
        return str(text_val).strip()
    if code_val is not None:
        try:
            return _WMO_CODES.get(int(code_val), f"Weather code {code_val}")
        except (TypeError, ValueError):
            pass
    return "Variable conditions"


def _fmt_time(raw: str | None) -> str:
    if not raw:
        return ""
    if "T" in raw:
        return raw.split("T", 1)[1][:5]
    return raw.strip()


def _packing_checklist(lows: list, highs: list, rains: list, winds: list) -> list[str]:
    items = ["Comfortable walking shoes with good grip"]
    min_temp = min((float(v) for v in lows if v is not None), default=None)
    max_temp = max((float(v) for v in highs if v is not None), default=None)
    max_rain = max((float(v) for v in rains if v is not None), default=0.0)
    max_wind = max((float(v) for v in winds if v is not None), default=0.0)

    if min_temp is not None:
        if min_temp <= 5:
            items.append("Insulated warm coat, thermal base layers, gloves & scarf")
        elif min_temp <= 14:
            items.append("Warm mid-layer fleece or sweater and a packable jacket for evenings")
        else:
            items.append("Light breathable clothing for mild/warm temperatures")
    if max_temp is not None and max_temp >= 25:
        items.append("Sunscreen, sunglasses, sun hat & refillable water bottle")
    if max_rain >= 1.0:
        items.append("Waterproof rain jacket or compact travel umbrella")
    if max_wind >= 22.0:
        items.append("Windproof outer shell for breezy afternoons")
    items.append("Daypack, portable power bank & universal travel adapter")
    return items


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
            codes = daily.get("weather_code") or []
            conditions = daily.get("conditions") or []
            sunrise = daily.get("sunrise") or []
            sunset = daily.get("sunset") or []
            temp_unit = units.get("temperature_2m_max", "°C")
            rain_unit = units.get("precipitation_sum", "mm")
            wind_unit = units.get("wind_speed_10m_max", "km/h")

            lines = [
                f"**Source:** {source} · **Timezone:** {data.get('timezone') or geo.get('timezone') or 'local'}",
                "",
                "| Date | Conditions | Temperature | Precipitation | Wind | Daylight |",
                "| --- | --- | --- | --- | --- | --- |",
            ]
            for i, day in enumerate(daily.get("time") or []):
                cond = _describe_condition(codes[i] if i < len(codes) else None, conditions[i] if i < len(conditions) else None)
                temp_str = (
                    f"{low[i]}–{high[i]}{temp_unit}"
                    if i < len(low) and i < len(high) and low[i] is not None and high[i] is not None
                    else "—"
                )
                rain_str = f"{rain[i]} {rain_unit}" if i < len(rain) and rain[i] is not None else "—"
                wind_str = f"Up to {wind[i]} {wind_unit}" if i < len(wind) and wind[i] is not None else "—"
                sr = _fmt_time(sunrise[i] if i < len(sunrise) else None)
                ss = _fmt_time(sunset[i] if i < len(sunset) else None)
                daylight_str = f"{sr} – {ss}" if sr and ss else "—"
                lines.append(f"| {day} | {cond} | {temp_str} | {rain_str} | {wind_str} | {daylight_str} |")

            if data.get("note"):
                lines.extend(["", f"> {data['note']}"])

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
                    lines.extend(["", f"**Seasonal climate context ({climate['provider']}):**", "", climate["content"]])
                    citations.append(_climate_citation(climate, "Seasonal climate context supplementing short-range fallback"))

            packing = _packing_checklist(low, high, rain, wind)
            lines.extend(["", "### Packing checklist", *[f"- {item}" for item in packing]])

            return {"weather_info": "\n".join(lines), "citations": citations}
        except Exception as exc:
            climate = fetch_climate_fallback(destination, ctx)
            if climate:
                lines = [
                    f"**Seasonal climate guide for {destination} ({climate['provider']})**",
                    "",
                    climate["content"],
                    "",
                    f"> Note: Live daily forecast was temporarily unavailable ({exc}).",
                    "",
                    "### Packing checklist",
                    "- Comfortable walking shoes & versatile layered clothing",
                    "- Compact rain umbrella or light waterproof shell",
                    "- Daypack, portable charger & travel documents",
                ]
                return {
                    "weather_info": "\n".join(lines),
                    "citations": [_climate_citation(climate, "Seasonal climate reference (live API unavailable)")],
                }
            return {"weather_info": f"Weather data could not be retrieved for {destination}: {exc}"}

    climate = fetch_climate_fallback(destination, ctx)
    if climate:
        lines = [
            f"**Seasonal climate guide for {destination} ({climate['provider']})**",
            "",
            climate["content"],
            "",
            "> Note: Specific ISO trip dates or coordinates were unavailable for daily Open-Meteo lookups.",
            "",
            "### Packing checklist",
            "- Comfortable walking shoes & versatile layered clothing",
            "- Compact rain umbrella or light waterproof shell",
            "- Daypack, portable charger & travel documents",
        ]
        return {
            "weather_info": "\n".join(lines),
            "citations": [_climate_citation(climate, "Seasonal climate reference")],
        }
    return {"weather_info": "Weather data could not be retrieved: destination coordinates or valid trip dates are unavailable."}
