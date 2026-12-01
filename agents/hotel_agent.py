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

    llm, tools = llm_with_tools("hotel_agent")

    system = SystemMessage(content="""You are a careful accommodation researcher with access to real data tools.

WORKFLOW — be fast and thorough:
1. Call `search_hotels_in_area` and `get_local_currency` together in a single parallel tool turn (skip `geocode_location` if city and country are already verified below).
2. Using the tool results, recommend 3 accommodation options.

Return a concise Markdown table with columns: Property | Area | Style | Approx. nightly rate | Why it fits.
Clearly label estimates and do not claim availability or live prices.
Base your area and neighborhood recommendations on the real location data from your tools.""")

    human = HumanMessage(content=f"""Recommend 3 places to stay in {destination} for {travelers} traveler(s) for {travel_dates}{duration_note} with a {budget_range} budget.{geo_hint}
Context: {destination_info}
Call your tools in parallel first, then recommend 3 options suited to the budget, mixing value and one distinctive stay when appropriate. Keep each row concise.""")

    response = run_tool_loop(llm, tools, [system, human])
    return {"hotel_recommendations": response.content}
