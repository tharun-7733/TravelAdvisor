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

    llm, tools = llm_with_tools("hotel_agent")

    system = SystemMessage(content="""You are a careful accommodation researcher with access to real data tools.

WORKFLOW — be fast and thorough:
1. Call `search_hotels_in_area` to confirm neighborhood context (skip `geocode_location` and `get_local_currency` if city, country, and currency are already verified below).
2. Using the location data, recommend 3 accommodation options.

Return a concise Markdown table with columns: `| Property | Area | Style | Approx. nightly rate | Why it fits |`
Clearly label estimates and do not claim availability or live prices.""")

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
