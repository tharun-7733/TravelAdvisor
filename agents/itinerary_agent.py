from langchain_core.messages import SystemMessage, HumanMessage
from LLM import llm_with_tools
from agents.tools import parse_trip_dates, run_tool_loop


def run_itinerary_agent(state: dict) -> dict:
    destination = state["destination"]
    origin = (state.get("origin") or "").strip()
    travelers = state["travelers"]
    travel_dates = state["travel_dates"]
    destination_info = state.get("destination_info", "")[:800]
    ctx = state.get("trip_context") or {}
    geo = ctx.get("geo")
    wv = ctx.get("wikivoyage") or {}
    parsed = ctx.get("parsed_dates") or parse_trip_dates(travel_dates)

    duration_instruction = ""
    if parsed:
        day_labels = ", ".join(f"Day {d['day']} ({d['date']})" for d in parsed["day_schedule"])
        duration_instruction = (
            f"\nEXACT TRIP DURATION (verified):\n"
            f"- Total days (inclusive): {parsed['total_days']} days ({parsed['total_nights']} nights)\n"
            f"- Required rows: EXACTLY {parsed['total_days']} table rows — one for each date: {day_labels}\n"
            f"- Label the Day column as 'Day 1 (YYYY-MM-DD)' through 'Day {parsed['total_days']} (YYYY-MM-DD)'."
        )

    coord_hint = ""
    if geo:
        coord_hint = (
            f"\nVerified coordinates: latitude={geo.get('latitude')}, longitude={geo.get('longitude')} "
            f"({geo.get('name')}, {geo.get('country')})."
        )
    wv_sections = wv.get("sections") or {}
    guide_hint = ""
    if wv_sections.get("see") or wv_sections.get("eat"):
        guide_hint = (
            f"\nWikivoyage Sights & Dining ({wv.get('url')}):\n"
            + (f"See/Do: {wv_sections['see'][:1000]}\n" if wv_sections.get("see") else "")
            + (f"Eat: {wv_sections['eat'][:700]}" if wv_sections.get("eat") else "")
        )

    llm, tools = llm_with_tools("itinerary_agent")

    system = SystemMessage(content=f"""You are a meticulous, practical trip planner grounded in trusted travel guides (Wikivoyage, Wikipedia) and Open-Meteo daylight data.

WORKFLOW — be fast and accurate:
1. If exact duration and coordinates are already provided below, call `get_daylight_hours` for the first day (and `search_wikipedia_info` / `search_wikivoyage_guide` only if extra sight details are needed).
2. Prioritize real landmarks, districts, and food areas from the Wikivoyage guide provided below.

CRITICAL RULES:
- Return ONLY a Markdown table with ONE row for EVERY SINGLE trip day (inclusive of both start and end dates).
- Never output fewer or more rows than the total number of trip days.
- Use columns: Day | Base city | Morning | Afternoon | Evening.
- Keep each cell compact, account for travel time and daylight where relevant, and do not omit dates or invent bookings.
- For trips over 14 days, keep each cell ultra-compact (max 8–12 words per cell) so ALL {parsed['total_days'] if parsed else 'requested'} rows fit completely without truncation.{duration_instruction}""")

    origin_note = f" arriving from {origin}" if origin else ""
    human = HumanMessage(content=f"""Build a concise day-by-day itinerary for {travelers} traveler(s){origin_note} visiting {destination} for {travel_dates}.{coord_hint}{guide_hint}
Context: {destination_info}
Check daylight hours with your tool, then output a single Markdown table with one row per day grounded in real sights and local dining.""")

    citations: list[dict] = []
    response = run_tool_loop(
        llm,
        tools,
        [system, human],
        agent_name="itinerary_agent",
        citations_out=citations,
    )
    return {"itinerary": response.content, "citations": citations}
