from langchain_core.messages import SystemMessage, HumanMessage
from LLM import llm_with_tools
from agents.tools import run_tool_loop


def run_destination_agent(state: dict) -> dict:
    destination = state["destination"]
    travelers = state["travelers"]
    travel_dates = state["travel_dates"]
    geo = (state.get("trip_context") or {}).get("geo")

    geo_hint = ""
    if geo:
        geo_hint = (
            f"\nVerified location context: {geo.get('name')}, {geo.get('country')} "
            f"(lat={geo.get('latitude')}, lon={geo.get('longitude')}, timezone={geo.get('timezone')})."
        )

    llm, tools = llm_with_tools("destination_agent")

    system = SystemMessage(content="""You are a careful, friendly travel researcher with access to real data tools.

WORKFLOW — be fast and thorough:
1. If location coordinates/country are not already provided, include `geocode_location`. In your first tool-calling turn, call `search_country_info` (and `search_nearby_places` if coordinates are known) together in parallel.
2. Synthesize tool results into a concise, practical travel brief.

Return Markdown under these exact headings:
- `### Quick-look overview` — key facts (currency, language, timezone, visa notes)
- `### Getting there & legal basics` — transport, entry requirements, insurance
- `### Highlights & local tips` — top things to do, neighborhoods, culture, safety

Use compact bullets or a small Markdown table where useful. Only state facts backed by tool results. Mark details that need official verification.""")

    human = HumanMessage(content=f"""Tell me everything I need to know about visiting {destination}.
We are {travelers} traveler(s) going for {travel_dates}.{geo_hint}
Call your relevant tools together in one parallel batch first, then write the brief.""")

    response = run_tool_loop(llm, tools, [system, human])
    return {"destination_info": response.content}
