"""Reusable LangChain tools that agents can invoke via tool-calling."""

import json
import logging
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from urllib.error import HTTPError
from urllib.parse import quote, urlencode, urlparse
from urllib.request import Request, urlopen

from langchain_core.messages import ToolMessage
from langchain_core.tools import tool

logger = logging.getLogger(__name__)

_HTTP_CACHE: dict[str, tuple[float, dict]] = {}
_RATE_LIMIT_COOLDOWN: dict[str, float] = {}
_CACHE_LOCK = threading.Lock()
_CACHE_TTL_SECONDS = 600.0
_RATE_LIMIT_COOLDOWN_SECONDS = 120.0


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
    host = urlparse(url).netloc.lower()
    with _CACHE_LOCK:
        cached = _HTTP_CACHE.get(url)
        if cached and (now - cached[0]) < _CACHE_TTL_SECONDS:
            return cached[1]
        cooldown_until = _RATE_LIMIT_COOLDOWN.get(host, 0.0)
        if cooldown_until > now:
            raise RuntimeError(f"Rate-limit cooldown active for {host} (HTTP 429)")

    last_exc: Exception | None = None
    payload = None
    for attempt in range(2):
        request = Request(
            url,
            headers={"User-Agent": "VoyauraTravelAdvisor/1.0 (https://github.com/tharun-7733/TravelAdvisor)"},
        )
        try:
            with urlopen(request, timeout=timeout) as response:
                payload = json.loads(response.read().decode("utf-8"))
            break
        except HTTPError as exc:
            last_exc = exc
            if exc.code == 429:
                retry_after = exc.headers.get("Retry-After") if exc.headers else None
                delay = 0.8
                if retry_after and retry_after.strip().isdigit():
                    delay = float(retry_after.strip())
                # If the upstream asks us to wait longer than 2s or still 429s after one retry,
                # engage a temporary host cooldown so callers fail over immediately.
                if attempt == 0 and delay <= 2.0:
                    time.sleep(delay)
                    continue
                with _CACHE_LOCK:
                    _RATE_LIMIT_COOLDOWN[host] = time.monotonic() + _RATE_LIMIT_COOLDOWN_SECONDS
                raise
            if exc.code in (500, 502, 503, 504) and attempt == 0:
                time.sleep(0.6)
                continue
            raise

    if payload is None:
        if last_exc is not None:
            raise last_exc
        raise RuntimeError(f"Empty response from {url}")

    with _CACHE_LOCK:
        if len(_HTTP_CACHE) >= 256:
            _HTTP_CACHE.clear()
        _HTTP_CACHE[url] = (time.monotonic(), payload)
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


_COUNTRY_ALIAS_TO_ISO = {
    "uk": "GB",
    "u.k.": "GB",
    "great britain": "GB",
    "england": "GB",
    "usa": "US",
    "u.s.a.": "US",
    "us": "US",
    "u.s.": "US",
    "united states": "US",
    "uae": "AE",
    "u.a.e.": "AE",
    "south korea": "KR",
    "north korea": "KP",
    "russia": "RU",
    "vietnam": "VN",
    "czechia": "CZ",
    "czech republic": "CZ",
    "turkey": "TR",
    "turkiye": "TR",
}


def _geocode_place(query: str) -> dict | None:
    """Resolve city/region coordinates via Open-Meteo with Nominatim fallback."""
    cleaned = (query or "").strip()
    if not cleaned:
        return None

    parts = [p.strip() for p in cleaned.split(",") if p.strip()]
    city_part = parts[0] if parts else cleaned
    country_hint = parts[1].casefold() if len(parts) > 1 else ""
    hint_iso = _COUNTRY_ALIAS_TO_ISO.get(country_hint, country_hint.upper() if len(country_hint) == 2 else "")

    def _om_search(name: str) -> list[dict]:
        try:
            data = _get_json(
                "https://geocoding-api.open-meteo.com/v1/search?"
                + urlencode({"name": name, "count": 5, "language": "en", "format": "json"})
            )
            return data.get("results") or []
        except Exception as exc:
            logger.debug("Open-Meteo geocoding failed for %r: %s", name, exc)
            return []

    used_cleaned = True
    results = _om_search(cleaned)
    if not results and city_part != cleaned:
        results = _om_search(city_part)
        used_cleaned = False

    if results:
        def _score(item: dict) -> tuple[int, int, float]:
            name_match = int(item.get("name", "").casefold() == city_part.casefold())
            country_match = 0
            if hint_iso and item.get("country_code", "").upper() == hint_iso:
                country_match = 2
            elif country_hint and country_hint in item.get("country", "").casefold():
                country_match = 2
            return (country_match, name_match, float(item.get("population") or 0))

        top = max(results, key=_score)
        search_q = cleaned if used_cleaned else city_part
        return {
            "name": top.get("name"),
            "country": top.get("country"),
            "country_code": top.get("country_code"),
            "admin1": top.get("admin1"),
            "latitude": top["latitude"],
            "longitude": top["longitude"],
            "timezone": top.get("timezone"),
            "source": "Open-Meteo Geocoding",
            "source_url": "https://geocoding-api.open-meteo.com/v1/search?"
            + urlencode({"name": search_q, "count": 5, "language": "en", "format": "json"}),
        }

    # Fallback: OpenStreetMap Nominatim (handles "London, UK", "New York, USA", "Kyoto Japan", sub-regions)
    try:
        nom_url = (
            "https://nominatim.openstreetmap.org/search?"
            + urlencode({"q": cleaned, "format": "jsonv2", "addressdetails": 1, "limit": 1, "accept-language": "en"})
        )
        nom_results = _get_json(nom_url)
        if isinstance(nom_results, list) and nom_results:
            top = nom_results[0]
            addr = top.get("address") or {}
            name = (
                addr.get("city")
                or addr.get("town")
                or addr.get("village")
                or addr.get("state")
                or top.get("name")
                or city_part
            )
            lat = float(top["lat"])
            lon = float(top["lon"])
            return {
                "name": name,
                "country": addr.get("country"),
                "country_code": (addr.get("country_code") or "").upper() or None,
                "admin1": addr.get("state") or addr.get("region"),
                "latitude": lat,
                "longitude": lon,
                "timezone": None,
                "source": "OpenStreetMap Nominatim",
                "source_url": f"https://www.openstreetmap.org/?mlat={lat}&mlon={lon}#map=12/{lat}/{lon}",
            }
    except Exception as exc:
        logger.debug("Nominatim geocoding fallback failed for %r: %s", cleaned, exc)

    return None


def _lookup_country(country_query: str) -> dict | None:
    """Resolve country metadata and currency via apicountries.com (replaces deprecated restcountries.com)."""
    cleaned = (country_query or "").strip()
    if not cleaned:
        return None

    iso = _COUNTRY_ALIAS_TO_ISO.get(cleaned.casefold())
    if not iso and len(cleaned) in (2, 3) and cleaned.isalpha():
        iso = cleaned.upper()

    try:
        if iso:
            url = f"https://www.apicountries.com/alpha/{quote(iso)}"
            data = _get_json(url)
            if isinstance(data, dict) and data.get("name"):
                return {**data, "_source_url": url}
        else:
            url = f"https://www.apicountries.com/name/{quote(cleaned)}"
            data = _get_json(url)
            if isinstance(data, list) and data:
                q_lower = cleaned.casefold()
                exact = [c for c in data if (c.get("name") or "").casefold() == q_lower]
                if exact:
                    return {**exact[0], "_source_url": url}
                prefix = [c for c in data if (c.get("name") or "").casefold().startswith(q_lower)]
                candidates = prefix or data
                best = max(candidates, key=lambda c: int(c.get("population") or 0))
                return {**best, "_source_url": url}
    except Exception as exc:
        logger.debug("apicountries lookup failed for %r: %s", cleaned, exc)

    return None


def _wttr_fallback(latitude: float, longitude: float, start_date: date, end_date: date) -> dict | None:
    """Fallback near-term forecast via wttr.in when Open-Meteo is unreachable."""
    try:
        url = f"https://wttr.in/{latitude},{longitude}?format=j1"
        raw = _get_json(url, timeout=8)
        days = raw.get("weather") or []
        if not days:
            return None
        daily = {
            "time": [d.get("date") for d in days],
            "temperature_2m_max": [float(d["maxtempC"]) for d in days if "maxtempC" in d],
            "temperature_2m_min": [float(d["mintempC"]) for d in days if "mintempC" in d],
            "sunrise": [(d.get("astronomy") or [{}])[0].get("sunrise") for d in days],
            "sunset": [(d.get("astronomy") or [{}])[0].get("sunset") for d in days],
            "conditions": [((d.get("hourly") or [{}])[len(d.get("hourly") or []) // 2].get("weatherDesc") or [{}])[0].get("value") for d in days],
        }
        return {
            "source": "wttr.in Fallback Forecast",
            "source_url": url,
            "timezone": None,
            "daily_units": {"temperature_2m_max": "°C", "temperature_2m_min": "°C"},
            "daily": daily,
            "note": f"Open-Meteo was unavailable; showing short-range fallback forecast covering {start_date.isoformat()} to {end_date.isoformat()}.",
        }
    except Exception as exc:
        logger.debug("wttr.in fallback failed: %s", exc)
        return None


def _now_utc_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _clean_wikitext(raw: str, max_chars: int = 1800) -> str:
    """Convert MediaWiki / Wikivoyage markup into concise, readable travel text."""
    text = raw or ""
    # Extract Wikivoyage sleeppricerange template into readable text
    text = re.sub(
        r"\{\{\s*sleeppricerange\s*\|\s*([^|}]*)\|\s*([^|}]*)\|\s*([^}]*)\}\}",
        r"Typical nightly lodging ranges — Budget: \1 | Mid-range: \2 | Splurge: \3.",
        text,
        flags=re.IGNORECASE,
    )
    # Extract named listing templates (see, do, eat, sleep, drink, buy) into readable bullets
    def _listing_repl(m):
        body = m.group(1)
        fields = {}
        for part in body.split("|"):
            if "=" in part:
                k, v = part.split("=", 1)
                fields[k.strip().lower()] = v.strip()
        name = fields.get("name", "")
        if not name:
            return ""
        extras = [fields[k] for k in ("address", "directions", "price", "content") if fields.get(k)]
        summary = " — ".join([name] + extras[:2])
        return f"• {summary}"

    text = re.sub(r"\{\{\s*(?:see|do|eat|drink|sleep|buy|listing)\s*\|([^}]+)\}\}", _listing_repl, text, flags=re.IGNORECASE)
    # Remove file/image links and remaining templates
    text = re.sub(r"\[\[(?:File|Image):[^\]]+\]\]", "", text, flags=re.IGNORECASE)
    text = re.sub(r"\{\{[^{}]*\}\}", "", text)
    text = re.sub(r"\{\{[^{}]*\}\}", "", text)
    # [[Target|Label]] -> Label, [[Target]] -> Target
    text = re.sub(r"\[\[[^|\]]+\|([^\]]+)\]\]", r"\1", text)
    text = re.sub(r"\[\[([^\]]+)\]\]", r"\1", text)
    # External links [http://... label] -> label
    text = re.sub(r"\[https?://[^\s\]]+\s+([^\]]+)\]", r"\1", text)
    text = re.sub(r"\[https?://[^\]]+\]", "", text)
    text = re.sub(r"'''?", "", text)
    text = re.sub(r"<[^>]+>", "", text)
    text = text.replace("&ndash;", "–").replace("&mdash;", "—").replace("&nbsp;", " ")
    text = re.sub(r"^=+\s*(.*?)\s*=+$", r"\1:", text, flags=re.MULTILINE)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()[:max_chars]


def _resolve_wiki_title(domain: str, query: str) -> tuple[str | None, str | None]:
    """Resolve an article title and canonical URL on Wikivoyage or Wikipedia."""
    cleaned = (query or "").strip()
    if not cleaned:
        return None, None
    city_part = cleaned.split(",")[0].strip()
    for candidate in ([city_part, cleaned] if city_part != cleaned else [cleaned]):
        try:
            res = _get_json(
                f"https://{domain}/w/api.php?"
                + urlencode({"action": "opensearch", "search": candidate, "limit": 1, "namespace": 0, "format": "json"})
            )
            if isinstance(res, list) and len(res) >= 4 and res[1]:
                return res[1][0], res[3][0]
        except Exception as exc:
            logger.debug("Opensearch failed on %s for %r: %s", domain, candidate, exc)
    return None, None


def _fetch_wikivoyage_guide(query: str) -> dict | None:
    """Fetch structured travel guide excerpts from Wikivoyage (Get in, See, Eat, Sleep)."""
    title, url = _resolve_wiki_title("en.wikivoyage.org", query)
    if not title or not url:
        return None

    def _get_summary():
        data = _get_json(
            "https://en.wikivoyage.org/w/api.php?"
            + urlencode({
                "action": "query",
                "prop": "extracts",
                "titles": title,
                "explaintext": 1,
                "exchars": 900,
                "redirects": 1,
                "format": "json",
            })
        )
        pages = (data.get("query") or {}).get("pages") or {}
        return next(iter(pages.values()), {}).get("extract", "")

    def _get_sections():
        data = _get_json(
            "https://en.wikivoyage.org/w/api.php?"
            + urlencode({"action": "parse", "page": title, "prop": "sections", "redirects": 1, "format": "json"})
        )
        return (data.get("parse") or {}).get("sections") or []

    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            f_sum = pool.submit(_get_summary)
            f_sec = pool.submit(_get_sections)
            summary = f_sum.result()
            sections_meta = f_sec.result()
    except Exception as exc:
        logger.debug("Wikivoyage fetch failed for %r: %s", title, exc)
        return None

    wanted = {
        "climate": ("climate", "weather"),
        "get_in": ("get in",),
        "get_around": ("get around",),
        "see": ("see", "do"),
        "eat": ("eat",),
        "sleep": ("sleep",),
    }
    chosen: dict[str, tuple[str, str]] = {}
    for sec in sections_meta:
        line_lower = (sec.get("line") or "").strip().casefold()
        for key, aliases in wanted.items():
            if key not in chosen and line_lower in aliases:
                chosen[key] = (sec["index"], sec["anchor"])

    def _fetch_section(item: tuple[str, tuple[str, str]]) -> tuple[str, str, str]:
        key, (sec_idx, anchor) = item
        data = _get_json(
            "https://en.wikivoyage.org/w/api.php?"
            + urlencode({
                "action": "query",
                "prop": "revisions",
                "rvprop": "content",
                "rvslots": "main",
                "rvsection": sec_idx,
                "titles": title,
                "redirects": 1,
                "format": "json",
            })
        )
        pages = (data.get("query") or {}).get("pages") or {}
        page = next(iter(pages.values()), {})
        raw = ((page.get("revisions") or [{}])[0].get("slots") or {}).get("main", {}).get("*", "")
        return key, _clean_wikitext(raw, max_chars=1400), f"{url}#{anchor}"

    sections_text: dict[str, str] = {}
    section_urls: dict[str, str] = {}
    if chosen:
        with ThreadPoolExecutor(max_workers=min(len(chosen), 2)) as pool:
            for key, cleaned_txt, sec_url in pool.map(_fetch_section, chosen.items()):
                if cleaned_txt:
                    sections_text[key] = cleaned_txt
                    section_urls[key] = sec_url

    return {
        "title": title,
        "url": url,
        "summary": summary.strip(),
        "sections": sections_text,
        "section_urls": section_urls,
    }


def _fetch_wikipedia_climate(topic: str) -> dict | None:
    """Fetch the Climate section (and canonical section URL) from Wikipedia if available."""
    title, page_url = _resolve_wiki_title("en.wikipedia.org", topic)
    if not title:
        return None
    base_url = page_url or f"https://en.wikipedia.org/wiki/{quote(title.replace(' ', '_'))}"
    try:
        sec_data = _get_json(
            "https://en.wikipedia.org/w/api.php?"
            + urlencode({"action": "parse", "page": title, "prop": "sections", "redirects": 1, "format": "json"})
        )
        sections = (sec_data.get("parse") or {}).get("sections") or []
        target = next(
            (s for s in sections if (s.get("line") or "").strip().casefold() in ("climate", "weather", "climate and weather")),
            None,
        )
        if not target:
            return None
        content_data = _get_json(
            "https://en.wikipedia.org/w/api.php?"
            + urlencode({
                "action": "query",
                "prop": "revisions",
                "rvprop": "content",
                "rvslots": "main",
                "rvsection": target["index"],
                "titles": title,
                "redirects": 1,
                "format": "json",
            })
        )
        pages = (content_data.get("query") or {}).get("pages") or {}
        page = next(iter(pages.values()), {})
        raw = ((page.get("revisions") or [{}])[0].get("slots") or {}).get("main", {}).get("*", "")
        cleaned = _clean_wikitext(raw, max_chars=2200)
        if not cleaned:
            return None
        return {
            "title": f"{title} — Climate",
            "url": f"{base_url}#{target['anchor']}",
            "content": cleaned,
        }
    except Exception as exc:
        logger.debug("Wikipedia climate fetch failed for %r: %s", topic, exc)
        return None


def fetch_weather_data_structured(latitude: float, longitude: float, start_date: str, end_date: str) -> dict:
    """Fetch structured daily weather data (Open-Meteo Forecast/Archive with wttr.in fallback)."""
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
    try:
        url = endpoint + "?" + urlencode(params)
        data = _get_json(url)
        if data.get("error"):
            raise RuntimeError(data.get("reason", "Open-Meteo returned an error."))
        result = {
            "source": source,
            "source_url": url,
            "timezone": data.get("timezone"),
            "daily_units": data.get("daily_units", {}),
            "daily": data.get("daily", {}),
        }
        if note:
            result["note"] = note
        return result
    except Exception as om_exc:
        fallback = _wttr_fallback(latitude, longitude, s, e)
        if fallback:
            return fallback
        raise RuntimeError(f"Weather lookup failed: {om_exc}") from om_exc


def fetch_climate_fallback(destination: str, trip_context: dict | None = None) -> dict | None:
    """Return seasonal climate guidance from prefetched Wikivoyage or Wikipedia when live weather fails."""
    ctx = trip_context or {}
    wv = ctx.get("wikivoyage")
    if not wv:
        wv = _fetch_wikivoyage_guide(destination)

    if wv:
        wv_climate = (wv.get("sections") or {}).get("climate")
        if wv_climate:
            return {
                "provider": "Wikivoyage",
                "title": f"{wv.get('title', destination)} — Climate & Best Time to Visit",
                "url": (wv.get("section_urls") or {}).get("climate") or wv.get("url") or "https://en.wikivoyage.org/",
                "content": wv_climate,
            }

    wp_climate = _fetch_wikipedia_climate(destination)
    if wp_climate:
        return {
            "provider": "Wikipedia",
            "title": wp_climate.get("title") or f"{destination} — Climate",
            "url": wp_climate.get("url") or "https://en.wikipedia.org/",
            "content": wp_climate.get("content", ""),
        }
    return None


def _fetch_wikipedia_summary(topic: str) -> dict | None:
    """Fetch verified encyclopedic summary and article URL from Wikipedia."""
    title, _ = _resolve_wiki_title("en.wikipedia.org", topic)
    if not title:
        return None
    try:
        data = _get_json(f"https://en.wikipedia.org/api/rest_v1/page/summary/{quote(title)}")
        extract = (data.get("extract") or "").strip()
        if not extract:
            return None
        return {
            "title": data.get("title") or title,
            "description": data.get("description") or "",
            "extract": extract[:1200],
            "url": ((data.get("content_urls") or {}).get("desktop") or {}).get("page")
            or f"https://en.wikipedia.org/wiki/{quote(title.replace(' ', '_'))}",
        }
    except Exception as exc:
        logger.debug("Wikipedia summary failed for %r: %s", topic, exc)
        return None


_RAIL_BOOKING_BY_COUNTRY = {
    "IN": ("IRCTC Indian Railways", "https://www.irctc.co.in/nget/train-search", "Official Indian Railways train routes & ticket booking"),
    "JP": ("JR East / Shinkansen", "https://www.eki-net.com/en/jreast-train-reservation/Top/Index", "Official Japan Railways & Shinkansen ticket booking"),
    "GB": ("National Rail UK", "https://www.nationalrail.co.uk/", "UK national train times, fares & ticket booking"),
    "US": ("Amtrak", "https://www.amtrak.com/home.html", "US intercity rail schedules & ticket booking"),
    "CA": ("VIA Rail Canada", "https://www.viarail.ca/en", "Canadian intercity train schedules & booking"),
}
for _eu in ("FR", "DE", "IT", "ES", "NL", "CH", "AT", "BE", "PT", "SE", "NO", "DK", "PL", "CZ", "HU", "GR", "IE"):
    _RAIL_BOOKING_BY_COUNTRY[_eu] = ("Rail Europe", "https://www.raileurope.com/", "European high-speed and regional train booking")


def build_transport_booking_sources(
    destination: str,
    geo: dict | None = None,
    parsed_dates: dict | None = None,
    country_info: dict | None = None,
    origin: str = "",
    origin_geo: dict | None = None,
) -> list[dict[str, str]]:
    """Build clickable flight, train, and multi-modal route booking sources for reaching destination."""
    clean_dest = (destination or "").strip()
    if not clean_dest:
        return []
    clean_origin = (origin or "").strip()
    dest_slug = quote((clean_dest.split(",")[0].strip() or clean_dest).replace(" ", "-"))
    origin_slug = quote((clean_origin.split(",")[0].strip() or clean_origin).replace(" ", "-")) if clean_origin else ""
    route_label = f"{clean_origin} → {clean_dest}" if clean_origin else clean_dest

    flight_query = f"Flights from {clean_origin} to {clean_dest}" if clean_origin else f"Flights to {clean_dest}"
    if parsed_dates and parsed_dates.get("start_date"):
        flight_query += f" on {parsed_dates['start_date']}"
        if parsed_dates.get("end_date") and parsed_dates["end_date"] != parsed_dates["start_date"]:
            flight_query += f" returning {parsed_dates['end_date']}"

    r2r_url = (
        f"https://www.rome2rio.com/map/{origin_slug}/{dest_slug}"
        if origin_slug and origin_slug.casefold() != dest_slug.casefold()
        else f"https://www.rome2rio.com/s/{dest_slug}"
    )

    sources: list[dict[str, str]] = [
        {
            "mode": "Flight",
            "provider": "Google Flights",
            "title": f"Flight search & fare comparison ({route_label})",
            "detail": "Compare airline schedules, nearby airports, and live flight prices",
            "url": "https://www.google.com/travel/flights?" + urlencode({"q": flight_query}),
        },
        {
            "mode": "Flight / Train / Bus",
            "provider": "Rome2Rio",
            "title": f"Multi-modal routes (flight, train, bus): {route_label}",
            "detail": "Compare available air, rail, bus, and ferry connections & typical fare bands",
            "url": r2r_url,
        },
    ]

    dest_cc = ((geo or {}).get("country_code") or (country_info or {}).get("alpha2Code") or "").upper()
    origin_cc = ((origin_geo or {}).get("country_code") or "").upper()
    rail_cc = dest_cc if dest_cc in _RAIL_BOOKING_BY_COUNTRY else (origin_cc if origin_cc in _RAIL_BOOKING_BY_COUNTRY else "")
    if rail_cc:
        rail_provider, rail_url, rail_detail = _RAIL_BOOKING_BY_COUNTRY[rail_cc]
        sources.append({
            "mode": "Train",
            "provider": rail_provider,
            "title": f"Train routes & rail ticket booking ({route_label})",
            "detail": rail_detail,
            "url": rail_url,
        })
    return sources


def prefetch_trip_context(destination: str, travel_dates: str, origin: str = "") -> dict:
    """Resolve deterministic dates, geocoding, Wikivoyage guide, Wikipedia overview, currency, and FX once per request."""
    parsed_dates = parse_trip_dates(travel_dates)
    clean_origin = (origin or "").strip()
    citations: list[dict] = []
    context: dict = {"parsed_dates": parsed_dates, "citations": citations}
    if clean_origin:
        context["origin"] = clean_origin
    retrieved_at = _now_utc_iso()

    with ThreadPoolExecutor(max_workers=4 if clean_origin else 3) as pool:
        f_geo = pool.submit(_geocode_place, destination)
        f_wv = pool.submit(_fetch_wikivoyage_guide, destination)
        f_wp = pool.submit(_fetch_wikipedia_summary, destination)
        f_origin_geo = pool.submit(_geocode_place, clean_origin) if clean_origin else None
        geo = f_geo.result()
        wv = f_wv.result()
        wp = f_wp.result()
        origin_geo = f_origin_geo.result() if f_origin_geo else None

    if origin_geo:
        context["origin_geo"] = origin_geo

    if wv:
        context["wikivoyage"] = wv
        sec_urls = wv.get("section_urls") or {}
        citations.append({
            "section": "overview",
            "agent": "prefetch",
            "provider": "Wikivoyage",
            "title": f"{wv['title']} Travel Guide — Overview & Getting In",
            "detail": (wv.get("summary") or "")[:140],
            "url": sec_urls.get("get_in") or wv["url"],
            "retrieved_at": retrieved_at,
        })
        if wv.get("sections", {}).get("see") or wv.get("sections", {}).get("eat"):
            citations.append({
                "section": "itinerary",
                "agent": "prefetch",
                "provider": "Wikivoyage",
                "title": f"{wv['title']} Travel Guide — Sights, Activities & Dining",
                "detail": "Curated landmarks, districts, and local dining recommendations",
                "url": sec_urls.get("see") or wv["url"],
                "retrieved_at": retrieved_at,
            })
        if wv.get("sections", {}).get("sleep"):
            citations.append({
                "section": "stay",
                "agent": "prefetch",
                "provider": "Wikivoyage",
                "title": f"{wv['title']} Travel Guide — Where to Sleep & Price Tiers",
                "detail": "Neighborhoods, lodging categories, and local nightly rate benchmarks",
                "url": sec_urls.get("sleep") or wv["url"],
                "retrieved_at": retrieved_at,
            })
            citations.append({
                "section": "budget",
                "agent": "prefetch",
                "provider": "Wikivoyage",
                "title": f"{wv['title']} Travel Guide — Local Lodging & Dining Price Benchmarks",
                "detail": "Community-verified accommodation and meal cost tiers",
                "url": sec_urls.get("sleep") or wv["url"],
                "retrieved_at": retrieved_at,
            })

    if wp:
        context["wikipedia"] = wp
        citations.append({
            "section": "overview",
            "agent": "prefetch",
            "provider": "Wikipedia",
            "title": f"{wp['title']} — Encyclopedia Reference",
            "detail": wp.get("description") or wp.get("extract", "")[:120],
            "url": wp["url"],
            "retrieved_at": retrieved_at,
        })

    if geo:
        context["geo"] = geo
        citations.append({
            "section": "overview",
            "agent": "prefetch",
            "provider": geo.get("source", "Open-Meteo Geocoding"),
            "title": f"Coordinates & timezone for {geo.get('name') or destination}",
            "detail": f"{geo.get('name')}, {geo.get('country')} ({geo.get('latitude')}, {geo.get('longitude')})"
            + (f" · {geo.get('timezone')}" if geo.get("timezone") else ""),
            "url": geo.get("source_url", "https://open-meteo.com/en/docs/geocoding-api"),
            "retrieved_at": retrieved_at,
        })
        country_query = geo.get("country_code") or geo.get("country")
        if country_query:
            country = _lookup_country(country_query)
            if country:
                currencies = [
                    {"code": c.get("code"), "name": c.get("name"), "symbol": c.get("symbol")}
                    for c in (country.get("currencies") or [])
                    if c.get("code")
                ]
                context["country_info"] = {
                    "name": country.get("name"),
                    "alpha2Code": country.get("alpha2Code"),
                    "capital": country.get("capital"),
                    "region": country.get("region"),
                    "languages": [l.get("name") for l in (country.get("languages") or []) if l.get("name")],
                    "currencies": currencies,
                    "timezones": country.get("timezones", []),
                }
                curr_label = ", ".join(f"{c['code']} ({c['name']})" for c in currencies)
                citations.append({
                    "section": "overview",
                    "agent": "prefetch",
                    "provider": "ApiCountries",
                    "title": f"Country facts & local currency for {country.get('name')}",
                    "detail": f"Capital: {country.get('capital') or 'N/A'}"
                    + (f" · Currency: {curr_label}" if curr_label else ""),
                    "url": country.get("_source_url", "https://www.apicountries.com/"),
                    "retrieved_at": retrieved_at,
                })
                local_code = currencies[0]["code"] if currencies else None
                if local_code and local_code != "USD":
                    try:
                        fx_url = "https://open.er-api.com/v6/latest/USD"
                        fx = _get_json(fx_url)
                        rate = (fx.get("rates") or {}).get(local_code)
                        if rate is not None:
                            context["fx_usd"] = {"to": local_code, "rate": rate}
                            citations.append({
                                "section": "budget",
                                "agent": "prefetch",
                                "provider": "ExchangeRate-API",
                                "title": f"Live USD → {local_code} exchange rate",
                                "detail": f"1 USD = {rate} {local_code}",
                                "url": fx_url,
                                "retrieved_at": retrieved_at,
                            })
                    except Exception as exc:
                        logger.debug("Prefetch FX failed for %s: %s", local_code, exc)

    booking_sources = build_transport_booking_sources(
        destination,
        geo=context.get("geo"),
        parsed_dates=parsed_dates,
        country_info=context.get("country_info"),
        origin=clean_origin,
        origin_geo=context.get("origin_geo"),
    )
    if booking_sources:
        context["booking_sources"] = booking_sources
        route_label = f"{clean_origin} → {destination}" if clean_origin else destination
        for src in booking_sources:
            citations.append({
                "section": "overview",
                "agent": "prefetch",
                "provider": src["provider"],
                "title": src["title"],
                "detail": f"{src['mode']} · {src['detail']}",
                "url": src["url"],
                "retrieved_at": retrieved_at,
            })
            if src["mode"] in ("Flight", "Train"):
                citations.append({
                    "section": "budget",
                    "agent": "prefetch",
                    "provider": src["provider"],
                    "title": f"{src['mode']} fare reference — {route_label}",
                    "detail": f"Check live {src['mode'].lower()} ticket fares for trip budgeting",
                    "url": src["url"],
                    "retrieved_at": retrieved_at,
                })
    return context


_AGENT_TO_SECTION = {
    "destination_agent": "overview",
    "itinerary_agent": "itinerary",
    "budget_agent": "budget",
    "hotel_agent": "stay",
    "weather_agent": "weather",
}


def _build_tool_citation(agent_name: str | None, tool_name: str, args: dict, raw_result: str) -> dict | None:
    """Create a structured citation record from a successful tool invocation."""
    try:
        payload = json.loads(raw_result)
    except Exception:
        return None
    if not isinstance(payload, dict) or payload.get("error"):
        return None

    section = _AGENT_TO_SECTION.get(agent_name or "", "overview")
    retrieved_at = _now_utc_iso()

    if tool_name in ("get_weather_forecast", "get_historical_weather"):
        daily = payload.get("daily") or {}
        dates = daily.get("time") or []
        span = f"{dates[0]} to {dates[-1]}" if dates else f"{args.get('start_date')} to {args.get('end_date')}"
        return {
            "section": section,
            "agent": agent_name or "weather_agent",
            "provider": payload.get("source", "Open-Meteo"),
            "title": f"Daily weather measurements ({span})",
            "detail": f"Timezone: {payload.get('timezone') or 'local'} · {len(dates)} day(s) of temperature, precipitation & wind",
            "url": payload.get("source_url", "https://open-meteo.com/"),
            "retrieved_at": retrieved_at,
        }

    if tool_name == "get_daylight_hours":
        return {
            "section": section,
            "agent": agent_name or "itinerary_agent",
            "provider": payload.get("source", "Open-Meteo Astronomy"),
            "title": f"Sunrise & sunset times for {payload.get('date') or args.get('target_date')}",
            "detail": f"Sunrise {payload.get('sunrise')} · Sunset {payload.get('sunset')}",
            "url": payload.get("source_url", "https://open-meteo.com/"),
            "retrieved_at": retrieved_at,
        }

    if tool_name == "convert_currency":
        return {
            "section": section,
            "agent": agent_name or "budget_agent",
            "provider": payload.get("source", "ExchangeRate-API"),
            "title": f"Currency conversion ({payload.get('from')} → {payload.get('to')})",
            "detail": f"1 {payload.get('from')} = {payload.get('rate')} {payload.get('to')}",
            "url": payload.get("source_url", "https://open.er-api.com/v6/latest/USD"),
            "retrieved_at": retrieved_at,
        }

    if tool_name == "get_local_currency":
        currencies = payload.get("currencies") or []
        codes = ", ".join(c.get("code", "") for c in currencies if c.get("code"))
        return {
            "section": section,
            "agent": agent_name or "budget_agent",
            "provider": payload.get("source", "ApiCountries"),
            "title": f"Local currency for {payload.get('country') or args.get('country_name')}",
            "detail": f"Currency: {codes or 'verified'}",
            "url": payload.get("source_url", "https://www.apicountries.com/"),
            "retrieved_at": retrieved_at,
        }

    if tool_name == "search_country_info":
        return {
            "section": section,
            "agent": agent_name or "destination_agent",
            "provider": payload.get("source", "ApiCountries"),
            "title": f"Country metadata for {payload.get('name') or args.get('country_name')}",
            "detail": f"Capital: {payload.get('capital') or 'N/A'} · Languages: {', '.join(payload.get('languages') or [])}",
            "url": payload.get("source_url", "https://www.apicountries.com/"),
            "retrieved_at": retrieved_at,
        }

    if tool_name == "search_nearby_places":
        return {
            "section": section,
            "agent": agent_name or "destination_agent",
            "provider": payload.get("source", "OpenStreetMap Nominatim"),
            "title": "Local area & neighborhood context",
            "detail": str(payload.get("location") or "")[:140],
            "url": payload.get("source_url", "https://www.openstreetmap.org/"),
            "retrieved_at": retrieved_at,
        }

    if tool_name == "search_hotels_in_area":
        return {
            "section": section,
            "agent": agent_name or "hotel_agent",
            "provider": payload.get("source", "OpenStreetMap Nominatim & Open-Meteo"),
            "title": f"District & coordinate lookup for {payload.get('city') or args.get('city')}",
            "detail": str(payload.get("area_info") or "")[:140],
            "url": payload.get("source_url", "https://www.openstreetmap.org/"),
            "retrieved_at": retrieved_at,
        }

    if tool_name == "geocode_location":
        return {
            "section": section,
            "agent": agent_name or "overview",
            "provider": payload.get("source", "Open-Meteo Geocoding"),
            "title": f"Geocoding for {payload.get('name') or args.get('city_name')}",
            "detail": f"{payload.get('country')} ({payload.get('latitude')}, {payload.get('longitude')})",
            "url": payload.get("source_url", "https://open-meteo.com/"),
            "retrieved_at": retrieved_at,
        }

    if tool_name == "search_wikivoyage_guide":
        return {
            "section": section,
            "agent": agent_name or "destination_agent",
            "provider": "Wikivoyage",
            "title": f"{payload.get('title') or args.get('destination')} Travel Guide ({args.get('section', 'all')})",
            "detail": str(payload.get("summary") or "")[:140],
            "url": payload.get("url", "https://en.wikivoyage.org/"),
            "retrieved_at": retrieved_at,
        }

    if tool_name == "search_wikipedia_info":
        return {
            "section": section,
            "agent": agent_name or "destination_agent",
            "provider": "Wikipedia",
            "title": f"{payload.get('title') or args.get('topic')} — Encyclopedia Reference",
            "detail": str(payload.get("description") or payload.get("extract") or "")[:140],
            "url": payload.get("url", "https://en.wikipedia.org/"),
            "retrieved_at": retrieved_at,
        }

    return None


def run_tool_loop(
    llm,
    tools,
    messages,
    max_rounds: int = 4,
    agent_name: str | None = None,
    citations_out: list[dict] | None = None,
):
    """Invoke the LLM, execute requested tool calls in parallel, collect citations, and return the final response."""
    tools_by_name = {t.name: t for t in tools}

    for _ in range(max_rounds):
        response = llm.invoke(messages)
        if not getattr(response, "tool_calls", None):
            if (getattr(response, "content", "") or "").strip():
                return response
            break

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
            citation = _build_tool_citation(agent_name, call["name"], call.get("args") or {}, result)
            return ToolMessage(content=result, tool_call_id=call["id"]), citation

        if len(calls) > 1:
            with ThreadPoolExecutor(max_workers=min(len(calls), 4)) as pool:
                outcomes = list(pool.map(_exec_call, calls))
        else:
            outcomes = [_exec_call(calls[0])]

        for msg, citation in outcomes:
            messages.append(msg)
            if citations_out is not None and citation is not None:
                citations_out.append(citation)

    from langchain_core.messages import HumanMessage

    final_llm = getattr(llm, "_parent", llm)
    messages.append(
        HumanMessage(content="Do not call any more tools. Provide your complete final response now in the required format.")
    )
    return final_llm.invoke(messages)


# ═══════════════════════════════════════════════════════════════════════════
# Weather tools (used by the direct weather retriever)
# ═══════════════════════════════════════════════════════════════════════════

@tool
def geocode_location(city_name: str) -> str:
    """Look up latitude, longitude, timezone, country, and country code for a city or region.

    Args:
        city_name: The city or place to geocode (e.g. "Tokyo", "Paris, France", "London, UK").

    Returns:
        JSON with the top match including latitude, longitude, country, country_code,
        timezone, and admin region, or an error message.
    """
    place = _geocode_place(city_name)
    if not place:
        return json.dumps({"error": f"No coordinates found for '{city_name}'."})
    return json.dumps(place)


@tool
def get_weather_forecast(latitude: float, longitude: float, start_date: str, end_date: str) -> str:
    """Fetch daily weather data for a trip window (uses Open-Meteo Forecast within 16 days, Seasonal Archive beyond, with wttr.in fallback).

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
        return json.dumps(fetch_weather_data_structured(latitude, longitude, start_date, end_date))
    except Exception as exc:
        return json.dumps({"error": str(exc)})


@tool
def get_historical_weather(latitude: float, longitude: float, start_date: str, end_date: str) -> str:
    """Fetch historical daily weather data from the Open-Meteo Archive API.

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
        return json.dumps(fetch_weather_data_structured(latitude, longitude, start_date, end_date))
    except Exception as exc:
        return json.dumps({"error": str(exc)})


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
        fx_url = f"https://open.er-api.com/v6/latest/{from_currency.upper()}"
        data = _get_json(fx_url)
        rates = data.get("rates", {})
        rate = rates.get(to_currency.upper())
        if rate is None:
            return json.dumps({"error": f"Currency '{to_currency}' not found."})
        return json.dumps({
            "source": "ExchangeRate-API",
            "source_url": fx_url,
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
    """Look up the local currency for a country.

    Args:
        country_name: The country name or ISO code (e.g. "Japan", "JP", "Germany", "India", "UK").

    Returns:
        JSON with the country's currency code, name, and symbol.
    """
    try:
        country = _lookup_country(country_name)
        if country and country.get("currencies"):
            currencies = [
                {"code": c.get("code"), "name": c.get("name"), "symbol": c.get("symbol")}
                for c in country.get("currencies", [])
                if c.get("code")
            ]
            if currencies:
                return json.dumps({
                    "source": "ApiCountries",
                    "source_url": country.get("_source_url", "https://www.apicountries.com/"),
                    "country": country.get("name", country_name),
                    "currencies": currencies,
                })

        # Fallback: CountriesNow currency endpoint
        cn_url = "https://countriesnow.space/api/v0.1/countries/currency"
        cn = _get_json(cn_url)
        q = country_name.strip().casefold()
        for entry in cn.get("data", []):
            if entry.get("name", "").casefold() == q or entry.get("iso2", "").casefold() == q:
                return json.dumps({
                    "source": "CountriesNow",
                    "source_url": cn_url,
                    "country": entry.get("name"),
                    "currencies": [{"code": entry.get("currency"), "name": entry.get("currency"), "symbol": ""}],
                })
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
        country_name: The country name or ISO code (e.g. "Japan", "JP", "France", "UK").

    Returns:
        JSON with capital, population, region, languages, currencies, timezones,
        borders, and alpha2Code.
    """
    try:
        c = _lookup_country(country_name)
        if c:
            return json.dumps({
                "source": "ApiCountries",
                "source_url": c.get("_source_url", "https://www.apicountries.com/"),
                "name": c.get("name"),
                "alpha2Code": c.get("alpha2Code"),
                "capital": c.get("capital"),
                "population": c.get("population"),
                "region": c.get("region"),
                "subregion": c.get("subregion"),
                "languages": [l.get("name") for l in (c.get("languages") or []) if l.get("name")],
                "currencies": {
                    cur["code"]: cur.get("name")
                    for cur in (c.get("currencies") or [])
                    if cur.get("code")
                },
                "timezones": c.get("timezones", []),
                "borders": c.get("borders", []),
            })
        return json.dumps({"error": f"No info found for '{country_name}'."})
    except Exception as e:
        return json.dumps({"error": f"Country lookup failed: {e}"})


@tool
def search_nearby_places(latitude: float, longitude: float, category: str = "tourism") -> str:
    """Search for points of interest and neighborhood details near a location using the Nominatim API.

    Args:
        latitude: Latitude of the center point.
        longitude: Longitude of the center point.
        category: Category to search, e.g. "tourism", "amenity", "historic".

    Returns:
        JSON with location display name, address breakdown, and type.
    """
    try:
        params = {
            "lat": latitude,
            "lon": longitude,
            "format": "json",
            "addressdetails": 1,
            "accept-language": "en",
            "zoom": 14,
        }
        data = _get_json("https://nominatim.openstreetmap.org/reverse?" + urlencode(params))
        return json.dumps({
            "source": "OpenStreetMap Nominatim",
            "source_url": f"https://www.openstreetmap.org/?mlat={latitude}&mlon={longitude}#map=14/{latitude}/{longitude}",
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
    """Search for accommodation area context in a city using geocoding and Nominatim.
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
        place = _geocode_place(f"{city}, {country}" if country else city)
        if not place:
            return json.dumps({"error": f"Could not locate {city}, {country}."})

        nom_params = {
            "lat": place["latitude"],
            "lon": place["longitude"],
            "format": "json",
            "addressdetails": 1,
            "accept-language": "en",
            "zoom": 12,
        }
        nom = _get_json("https://nominatim.openstreetmap.org/reverse?" + urlencode(nom_params))
        lat = place["latitude"]
        lon = place["longitude"]
        return json.dumps({
            "source": "OpenStreetMap Nominatim & Open-Meteo",
            "source_url": f"https://www.openstreetmap.org/?mlat={lat}&mlon={lon}#map=13/{lat}/{lon}",
            "city": place.get("name"),
            "country": place.get("country"),
            "latitude": lat,
            "longitude": lon,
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
        endpoint, query_date, _, source, note = _resolve_open_meteo_window(parsed, parsed)

        params = {
            "latitude": latitude,
            "longitude": longitude,
            "start_date": query_date.isoformat(),
            "end_date": query_date.isoformat(),
            "timezone": "auto",
            "daily": "sunrise,sunset,daylight_duration",
        }
        url = endpoint + "?" + urlencode(params)
        data = _get_json(url)
        daily = data.get("daily", {})
        result = {
            "source": source,
            "source_url": url,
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
# Trusted Travel Guide & Encyclopedia tools
# ═══════════════════════════════════════════════════════════════════════════

@tool
def search_wikivoyage_guide(destination: str, section: str = "all") -> str:
    """Retrieve curated travel guide content from Wikivoyage (transit, sights, dining, lodging & price ranges).

    Args:
        destination: City or region name (e.g. "Kyoto", "Paris", "London").
        section: Specific section ("get_in", "get_around", "see", "eat", "sleep", or "all").

    Returns:
        JSON with Wikivoyage article summary, requested section text, and canonical Wikivoyage URLs.
    """
    guide = _fetch_wikivoyage_guide(destination)
    if not guide:
        return json.dumps({"error": f"No Wikivoyage guide found for '{destination}'."})

    sec_key = (section or "all").strip().lower()
    if sec_key != "all" and sec_key in guide.get("sections", {}):
        return json.dumps({
            "source": "Wikivoyage",
            "title": guide["title"],
            "url": guide["section_urls"].get(sec_key) or guide["url"],
            "section": sec_key,
            "content": guide["sections"][sec_key],
            "summary": guide["summary"][:400],
        })
    return json.dumps({
        "source": "Wikivoyage",
        "title": guide["title"],
        "url": guide["url"],
        "summary": guide["summary"],
        "sections": guide["sections"],
        "section_urls": guide["section_urls"],
    })


@tool
def search_wikipedia_info(topic: str) -> str:
    """Retrieve verified cultural, historical, or landmark background from Wikipedia.

    Args:
        topic: Destination, landmark, or neighborhood name (e.g. "Kyoto", "Fushimi Inari-taisha").

    Returns:
        JSON with article title, short description, extract, and canonical Wikipedia URL.
    """
    info = _fetch_wikipedia_summary(topic)
    if not info:
        return json.dumps({"error": f"No Wikipedia article found for '{topic}'."})
    return json.dumps({"source": "Wikipedia", **info})


# ═══════════════════════════════════════════════════════════════════════════
# Registry: which tools each agent gets
# ═══════════════════════════════════════════════════════════════════════════

AGENT_TOOLS = {
    "budget_agent": [convert_currency, get_local_currency, search_wikivoyage_guide, geocode_location],
    "destination_agent": [search_wikivoyage_guide, search_wikipedia_info, search_country_info, search_nearby_places, geocode_location],
    "hotel_agent": [search_wikivoyage_guide, search_hotels_in_area, get_local_currency, geocode_location],
    "itinerary_agent": [search_wikivoyage_guide, search_wikipedia_info, calculate_trip_days, get_daylight_hours, geocode_location],
}
