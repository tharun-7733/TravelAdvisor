from langchain_core.messages import SystemMessage, HumanMessage
from LLM import llm_with_tools
from agents.tools import parse_trip_dates, run_tool_loop


def run_weather_agent(state: dict) -> dict:
    destination = state["destination"]
    travel_dates = state["travel_dates"]
    ctx = state.get("trip_context") or {}
    geo = ctx.get("geo")
    parsed = ctx.get("parsed_dates") or parse_trip_dates(travel_dates)

    coord_hint = ""
    if geo:
        coord_hint = (
            f"\nVerified coordinates: {geo.get('name')}, {geo.get('country')} "
            f"(latitude={geo.get('latitude')}, longitude={geo.get('longitude')}, timezone={geo.get('timezone')})."
        )
    date_hint = ""
    if parsed:
        date_hint = f"\nExact dates: start_date={parsed['start_date']}, end_date={parsed['end_date']}."

    llm, tools = llm_with_tools("weather_agent")

    system = SystemMessage(content="""You are a careful travel weather analyst with access to real weather tools.

WORKFLOW — be fast and accurate:
1. If latitude and longitude are already provided below, skip `geocode_location` and immediately call `get_weather_forecast` (for future or current trips — it automatically handles seasonal archive fallback beyond 16 days) or `get_historical_weather` (for past dates). Otherwise call `geocode_location` first.
2. Summarize the tool data in clear travel terms.

Use ONLY the data returned by your tools. Do not invent temperatures, rain, wind, or forecasts.
If the tool returns seasonal archive data, clearly state that it is a historical seasonal baseline, not a live forecast.
If a field is missing, say it was not available.
Use the headings `### Conditions` and `### Packing notes`, with concise bullets.""")

    human = HumanMessage(content=f"""Get weather information for {destination} during {travel_dates}.{coord_hint}{date_hint}
Fetch the weather data and summarize the conditions and practical packing advice.""")

    citations: list[dict] = []
    response = run_tool_loop(
        llm,
        tools,
        [system, human],
        agent_name="weather_agent",
        citations_out=citations,
    )
    return {"weather_info": response.content, "citations": citations}
