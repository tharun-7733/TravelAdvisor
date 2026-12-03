"""End-to-end Weather RAG Agent: multi-source ingestion, chunking, TF-IDF retrieval, and grounded generation."""

from __future__ import annotations

import logging
import math
import re
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import date, datetime, timezone

from langchain_core.messages import HumanMessage, SystemMessage

from LLM import llm_for_agent
from agents.weather_faiss_store import WeatherFAISSStore
from agents.tools import (
    _fetch_wikipedia_climate,
    _fetch_wikivoyage_guide,
    _geocode_place,
    fetch_weather_data_structured,
    parse_trip_dates,
)

logger = logging.getLogger(__name__)

_STOPWORDS = {
    "the", "and", "for", "with", "that", "this", "from", "are", "was", "were",
    "into", "during", "around", "about", "your", "their", "have", "has", "will",
    "can", "may", "not", "but", "all", "one", "two", "per", "also", "more",
}


@dataclass
class WeatherDocument:
    """Raw retrieved document before chunking."""

    provider: str
    title: str
    url: str
    text: str
    kind: str  # "meteorology" | "travel_guide" | "encyclopedia"


@dataclass
class WeatherChunk:
    """Indexed passage chunk used for RAG retrieval."""

    chunk_id: int
    provider: str
    title: str
    url: str
    text: str
    kind: str
    score: float = 0.0


def _now_utc_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _tokenize(text: str) -> list[str]:
    tokens = re.findall(r"[a-z0-9]+", (text or "").lower())
    return [t for t in tokens if len(t) > 1 and t not in _STOPWORDS]


def _format_meteorology_text(location_label: str, requested_dates: str, weather: dict) -> str:
    """Convert structured Open-Meteo / wttr.in JSON into rich, retrievable text passages."""
    daily = weather.get("daily") or {}
    units = weather.get("daily_units") or {}
    times = daily.get("time") or []
    tmax = daily.get("temperature_2m_max") or []
    tmin = daily.get("temperature_2m_min") or []
    precip = daily.get("precipitation_sum") or []
    snow = daily.get("snowfall_sum") or []
    wind = daily.get("wind_speed_10m_max") or []
    sunrise = daily.get("sunrise") or []
    sunset = daily.get("sunset") or []
    conds = daily.get("conditions") or []

    t_unit = units.get("temperature_2m_max", "°C")
    p_unit = units.get("precipitation_sum", "mm")
    w_unit = units.get("wind_speed_10m_max", "km/h")

    lines = [
        f"Location: {location_label}. Requested trip dates: {requested_dates}.",
        f"Data source: {weather.get('source', 'Open-Meteo')}. Timezone: {weather.get('timezone') or 'local'}.",
    ]
    if weather.get("note"):
        lines.append(f"Notice: {weather['note']}")

    valid_max = [v for v in tmax if v is not None]
    valid_min = [v for v in tmin if v is not None]
    valid_rain = [v for v in precip if v is not None]
    valid_snow = [v for v in snow if v is not None]
    valid_wind = [v for v in wind if v is not None]
    if valid_max and valid_min:
        rainy_days = sum(1 for v in valid_rain if v >= 1.0)
        lines.append(
            f"Summary across {len(times)} day(s): daytime highs {min(valid_max):.1f} to {max(valid_max):.1f}{t_unit}, "
            f"overnight lows {min(valid_min):.1f} to {max(valid_min):.1f}{t_unit}, "
            f"total precipitation {sum(valid_rain):.1f}{p_unit} across {rainy_days} rainy day(s)"
            + (f", total snowfall {sum(valid_snow):.1f}cm" if any(v > 0 for v in valid_snow) else "")
            + (f", peak wind {max(valid_wind):.1f}{w_unit}." if valid_wind else ".")
        )

    for idx, day_str in enumerate(times):
        parts = [f"Date {day_str}:"]
        if idx < len(tmin) and idx < len(tmax) and tmin[idx] is not None and tmax[idx] is not None:
            parts.append(f"temp {tmin[idx]}–{tmax[idx]}{t_unit}")
        if idx < len(precip) and precip[idx] is not None:
            parts.append(f"rain {precip[idx]}{p_unit}")
        if idx < len(snow) and snow[idx] is not None and snow[idx] > 0:
            parts.append(f"snow {snow[idx]}cm")
        if idx < len(wind) and wind[idx] is not None:
            parts.append(f"max wind {wind[idx]}{w_unit}")
        if idx < len(conds) and conds[idx]:
            parts.append(f"conditions {conds[idx]}")
        if idx < len(sunrise) and idx < len(sunset) and sunrise[idx] and sunset[idx]:
            sr = str(sunrise[idx]).split("T")[-1]
            ss = str(sunset[idx]).split("T")[-1]
            parts.append(f"daylight {sr}–{ss}")
        lines.append(" ".join(parts))

    return "\n".join(lines)


def collect_weather_documents(destination: str, travel_dates: str, trip_context: dict | None = None) -> list[WeatherDocument]:
    """Step 1 (Ingestion): Fetch meteorological data, Wikivoyage Climate guide, and Wikipedia Climate section."""
    ctx = trip_context or {}
    geo = ctx.get("geo") or _geocode_place(destination)
    parsed = ctx.get("parsed_dates") or parse_trip_dates(travel_dates)
    wv_cached = ctx.get("wikivoyage")
    docs: list[WeatherDocument] = []

    def _fetch_meteo() -> WeatherDocument | None:
        if not geo or not parsed:
            return None
        try:
            weather = fetch_weather_data_structured(
                geo["latitude"],
                geo["longitude"],
                parsed["start_date"],
                parsed["end_date"],
            )
            loc_label = ", ".join(filter(None, [geo.get("name"), geo.get("country")])) or destination
            req_range = f"{parsed['start_date']} to {parsed['end_date']}"
            return WeatherDocument(
                provider=weather.get("source", "Open-Meteo"),
                title=f"Weather measurements for {loc_label} ({req_range})",
                url=weather.get("source_url", "https://open-meteo.com/"),
                text=_format_meteorology_text(loc_label, req_range, weather),
                kind="meteorology",
            )
        except Exception as exc:
            logger.warning("Weather RAG meteorology fetch failed for %r: %s", destination, exc)
            return None

    def _fetch_wv_climate() -> WeatherDocument | None:
        guide = wv_cached or _fetch_wikivoyage_guide(destination)
        if not guide:
            return None
        climate_txt = (guide.get("sections") or {}).get("climate") or ""
        sec_url = (guide.get("section_urls") or {}).get("climate") or guide.get("url", "")
        if not climate_txt:
            return None
        return WeatherDocument(
            provider="Wikivoyage",
            title=f"{guide.get('title', destination)} Travel Guide — Climate",
            url=sec_url,
            text=climate_txt,
            kind="travel_guide",
        )

    def _fetch_wp_climate() -> WeatherDocument | None:
        wp_clim = _fetch_wikipedia_climate(destination)
        if not wp_clim:
            return None
        return WeatherDocument(
            provider="Wikipedia",
            title=wp_clim["title"],
            url=wp_clim["url"],
            text=wp_clim["content"],
            kind="encyclopedia",
        )

    with ThreadPoolExecutor(max_workers=3) as pool:
        results = [f.result() for f in (pool.submit(_fetch_meteo), pool.submit(_fetch_wv_climate), pool.submit(_fetch_wp_climate))]

    for doc in results:
        if doc is not None and doc.text.strip():
            docs.append(doc)
    return docs


def chunk_weather_documents(docs: list[WeatherDocument], chunk_size: int = 520, overlap: int = 80) -> list[WeatherChunk]:
    """Step 2 (Chunking): Split retrieved weather and climate documents into overlapping passages."""
    chunks: list[WeatherChunk] = []
    cid = 1

    for doc in docs:
        text = doc.text.strip()
        if doc.kind == "meteorology":
            # Keep summary header attached to daily batches so every meteorology chunk is self-contained
            lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
            header_lines = [ln for ln in lines if not ln.startswith("Date ")]
            day_lines = [ln for ln in lines if ln.startswith("Date ")]
            header = "\n".join(header_lines)
            if not day_lines:
                chunks.append(WeatherChunk(cid, doc.provider, doc.title, doc.url, header, doc.kind))
                cid += 1
                continue
            batch_size = 7
            for i in range(0, len(day_lines), batch_size):
                body = "\n".join(day_lines[i:i + batch_size])
                chunk_txt = f"{header}\n{body}" if i == 0 else f"{header_lines[0]}\n{body}"
                chunks.append(WeatherChunk(cid, doc.provider, doc.title, doc.url, chunk_txt, doc.kind))
                cid += 1
            continue

        if len(text) <= chunk_size:
            chunks.append(WeatherChunk(cid, doc.provider, doc.title, doc.url, text, doc.kind))
            cid += 1
            continue

        start = 0
        while start < len(text):
            end = min(len(text), start + chunk_size)
            if end < len(text):
                split_at = max(text.rfind(". ", start, end), text.rfind("\n", start, end))
                if split_at > start + chunk_size // 2:
                    end = split_at + 1
            piece = text[start:end].strip()
            if piece:
                chunks.append(WeatherChunk(cid, doc.provider, doc.title, doc.url, piece, doc.kind))
                cid += 1
            if end >= len(text):
                break
            start = max(start + 1, end - overlap)

    return chunks


def _build_retrieval_query(destination: str, travel_dates: str, parsed: dict | None) -> str:
    month_tokens: list[str] = []
    if parsed:
        for key in ("start_date", "end_date"):
            try:
                dt = date.fromisoformat(parsed[key])
                month_tokens.append(dt.strftime("%B").lower())
                month_tokens.append(dt.strftime("%b").lower())
            except Exception:
                pass
    extra = " ".join(dict.fromkeys(month_tokens))
    return (
        f"{destination} {travel_dates} {extra} "
        "weather climate temperature rain snow wind sunrise sunset forecast seasonal average clothing packing"
    )


def retrieve_top_chunks(chunks: list[WeatherChunk], query: str, top_k: int = 6) -> list[WeatherChunk]:
    """Step 3 (Indexing & Retrieval): Rank chunks with TF-IDF cosine similarity and ensure source diversity."""
    if not chunks:
        return []

    query_tokens = _tokenize(query)
    if not query_tokens:
        return chunks[:top_k]

    doc_tokens = [_tokenize(c.text + " " + c.title) for c in chunks]
    n_docs = len(chunks)
    df: Counter[str] = Counter()
    for toks in doc_tokens:
        df.update(set(toks))

    def _tfidf(tokens: list[str]) -> dict[str, float]:
        tf = Counter(tokens)
        vec: dict[str, float] = {}
        for term, count in tf.items():
            idf = math.log((1 + n_docs) / (1 + df.get(term, 0))) + 1.0
            vec[term] = (1.0 + math.log(count)) * idf
        norm = math.sqrt(sum(v * v for v in vec.values())) or 1.0
        return {k: v / norm for k, v in vec.items()}

    q_vec = _tfidf(query_tokens)
    scored: list[WeatherChunk] = []
    for chunk, toks in zip(chunks, doc_tokens):
        c_vec = _tfidf(toks)
        sim = sum(q_vec.get(t, 0.0) * w for t, w in c_vec.items())
        # Slight domain boost for direct trip meteorology measurements
        if chunk.kind == "meteorology":
            sim += 0.15
        scored.append(
            WeatherChunk(
                chunk_id=chunk.chunk_id,
                provider=chunk.provider,
                title=chunk.title,
                url=chunk.url,
                text=chunk.text,
                kind=chunk.kind,
                score=round(sim, 4),
            )
        )

    ranked = sorted(scored, key=lambda c: c.score, reverse=True)
    # Guarantee top chunk from each distinct source kind if available, then fill by score
    selected: list[WeatherChunk] = []
    used_ids: set[int] = set()
    for kind in ("meteorology", "travel_guide", "encyclopedia"):
        match = next((c for c in ranked if c.kind == kind), None)
        if match and match.chunk_id not in used_ids:
            selected.append(match)
            used_ids.add(match.chunk_id)

    for c in ranked:
        if len(selected) >= top_k:
            break
        if c.chunk_id not in used_ids:
            selected.append(c)
            used_ids.add(c.chunk_id)

    return selected


def run_weather_rag_agent(state: dict) -> dict:
    """Step 4 (Augmented Generation): Retrieve weather & climate chunks and synthesize a cited summary."""
    destination = state["destination"]
    travel_dates = state["travel_dates"]
    ctx = state.get("trip_context") or {}
    parsed = ctx.get("parsed_dates") or parse_trip_dates(travel_dates)

    docs = collect_weather_documents(destination, travel_dates, ctx)
    if not docs:
        return {
            "weather_info": "Weather and climate context could not be retrieved for these dates and destination.",
            "citations": [],
        }

    chunks = chunk_weather_documents(docs)
    query = _build_retrieval_query(destination, travel_dates, parsed)

    retrieval_mode = "FAISS cosine"
    total_indexed = len(chunks)
    try:
        faiss_store = WeatherFAISSStore()
        chunk_dicts = [
            {
                "provider": ch.provider,
                "title": ch.title,
                "url": ch.url,
                "kind": ch.kind,
                "text": ch.text,
            }
            for ch in chunks
        ]
        faiss_hits, total_indexed = faiss_store.upsert_and_search(
            destination=destination,
            travel_dates=travel_dates,
            chunks=chunk_dicts,
            query=query,
            top_k=6,
        )
        if faiss_hits:
            top_chunks = [
                WeatherChunk(
                    chunk_id=int(hit.get("vector_id", idx)) + 1,
                    provider=hit["provider"],
                    title=hit["title"],
                    url=hit["url"],
                    text=hit["text"],
                    kind=hit["kind"],
                    score=float(hit["score"]),
                )
                for idx, hit in enumerate(faiss_hits)
            ]
        else:
            top_chunks = retrieve_top_chunks(chunks, query, top_k=6)
            retrieval_mode = "TF-IDF fallback"
    except Exception as exc:
        logger.warning("FAISS retrieval failed; falling back to TF-IDF: %s", exc)
        top_chunks = retrieve_top_chunks(chunks, query, top_k=6)
        retrieval_mode = "TF-IDF fallback"

    # Deduplicate sources for citation metadata while indexing retrieved passages
    source_index_map: dict[tuple[str, str], int] = {}
    ordered_sources: list[WeatherChunk] = []
    for ch in top_chunks:
        key = (ch.provider, ch.url)
        if key not in source_index_map:
            source_index_map[key] = len(ordered_sources) + 1
            ordered_sources.append(ch)

    context_blocks = []
    for ch in top_chunks:
        src_num = source_index_map[(ch.provider, ch.url)]
        context_blocks.append(
            f"[Chunk {ch.chunk_id} | Source {src_num}: {ch.provider} | Score: {ch.score:.2f} | URL: {ch.url}]\n{ch.text}"
        )
    rag_context = "\n\n---\n\n".join(context_blocks)

    system = SystemMessage(content="""You are a travel weather and packing analyst powered by a Retrieval-Augmented Generation (RAG) pipeline.

GROUNDING RULES:
- Use ONLY the retrieved context passages provided below. Do not invent temperatures, rainfall, humidity, wind speeds, or forecasts absent from the passages.
- Cite sources inline using `[Source N]` notation matching the numbered sources in the retrieved context.
- If meteorological passages are marked as Seasonal Archive / historical baseline (for dates >16 days away), explicitly describe them as a historical seasonal baseline rather than a live forecast.
- Structure your response under these exact plain Markdown headings (never wrap headings in `**`):
  - `### Conditions` — concise bullets summarizing expected temperature range, rain/snow risk, wind, sunrise/sunset, and seasonal context.
  - `### Packing notes` — concise, actionable checklist items (one item per bullet) tailored to the conditions.""")

    human = HumanMessage(content=f"""Destination: {destination}
Trip dates: {travel_dates}

Retrieved Weather & Climate Context (Top {len(top_chunks)} of {len(chunks)} indexed chunks):
{rag_context}

Synthesize the retrieved weather measurements and climate guidance into `### Conditions` and `### Packing notes`.""")

    response = llm_for_agent("weather_rag_agent").invoke([system, human])
    cleaned_weather = re.sub(
        r"^\*\*\s*(#{1,6}\s+[^*\n]+?)\s*\*\*",
        r"\1",
        (response.content or "").strip(),
        flags=re.MULTILINE,
    )

    retrieved_at = _now_utc_iso()
    citations = [
        {
            "section": "weather",
            "agent": "weather_rag_agent",
            "provider": src.provider,
            "title": src.title,
            "detail": (
                f"{retrieval_mode} retrieval (score {src.score:.2f}, "
                f"{len([c for c in top_chunks if (c.provider, c.url) == (src.provider, src.url)])} of "
                f"{total_indexed} FAISS vector(s))"
                if retrieval_mode == "FAISS cosine"
                else f"RAG retrieval (score {src.score:.2f}, {len([c for c in top_chunks if (c.provider, c.url) == (src.provider, src.url)])} chunk(s) indexed)"
            ),
            "url": src.url,
            "retrieved_at": retrieved_at,
        }
        for src in ordered_sources
    ]

    return {"weather_info": cleaned_weather, "citations": citations}
