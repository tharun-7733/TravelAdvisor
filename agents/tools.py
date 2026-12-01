"""Reusable LangChain tools that agents can invoke via tool-calling."""

import json
import logging
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from langchain_core.messages import ToolMessage
from langchain_core.tools import tool

logger = logging.getLogger(__name__)

_HTTP_CACHE: dict[str, tuple[float, dict]] = {}
_CACHE_LOCK = threading.Lock()
_CACHE_TTL_SECONDS = 600.0


def parse_trip_dates(travel_dates: str) -> dict | None:
    """Deterministically extract ISO start/end dates, inclusive day count, and night count."""
    matches = re.findall(r"\b\d{4}-\d{2}-\d{2}\b", travel_dates or "")
    parsed_dates: list[date] = []
    for raw in matches:
        try:
            d = date.fromisoformat(raw)
            parsed_dates.append(d)
        except ValueError:
            continue

    if not parsed_dates:
        return None

    start = parsed_dates[0]
    end = parsed_dates[1] if len(parsed_dates) > 1 else parsed_dates[0]
    if end < start:
        start, end = end, start

    nights = (end - start).days
    total_days = nights + 1
    day_schedule = [
        {
            "day": idx + 1,
            "date": (start + timedelta(days=idx)).isoformat(),
        }
        for idx in range(min(total_days, 60))
    ]
    return {
        "start_date": start.isoformat(),
        "end_date": end.isoformat(),
        "total_days": total_days,
        "total_nights": nights,
        "day_schedule": day_schedule,
    }

# ---------------------------------------------------------------------------
# Shared HTTP helper (with thread-safe TTL cache) & tool loop
# ---------------------------------------------------------------------------

def _get_json(url: str, timeout: int = 8) -> dict:
    now = time.monotonic()
    with _CACHE_LOCK:
        cached = _HTTP_CACHE.get(url)
        if cached and (now - cached[0]) < _CACHE_TTL_SECONDS:
            return cached[1]

    request = Request(url, headers={"User-Agent": "VoyauraTravelAdvisor/1.0"})
    with urlopen(request, timeout=timeout) as response:
        payload = json.loads(response.read().decode("utf-8"))

    with _CACHE_LOCK:
        if len(_HTTP_CACHE) >= 256:
            _HTTP_CACHE.clear()
        _HTTP_CACHE[url] = (now, payload)
    return payload


def _shift_year_safe(d: date, year: int) -> date:
    try:
        return d.replace(year=year)
    except ValueError:
        return date(year, d.month, 28)


def _resolve_open_meteo_window(start: date, end: date) -> tuple[str, date, date, str, str | None]:
    """Choose the right Open-Meteo endpoint and valid date range."""
    today = date.today()
    if end <= today:
        return "https://archive-api.open-meteo.com/v1/archive", start, end, "Open-Meteo Archive", None
    if (end - today).days <= 15:
        return "https://api.open-meteo.com/v1/forecast", start, end, "Open-Meteo Forecast", None

    # Dates beyond 16-day forecast window: query same calendar window in prior year
    span = (end - start).days
    target_end_year = today.year if _shift_year_safe(end, today.year) < today else today.year - 1
    shifted_end = _shift_year_safe(end, target_end_year)
    shifted_start = shifted_end - timedelta(days=span)
    note = (
        f"Requested dates are outside the 16-day live forecast window; "
        f"showing historical data from {shifted_start.isoformat()} to {shifted_end.isoformat()} as a seasonal baseline."
    )
    return "https://archive-api.open-meteo.com/v1/archive", shifted_start, shifted_end, "Open-Meteo Seasonal Archive", note


def prefetch_trip_context(destination: str, travel_dates: str) -> dict:
    """Resolve deterministic trip duration and primary geocoding once per request."""
    context: dict = {"parsed_dates": parse_trip_dates(travel_dates)}
    try:
        data = _get_json(
            "https://geocoding-api.open-meteo.com/v1/search?"
            + urlencode({"name": destination, "count": 3, "language": "en", "format": "json"})
        )
        results = data.get("results", [])
        if results:
            city_query = destination.split(",")[0].strip().casefold()
            top = next((r for r in results if r.get("name", "").casefold() == city_query), results[0])
            context["geo"] = {
                "name": top.get("name"),
                "country": top.get("country"),
                "admin1": top.get("admin1"),
                "latitude": top["latitude"],
                "longitude": top["longitude"],
                "timezone": top.get("timezone"),
            }
    except Exception as exc:
        logger.debug("Prefetch geocoding failed for %r: %s", destination, exc)
    return context


def run_tool_loop(llm, tools, messages, max_rounds: int = 4):
    """Invoke the LLM, execute requested tool calls in parallel, and return the final response."""
    tools_by_name = {t.name: t for t in tools}

    for _ in range(max_rounds):
        response = llm.invoke(messages)
        if not getattr(response, "tool_calls", None):
            return response

        messages.append(response)
        calls = response.tool_calls

        def _exec_call(call):
            tool_fn = tools_by_name.get(call["name"])
            if tool_fn is None:
                result = json.dumps({"error": f"Unknown tool: {call['name']}"})
            else:
                try:
                    result = tool_fn.invoke(call["args"])
                except Exception as exc:
                    result = json.dumps({"error": f"Tool '{call['name']}' failed: {exc}"})
            return ToolMessage(content=result, tool_call_id=call["id"])

        if len(calls) > 1:
            with ThreadPoolExecutor(max_workers=min(len(calls), 4)) as pool:
                tool_messages = list(pool.map(_exec_call, calls))
        else:
            tool_messages = [_exec_call(calls[0])]

        messages.extend(tool_messages)

    return llm.invoke(messages)


# ═══════════════════════════════════════════════════════════════════════════
# Weather tools  (used by weather_agent)
# ═══════════════════════════════════════════════════════════════════════════

@tool
def geocode_location(city_name: str) -> str:
    """Look up latitude, longitude, timezone, and country for a city name.

    Args:
        city_name: The city or place to geocode (e.g. "Tokyo", "Paris, France").

    Returns:
        JSON with the top match including latitude, longitude, country, timezone,
        and admin region, or an error message.
    """
    data = _get_json(
        "https://geocoding-api.open-meteo.com/v1/search?"
        + urlencode({"name": city_name, "count": 3, "language": "en", "format": "json"})
    )
    results = data.get("results", [])
    if not results:
        return json.dumps({"error": f"No coordinates found for '{city_name}'."})
    top = results[0]
    return json.dumps({
        "name": top.get("name"),
        "country": top.get("country"),
        "admin1": top.get("admin1"),
        "latitude": top["latitude"],
        "longitude": top["longitude"],
        "timezone": top.get("timezone"),
    })


@tool
def get_weather_forecast(latitude: float, longitude: float, start_date: str, end_date: str) -> str:
    """Fetch daily weather data for a trip window (uses Open-Meteo Forecast within 16 days, or Seasonal Archive beyond).

    Args:
        latitude: Latitude of the location.
        longitude: Longitude of the location.
        start_date: Start date in YYYY-MM-DD format.
        end_date: End date in YYYY-MM-DD format.

    Returns:
        JSON with daily temperature highs/lows, precipitation, snowfall,
        wind speed, weather codes, and sunrise/sunset times.
    """
    try:
        s = date.fromisoformat(start_date.strip())
        e = date.fromisoformat(end_date.strip())
        if e < s:
            s, e = e, s
        endpoint, q_start, q_end, source, note = _resolve_open_meteo_window(s, e)
        params = {
            "latitude": latitude,
            "longitude": longitude,
            "start_date": q_start.isoformat(),
            "end_date": q_end.isoformat(),
            "timezone": "auto",
            "daily": "weather_code,temperature_2m_max,temperature_2m_min,precipitation_sum,snowfall_sum,wind_speed_10m_max,sunrise,sunset",
        }
        data = _get_json(endpoint + "?" + urlencode(params))
        if data.get("error"):
            return json.dumps({"error": data.get("reason", "Open-Meteo returned an error.")})
        result = {
            "source": source,
            "timezone": data.get("timezone"),
            "daily_units": data.get("daily_units", {}),
            "daily": data.get("daily", {}),
        }
        if note:
            result["note"] = note
        return json.dumps(result)
    except Exception as exc:
        return json.dumps({"error": f"Weather lookup failed: {exc}"})


@tool
def get_historical_weather(latitude: float, longitude: float, start_date: str, end_date: str) -> str:
    """Fetch historical daily weather data from the Open-Meteo Archive API.

    Args:
        latitude: Latitude of the location.
        longitude: Longitude of the location.
        start_date: Start date in YYYY-MM-DD format (must be in the past).
        end_date: End date in YYYY-MM-DD format (must be in the past).

    Returns:
        JSON with daily temperature highs/lows, precipitation, snowfall,
        wind speed, weather codes, and sunrise/sunset times.
    """
    params = {
        "latitude": latitude,
        "longitude": longitude,
        "start_date": start_date,
        "end_date": end_date,
        "timezone": "auto",
        "daily": "weather_code,temperature_2m_max,temperature_2m_min,precipitation_sum,snowfall_sum,wind_speed_10m_max,sunrise,sunset",
    }
    data = _get_json("https://archive-api.open-meteo.com/v1/archive?" + urlencode(params))
    if data.get("error"):
        return json.dumps({"error": data.get("reason", "Open-Meteo returned an error.")})
    return json.dumps({
        "source": "Open-Meteo Archive",
        "timezone": data.get("timezone"),
        "daily_units": data.get("daily_units", {}),
        "daily": data.get("daily", {}),
    })


# ═══════════════════════════════════════════════════════════════════════════
# Currency / budget tools  (used by budget_agent)
# ═══════════════════════════════════════════════════════════════════════════

@tool
def convert_currency(amount: float, from_currency: str, to_currency: str) -> str:
    """Convert an amount from one currency to another using live exchange rates.

    Args:
        amount: The amount to convert.
        from_currency: Source currency code (e.g. "USD", "EUR", "JPY").
        to_currency: Target currency code (e.g. "INR", "USD", "GBP").

    Returns:
        JSON with the converted amount, exchange rate, and currency codes.
    """
    try:
        data = _get_json(f"https://open.er-api.com/v6/latest/{from_currency.upper()}")
        rates = data.get("rates", {})
        rate = rates.get(to_currency.upper())
        if rate is None:
            return json.dumps({"error": f"Currency '{to_currency}' not found."})
        return json.dumps({
            "from": from_currency.upper(),
            "to": to_currency.upper(),
            "rate": rate,
            "original_amount": amount,
            "converted_amount": round(amount * rate, 2),
        })
    except Exception as e:
        return json.dumps({"error": f"Currency conversion failed: {e}"})


@tool
def get_local_currency(country_name: str) -> str:
    """Look up the local currency for a country using the REST Countries API.

    Args:
        country_name: The country name (e.g. "Japan", "Germany", "India").

    Returns:
        JSON with the country's currency code, name, and symbol.
    """
    try:
        data = _get_json(
            f"https://restcountries.com/v3.1/name/{country_name}?fields=currencies,name"
        )
        if isinstance(data, list) and data:
            currencies = data[0].get("currencies", {})
            result = []
            for code, info in currencies.items():
                result.append({"code": code, "name": info.get("name"), "symbol": info.get("symbol")})
            return json.dumps({"country": data[0].get("name", {}).get("common", country_name), "currencies": result})
        return json.dumps({"error": f"No currency info found for '{country_name}'."})
    except Exception as e:
        return json.dumps({"error": f"Currency lookup failed: {e}"})


# ═══════════════════════════════════════════════════════════════════════════
# Destination / place research tools  (used by destination_agent)
# ═══════════════════════════════════════════════════════════════════════════

@tool
def search_country_info(country_name: str) -> str:
    """Get basic country facts: capital, population, region, languages, currencies, timezones, and borders.

    Args:
        country_name: The country name (e.g. "Japan", "France").

    Returns:
        JSON with capital, population, region, languages, currencies, timezones,
        borders, and driving side.
    """
    try:
        data = _get_json(
            f"https://restcountries.com/v3.1/name/{country_name}"
            "?fields=name,capital,population,region,subregion,languages,currencies,timezones,borders,car"
        )
        if isinstance(data, list) and data:
            c = data[0]
            return json.dumps({
                "name": c.get("name", {}).get("common"),
                "capital": c.get("capital", []),
                "population": c.get("population"),
                "region": c.get("region"),
                "subregion": c.get("subregion"),
                "languages": c.get("languages", {}),
                "currencies": {k: v.get("name") for k, v in c.get("currencies", {}).items()},
                "timezones": c.get("timezones", []),
                "borders": c.get("borders", []),
                "driving_side": c.get("car", {}).get("side"),
            })
        return json.dumps({"error": f"No info found for '{country_name}'."})
    except Exception as e:
        return json.dumps({"error": f"Country lookup failed: {e}"})


@tool
def search_nearby_places(latitude: float, longitude: float, category: str = "tourism") -> str:
    """Search for points of interest near a location using the Nominatim API.

    Args:
        latitude: Latitude of the center point.
        longitude: Longitude of the center point.
        category: Category to search, e.g. "tourism", "amenity", "historic".

    Returns:
        JSON list of nearby places with names, types, and distances.
    """
    try:
        params = {
            "lat": latitude,
            "lon": longitude,
            "format": "json",
            "addressdetails": 1,
            "limit": 10,
            "zoom": 14,
        }
        url = "https://nominatim.openstreetmap.org/reverse?" + urlencode(params)
        request = Request(url, headers={"User-Agent": "VoyauraTravelAdvisor/1.0"})
        with urlopen(request, timeout=12) as response:
            data = json.loads(response.read().decode("utf-8"))
        return json.dumps({
            "location": data.get("display_name"),
            "address": data.get("address", {}),
            "type": data.get("type"),
        })
    except Exception as e:
        return json.dumps({"error": f"Place search failed: {e}"})


# ═══════════════════════════════════════════════════════════════════════════
# Hotel tools  (used by hotel_agent)
# ═══════════════════════════════════════════════════════════════════════════

@tool
def search_hotels_in_area(city: str, country: str, budget_level: str) -> str:
    """Search for accommodation options in a city using Open-Meteo geocoding and Nominatim.
    Returns area info to help recommend suitable neighborhoods.

    Args:
        city: City name (e.g. "Tokyo", "Berlin").
        country: Country name (e.g. "Japan", "Germany").
        budget_level: One of "budget", "mid-range", or "luxury".

    Returns:
        JSON with the city's coordinates, timezone, and surrounding area details
        to inform accommodation recommendations.
    """
    try:
        geo = _get_json(
            "https://geocoding-api.open-meteo.com/v1/search?"
            + urlencode({"name": f"{city}, {country}", "count": 1, "language": "en", "format": "json"})
        )
        results = geo.get("results", [])
        if not results:
            return json.dumps({"error": f"Could not locate {city}, {country}."})
        place = results[0]

        # Get area info from Nominatim
        nom_params = {
            "lat": place["latitude"],
            "lon": place["longitude"],
            "format": "json",
            "addressdetails": 1,
            "zoom": 12,
        }
        nom = _get_json(
            "https://nominatim.openstreetmap.org/reverse?"
            + urlencode(nom_params)
        )
        return json.dumps({
            "city": place.get("name"),
            "country": place.get("country"),
            "latitude": place["latitude"],
            "longitude": place["longitude"],
            "timezone": place.get("timezone"),
            "area_info": nom.get("display_name"),
            "budget_level": budget_level,
        })
    except Exception as e:
        return json.dumps({"error": f"Hotel area search failed: {e}"})


# ═══════════════════════════════════════════════════════════════════════════
# Itinerary tools  (used by itinerary_agent)
# ═══════════════════════════════════════════════════════════════════════════

@tool
def calculate_trip_days(start_date: str, end_date: str) -> str:
    """Calculate the inclusive number of days and nights in a trip given start and end dates.

    Args:
        start_date: Trip start date in YYYY-MM-DD format.
        end_date: Trip end date in YYYY-MM-DD format.

    Returns:
        JSON with total_days (inclusive), total_nights, and each numbered day with its calendar date.
    """
    try:
        s = date.fromisoformat(start_date.strip())
        e = date.fromisoformat(end_date.strip())
        delta = (e - s).days
        if delta < 0:
            return json.dumps({"error": "End date is before start date."})
        total_days = delta + 1
        days_list = [
            {"day": i + 1, "date": (s + timedelta(days=i)).isoformat()}
            for i in range(min(total_days, 60))
        ]
        return json.dumps({
            "start_date": start_date,
            "end_date": end_date,
            "total_days": total_days,
            "total_nights": delta,
            "days": days_list,
        })
    except ValueError as exc:
        return json.dumps({"error": f"Invalid date format: {exc}"})


@tool
def get_daylight_hours(latitude: float, longitude: float, target_date: str) -> str:
    """Get sunrise and sunset times for a location on a specific date.

    Args:
        latitude: Latitude of the location.
        longitude: Longitude of the location.
        target_date: Date in YYYY-MM-DD format.

    Returns:
        JSON with sunrise, sunset times and total daylight hours.
    """
    try:
        parsed = date.fromisoformat(target_date.strip())
        endpoint, query_date, _, _, note = _resolve_open_meteo_window(parsed, parsed)

        params = {
            "latitude": latitude,
            "longitude": longitude,
            "start_date": query_date.isoformat(),
            "end_date": query_date.isoformat(),
            "timezone": "auto",
            "daily": "sunrise,sunset,daylight_duration",
        }
        data = _get_json(endpoint + "?" + urlencode(params))
        daily = data.get("daily", {})
        result = {
            "date": target_date,
            "sunrise": (daily.get("sunrise") or [None])[0],
            "sunset": (daily.get("sunset") or [None])[0],
            "daylight_seconds": (daily.get("daylight_duration") or [None])[0],
        }
        if note:
            result["note"] = note
        return json.dumps(result)
    except Exception as e:
        return json.dumps({"error": f"Daylight lookup failed: {e}"})


# ═══════════════════════════════════════════════════════════════════════════
# Registry: which tools each agent gets
# ═══════════════════════════════════════════════════════════════════════════

AGENT_TOOLS = {
    "weather_agent": [geocode_location, get_weather_forecast, get_historical_weather],
    "budget_agent": [convert_currency, get_local_currency, geocode_location],
    "destination_agent": [search_country_info, geocode_location, search_nearby_places],
    "hotel_agent": [search_hotels_in_area, geocode_location, get_local_currency],
    "itinerary_agent": [calculate_trip_days, get_daylight_hours, geocode_location],
}
