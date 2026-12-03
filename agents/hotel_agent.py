from langchain_core.messages import SystemMessage, HumanMessage
from LLM import llm_with_tools
from agents.tools import parse_trip_dates, run_tool_loop


def run_hotel_agent(state: dict) -> dict:
    destination = state["destination"]
    travelers = state["travelers"]
    travel_dates = state["travel_dates"]
    budget_range = state["budget"]
    destination_info = state.get("destination_info", "")[:600]
    ctx = state.get("trip_context") or {}
    geo = ctx.get("geo")
    country_info = ctx.get("country_info") or {}
    wv = ctx.get("wikivoyage") or {}
    parsed = ctx.get("parsed_dates") or parse_trip_dates(travel_dates)

    duration_note = (
        f" ({parsed['total_nights']} nights / {parsed['total_days']} days)"
        if parsed
        else ""
    )
    geo_hint = ""
    if geo:
        geo_hint = (
            f"\nVerified location: city={geo.get('name')}, country={geo.get('country')}, "
            f"lat={geo.get('latitude')}, lon={geo.get('longitude')}."
        )
    currencies = country_info.get("currencies") or []
    if currencies:
        geo_hint += f" Local currency: {currencies[0].get('code')} ({currencies[0].get('symbol')})."
    wv_sleep = (wv.get("sections") or {}).get("sleep", "")
    if wv_sleep:
        geo_hint += f"\nWikivoyage Sleep Guide ({(wv.get('section_urls') or {}).get('sleep') or wv.get('url')}):\n{wv_sleep[:1200]}"

    llm, tools = llm_with_tools("hotel_agent")

    system = SystemMessage(content="""You are a careful accommodation researcher grounded in Wikivoyage lodging guides and OpenStreetMap area context.

WORKFLOW — be fast and thorough:
1. Call `search_hotels_in_area` to confirm district/area context (and use the Wikivoyage Sleep guide provided below, or call `search_wikivoyage_guide` if missing).
2. Recommend 3 well-matched accommodation options (prefer real properties or established neighborhoods and price ranges cited in Wikivoyage).

Return a concise Markdown table with columns: `| Property | Area | Style | Approx. nightly rate | Why it fits |`
Clearly label typical/guide ranges and do not claim live booking availability.""")

    human = HumanMessage(content=f"""Recommend 3 places to stay in {destination} for {travelers} traveler(s) for {travel_dates}{duration_note} with a {budget_range} budget.{geo_hint}
Context: {destination_info}
Recommend 3 options suited to the budget, mixing value and one distinctive stay when appropriate. Keep each row concise.""")

    citations: list[dict] = []
    response = run_tool_loop(
        llm,
        tools,
        [system, human],
        agent_name="hotel_agent",
        citations_out=citations,
    )
    return {"hotel_recommendations": response.content, "citations": citations}
