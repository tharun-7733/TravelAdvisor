from langchain_core.messages import SystemMessage, HumanMessage
from LLM import llm_with_tools
from agents.tools import parse_trip_dates, run_tool_loop
from agents.budget_faiss_store import BudgetFAISSStore


def _cost_passages(guide: dict) -> list[dict[str, str]]:
    sections = guide.get("sections") or {}
    passages = []
    for topic in ("sleep", "eat", "see", "do", "get around", "buy"):
        text = (sections.get(topic) or "").strip()
        if not text:
            continue
        # Keep bounded passages while retaining enough context for semantic retrieval.
        for offset in range(0, len(text), 700):
            piece = text[offset:offset + 700].strip()
            if piece:
                url = (guide.get("section_urls") or {}).get(topic) or guide.get("url", "")
                passages.append({"topic": topic, "text": piece, "url": url})
    return passages


def run_budget_agent(state: dict) -> dict:
    destination = state["destination"]
    travelers = state["travelers"]
    travel_dates = state["travel_dates"]
    budget_range = state["budget"]
    itinerary = state.get("itinerary", "")[:600]
    ctx = state.get("trip_context") or {}
    geo = ctx.get("geo")
    country_info = ctx.get("country_info") or {}
    fx_usd = ctx.get("fx_usd")
    wv = ctx.get("wikivoyage") or {}
    parsed = ctx.get("parsed_dates") or parse_trip_dates(travel_dates)

    duration_note = (
        f" ({parsed['total_days']} days / {parsed['total_nights']} nights)"
        if parsed
        else ""
    )
    hints = []
    if geo and geo.get("country"):
        hints.append(f"Country: {geo.get('country')}")
    currencies = country_info.get("currencies") or []
    if currencies:
        c = currencies[0]
        hints.append(f"Local currency: {c.get('code')} ({c.get('name')}, {c.get('symbol')})")
    if fx_usd:
        hints.append(f"Live exchange rate: 1 USD = {fx_usd['rate']} {fx_usd['to']}")
    guide_costs = ""
    retrieval_error = None
    try:
        query = f"Typical {budget_range} travel prices for lodging, food, attractions and local transportation in {destination}."
        hits = BudgetFAISSStore().search(destination, _cost_passages(wv), query)
        if hits:
            guide_costs = "\nRetrieved destination cost evidence (Wikivoyage, FAISS semantic search):\n" + "\n".join(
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
- Include rows for: Flights, Lodging, Food & dining, Activities, Local transport, Miscellaneous, and **Estimated Total**.
- State the currency (USD and/or local) and whether amounts are per person or trip total.
- Mention the exchange rate in a short note below the table.""")

    human = HumanMessage(content=f"""Give a concise budget breakdown for {travelers} traveler(s) visiting {destination} for {travel_dates}{duration_note} with a {budget_range} budget.{verified_hint}
Itinerary snippet: {itinerary}
Base lodging on exact nights ({parsed['total_nights'] if parsed else 'N/A'}) and daily costs on exact trip days ({parsed['total_days'] if parsed else 'N/A'}).""")

    citations: list[dict] = []
    response = run_tool_loop(
        llm,
        tools,
        [system, human],
        agent_name="budget_agent",
        citations_out=citations,
    )
    if retrieval_error:
        # surfaced as a citation detail to keep operational failures visible without polluting the table
        citations.append({"section": "budget", "agent": "budget_agent", "provider": "Budget FAISS",
                          "title": "Destination cost retrieval unavailable", "detail": retrieval_error})
    else:
        for hit in locals().get("hits", []):
            if hit.get("url"):
                citations.append({"section": "budget", "agent": "budget_agent", "provider": "Wikivoyage",
                                  "title": f"Local {hit['topic']} cost context", "url": hit["url"]})
    return {"budget_estimate": response.content, "citations": citations}
