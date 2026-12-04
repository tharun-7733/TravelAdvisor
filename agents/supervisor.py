from agents.tools import parse_trip_dates


def run_supervisor(state: dict) -> dict:
    completed = state.get("completed_agents", [])
    sequence = ["destination_agent", "itinerary_agent", "budget_agent", "hotel_agent", "weather_agent", "compile"]
    for step in sequence:
        if step not in completed:
            return {"next": step}
    return {"next": "FINISH"}


def compile_final_plan(state: dict) -> dict:
    destination = state["destination"]
    origin = (state.get("origin") or "").strip()
    dates = state["travel_dates"]
    travelers = state["travelers"]
    budget = state["budget"]
    parsed = parse_trip_dates(dates)
    origin_line = f"  \n**Starting from:** {origin}" if origin else ""
    duration_line = (
        f"  \n**Duration:** {parsed['total_days']} day{'s' if parsed['total_days'] != 1 else ''}, "
        f"{parsed['total_nights']} night{'s' if parsed['total_nights'] != 1 else ''}"
        if parsed
        else ""
    )

    raw_citations = state.get("citations", [])
    numbered_citations = [
        {**item, "index": idx}
        for idx, item in enumerate(raw_citations, start=1)
    ]
    citation_lines = [
        f"[{c['index']}] **{c.get('provider', 'External API')}** — {c.get('title', 'Retrieved data')}"
        + (f" ({c['detail']})" if c.get("detail") else "")
        + (f" · [Source]({c['url']})" if c.get("url") else "")
        for c in numbered_citations
    ]

    sections = [
        f"# {destination} — Personalized Travel Guide\n\n**Dates:** {dates}{origin_line}{duration_line}  \n**Travelers:** {travelers}  \n**Travel style:** {budget}",
        "## Destination overview & practical details\n\n" + (state.get("destination_info", "").strip() or "Destination details were not available."),
        "## Day-by-day itinerary\n\n" + (state.get("itinerary", "").strip() or "An itinerary was not available."),
        "## Budget breakdown\n\n" + (state.get("budget_estimate", "").strip() or "A budget estimate was not available."),
        "## Where to stay\n\n" + (state.get("hotel_recommendations", "").strip() or "Accommodation recommendations were not available."),
        "## Weather & packing\n\n" + (state.get("weather_info", "").strip() or "Weather guidance was not available."),
    ]
    if citation_lines:
        sections.append("## Sources & citations\n\n" + "\n".join(f"- {line}" for line in citation_lines))
    guide = "\n\n".join(sections)
    return {"final_plan": guide, "completed_agents": ["compile"]}
