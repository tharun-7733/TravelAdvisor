from langchain_core.messages import SystemMessage, HumanMessage
from LLM import llm_with_tools
from agents.tools import parse_trip_dates, run_tool_loop


def run_budget_agent(state: dict) -> dict:
    destination = state["destination"]
    travelers = state["travelers"]
    travel_dates = state["travel_dates"]
    budget_range = state["budget"]
    itinerary = state.get("itinerary", "")[:600]
    ctx = state.get("trip_context") or {}
    geo = ctx.get("geo")
    parsed = ctx.get("parsed_dates") or parse_trip_dates(travel_dates)

    duration_note = (
        f" ({parsed['total_days']} days / {parsed['total_nights']} nights)"
        if parsed
        else ""
    )
    country_hint = f"\nVerified country: {geo.get('country')}." if geo and geo.get("country") else ""

    llm, tools = llm_with_tools("budget_agent")

    system = SystemMessage(content="""You are a practical travel budget analyst with access to real currency tools.

WORKFLOW — be fast and accurate:
1. Call `get_local_currency` for the destination country (and if you already know the currency code, call `convert_currency` from USD in the same parallel turn; otherwise call `convert_currency` right after).
2. Using real exchange rate data, build a budget breakdown.

Return a concise Markdown table with columns: Category | Estimated cost | Notes.
State the currency and whether amounts are per person, per day, or trip total.
Use ranges and label uncertain estimates; never imply live prices.
Show the exchange rate you retrieved from the tool.""")

    human = HumanMessage(content=f"""Give a concise budget breakdown for {travelers} traveler(s) visiting {destination} for {travel_dates}{duration_note} with a {budget_range} budget.{country_hint}
Itinerary snippet: {itinerary}
Look up the local currency and exchange rate, then cover: Flights, Lodging, Food & dining, Activities, Local transport, Miscellaneous, and Estimated Total. Base lodging on exact nights and daily costs on exact trip days.""")

    response = run_tool_loop(llm, tools, [system, human])
    return {"budget_estimate": response.content}
