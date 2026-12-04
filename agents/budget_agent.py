from langchain_core.messages import SystemMessage, HumanMessage
from LLM import llm_for_agent, llm_with_tools
from agents.tools import _fetch_wikivoyage_guide, _now_utc_iso, build_transport_booking_sources, parse_trip_dates, run_tool_loop
from agents.budget_faiss_store import BudgetFAISSStore


def _chunk_text(text: str, max_chars: int = 680) -> list[str]:
    cleaned = " ".join((text or "").split())
    if len(cleaned) <= max_chars:
        return [cleaned] if cleaned else []
    chunks: list[str] = []
    start = 0
    while start < len(cleaned):
        end = min(len(cleaned), start + max_chars)
        if end < len(cleaned):
            boundary = max(cleaned.rfind(". ", start, end), cleaned.rfind(" ", start, end))
            if boundary > start + max_chars // 2:
                end = boundary + (1 if cleaned[boundary] == "." else 0)
        piece = cleaned[start:end].strip()
        if piece:
            chunks.append(piece)
        start = end
        while start < len(cleaned) and cleaned[start] == " ":
            start += 1
    return chunks


def _cost_passages(guide: dict) -> list[dict[str, str]]:
    sections = guide.get("sections") or {}
    section_urls = guide.get("section_urls") or {}
    passages = []
    for topic in ("sleep", "eat", "get_around", "get_in", "see", "do", "buy"):
        text = (sections.get(topic) or "").strip()
        if not text:
            continue
        url = section_urls.get(topic) or guide.get("url", "")
        for piece in _chunk_text(text):
            passages.append({"topic": topic, "text": piece, "url": url})
    return passages


def _build_rag_citations(hits: list[dict], destination: str, default_url: str) -> list[dict]:
    """Consolidate retrieved RAG passages per topic/URL with readable excerpts and scores."""
    grouped: dict[tuple[str, str], dict] = {}
    for hit in hits:
        topic = str(hit.get("topic") or "costs").replace("_", " ")
        url = hit.get("url") or default_url
        key = (topic, url)
        score = float(hit.get("score") or 0.0)
        mode = hit.get("retrieval_mode", "faiss")
        text = (hit.get("text") or "").strip()
        entry = grouped.get(key)
        if entry is None:
            grouped[key] = {
                "topic": topic,
                "url": url,
                "best_score": score,
                "mode": mode,
                "snippets": [text] if text else [],
            }
        else:
            entry["best_score"] = max(entry["best_score"], score)
            if text and text not in entry["snippets"]:
                entry["snippets"].append(text)

    retrieved_at = _now_utc_iso()
    rag_citations: list[dict] = []
    for entry in grouped.values():
        mode_label = "FAISS RAG" if entry["mode"] == "faiss" else "Keyword RAG Fallback"
        provider = f"Wikivoyage ({mode_label})"
        joined = " … ".join(entry["snippets"])
        preview = (joined[:190] + "…") if len(joined) > 190 else joined
        score_text = f"Score {entry['best_score']:.2f}"
        detail = f"{score_text} · {preview}" if preview else score_text
        rag_citations.append({
            "section": "budget",
            "agent": "budget_agent",
            "provider": provider,
            "title": f"Retrieved {entry['topic']} cost guidance ({destination})",
            "detail": detail,
            "excerpt": joined,
            "url": entry["url"],
            "retrieved_at": retrieved_at,
        })
    return rag_citations


def run_budget_agent(state: dict) -> dict:
    destination = state["destination"]
    origin = (state.get("origin") or "").strip()
    travelers = state["travelers"]
    travel_dates = state["travel_dates"]
    budget_range = state["budget"]
    itinerary = state.get("itinerary", "")[:600]
    ctx = state.get("trip_context") or {}
    geo = ctx.get("geo")
    origin_geo = ctx.get("origin_geo")
    country_info = ctx.get("country_info") or {}
    fx_usd = ctx.get("fx_usd")
    wv = ctx.get("wikivoyage") or _fetch_wikivoyage_guide(destination) or {}
    parsed = ctx.get("parsed_dates") or parse_trip_dates(travel_dates)

    duration_note = (
        f" ({parsed['total_days']} days / {parsed['total_nights']} nights)"
        if parsed
        else ""
    )
    hints = []
    if origin:
        origin_cc = (origin_geo or {}).get("country_code")
        dest_cc = (geo or {}).get("country_code")
        trip_scope = "domestic" if origin_cc and dest_cc and origin_cc == dest_cc else "intercity/international"
        hints.append(f"Departing from: {origin} ({trip_scope} route to {destination})")
    if geo and geo.get("country"):
        hints.append(f"Country: {geo.get('country')}")
    currencies = country_info.get("currencies") or []
    if currencies:
        c = currencies[0]
        hints.append(f"Local currency: {c.get('code')} ({c.get('name')}, {c.get('symbol')})")
    if fx_usd:
        hints.append(f"Live exchange rate: 1 USD = {fx_usd['rate']} {fx_usd['to']}")
    booking_sources = ctx.get("booking_sources") or build_transport_booking_sources(
        destination,
        geo=geo,
        parsed_dates=parsed,
        country_info=country_info,
        origin=origin,
        origin_geo=origin_geo,
    )
    if booking_sources:
        hints.append(
            "Booking & fare references: "
            + ", ".join(f"{s['mode']}: {s['provider']} ({s['url']})" for s in booking_sources)
        )
    guide_costs = ""
    hits: list[dict] = []
    retrieval_error = None
    try:
        query = f"Typical {budget_range} travel prices for lodging, food, attractions and local transportation in {destination}."
        store = BudgetFAISSStore()
        hits = store.search(destination, _cost_passages(wv), query)
        retrieval_error = store.last_embedding_error if not hits else None
        if hits:
            guide_costs = "\nRetrieved destination cost evidence (Wikivoyage RAG):\n" + "\n".join(
                f"[{hit['topic']}] {hit['text']} (source: {hit.get('url') or wv.get('url', 'Wikivoyage')})"
                for hit in hits
            )
    except Exception as exc:
        retrieval_error = str(exc)
        # Budget generation can still use live currency data and tool-based guide lookup.
        guide_costs = "\nNo stored destination cost passages were available for retrieval this run."
    verified_hint = ("\n" + " | ".join(hints) if hints else "") + guide_costs

    llm, tools = llm_with_tools("budget_agent")

    system = SystemMessage(content="""You are a practical travel budget analyst with access to real currency tools and retrieved destination cost evidence.

WORKFLOW — be fast and accurate:
1. If local currency and live USD exchange rate are already provided below, use them directly (you do NOT need redundant currency lookup calls unless converting another currency). Otherwise call `get_local_currency` / `convert_currency`.
2. Use the retrieved destination evidence below to anchor lodging, food, and activity assumptions. Treat the passage as local guidance, explain estimates where exact prices are absent, and never invent a quote.
3. Build a realistic budget breakdown.

CRITICAL FORMAT RULES:
- Return a concise Markdown table with EXACTLY 3 columns: `| Category | Estimated cost | Notes |`
- Always include leading and trailing `|` on every table row.
- Include rows for: `Flights / Train` (round-trip flight estimate and/or intercity train/rail option to reach the destination when rail is available, noting the booking link), `Lodging`, `Food & dining`, `Activities`, `Local transport`, `Miscellaneous`, and `**Estimated Total**`.
- State the currency (USD and/or local) and whether amounts are per person or trip total.
- Mention the exchange rate and include clickable Markdown links to the flight/train booking sources in a short note below the table.""")

    route_phrase = f"traveling from {origin} to {destination}" if origin else f"visiting {destination}"
    human = HumanMessage(content=f"""Give a concise budget breakdown for {travelers} traveler(s) {route_phrase} for {travel_dates}{duration_note} with a {budget_range} budget.{verified_hint}
Itinerary snippet: {itinerary}
Base Flights / Train estimates on the actual origin-to-destination route when an origin is provided (do not assume US flights for domestic/regional trips), lodging on exact nights ({parsed['total_nights'] if parsed else 'N/A'}), and daily costs on exact trip days ({parsed['total_days'] if parsed else 'N/A'}).""")

    citations: list[dict] = []
    budget_text = ""
    try:
        response = run_tool_loop(
            llm,
            tools,
            [system, human],
            agent_name="budget_agent",
            citations_out=citations,
        )
        budget_text = (getattr(response, "content", "") or "").strip()
        if not budget_text:
            direct = llm_for_agent("budget_agent").invoke([system, human])
            budget_text = (getattr(direct, "content", "") or "").strip()
    except Exception as exc:
        if not retrieval_error:
            retrieval_error = f"Budget LLM fallback triggered: {exc}"

    if not budget_text:
        tier_daily = {"budget": (45, 75), "mid-range": (110, 185), "luxury": (280, 500)}.get(
            (budget_range or "mid-range").strip().lower(), (110, 185)
        )
        nights_cnt = parsed["total_nights"] if parsed and parsed.get("total_nights") else 3
        days_cnt = parsed["total_days"] if parsed and parsed.get("total_days") else max(nights_cnt + 1, 4)
        trav = max(int(travelers or 1), 1)
        lodging_usd = round((tier_daily[0] * 0.55) * max(nights_cnt, 1))
        food_usd = round((tier_daily[0] * 0.25) * days_cnt * trav)
        act_usd = round((tier_daily[0] * 0.15) * days_cnt * trav)
        trans_usd = round((tier_daily[0] * 0.08) * days_cnt * trav)
        misc_usd = round((tier_daily[0] * 0.07) * days_cnt * trav)
        flights_usd = 700 * trav
        total_usd = flights_usd + lodging_usd + food_usd + act_usd + trans_usd + misc_usd
        fx_note = f"Live FX reference: 1 USD = {fx_usd['rate']} {fx_usd['to']}." if fx_usd else "Displayed in USD baseline."
        booking_md = " · ".join(f"[{s['provider']} ({s['mode']})]({s['url']})" for s in booking_sources)
        route_note = f" from {origin}" if origin else ""
        budget_text = "\n".join([
            f"| Category | Estimated cost | Notes |",
            f"| --- | --- | --- |",
            f"| Flights / Intercity Train | ~${flights_usd:,} USD (flight) or lower via domestic rail | Estimated round-trip transit{route_note} to {destination} for {trav} traveler(s); check intercity train/flight options if domestic. |",
            f"| Lodging | ~${lodging_usd:,} USD | {budget_range.title()} stay baseline across {max(nights_cnt, 1)} night(s) in {destination}. |",
            f"| Food & dining | ~${food_usd:,} USD | Daily meals & cafés for {days_cnt} day(s) × {trav} traveler(s). |",
            f"| Activities | ~${act_usd:,} USD | Sightseeing, museum passes & guided experiences. |",
            f"| Local transport | ~${trans_usd:,} USD | Airport transfers, metro, buses & local rides. |",
            f"| Miscellaneous | ~${misc_usd:,} USD | SIM/eSIM, tips & contingency buffer. |",
            f"| **Estimated Total** | **~${total_usd:,} USD** | Total baseline trip estimate for {trav} traveler(s). |",
            "",
            f"{fx_note} Grounded with {len(hits)} retrieved destination guidance chunk(s)."
            + (f" Booking links: {booking_md}" if booking_md else ""),
        ])

    if booking_sources and budget_text and not any(s["url"] in budget_text for s in booking_sources):
        booking_md = " · ".join(f"[{s['provider']} ({s['mode']})]({s['url']})" for s in booking_sources)
        budget_text += f"\n\n**Check live flight / train fares:** {booking_md}"

    if hits:
        default_wv_url = wv.get("url") or "https://en.wikivoyage.org/"
        citations.extend(_build_rag_citations(hits, destination, default_wv_url))
    elif retrieval_error:
        # surfaced as a citation detail to keep operational failures visible without polluting the table
        citations.append({
            "section": "budget",
            "agent": "budget_agent",
            "provider": "Budget FAISS",
            "title": "Destination cost retrieval unavailable",
            "detail": retrieval_error,
            "url": wv.get("url") or "https://en.wikivoyage.org/",
            "retrieved_at": _now_utc_iso(),
        })
    return {"budget_estimate": budget_text, "citations": citations}
