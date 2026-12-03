from langchain_core.messages import SystemMessage, HumanMessage
from LLM import llm_with_tools
from agents.tools import run_tool_loop


def run_destination_agent(state: dict) -> dict:
    destination = state["destination"]
    travelers = state["travelers"]
    travel_dates = state["travel_dates"]
    ctx = state.get("trip_context") or {}
    geo = ctx.get("geo")
    country_info = ctx.get("country_info")

    geo_hint = ""
    if geo:
        geo_hint = (
            f"\nVerified location context: {geo.get('name')}, {geo.get('country')} "
            f"(lat={geo.get('latitude')}, lon={geo.get('longitude')}, timezone={geo.get('timezone')})."
        )
    if country_info:
        currencies_str = ", ".join(f"{c.get('code')} ({c.get('name')})" for c in (country_info.get("currencies") or []))
        langs_str = ", ".join(country_info.get("languages") or [])
        geo_hint += (
            f"\nVerified country facts: capital={country_info.get('capital')}, "
            f"languages=[{langs_str}], currencies=[{currencies_str}], "
            f"timezones={country_info.get('timezones')}."
        )

    llm, tools = llm_with_tools("destination_agent")

    system = SystemMessage(content="""You are a careful, friendly travel researcher with access to real data tools.

WORKFLOW — be fast and thorough:
1. If location coordinates and country facts are already provided below, only call `search_nearby_places` if extra neighborhood detail helps (skip redundant `geocode_location` and `search_country_info`). Otherwise call the missing tools together in parallel.
2. Synthesize facts into a concise, practical travel brief.

Return Markdown under these exact headings:
- `### Quick-look overview` — key facts (currency, language, timezone, visa notes)
- `### Getting there & legal basics` — transport, entry requirements, insurance, connectivity, and safety

Use compact bullets or a small Markdown table where useful. Only state facts backed by tool results or verified context. Mark details that need official verification.""")

    human = HumanMessage(content=f"""Tell me everything I need to know about visiting {destination}.
We are {travelers} traveler(s) going for {travel_dates}.{geo_hint}
Write the structured brief concisely.""")

    citations: list[dict] = []
    response = run_tool_loop(
        llm,
        tools,
        [system, human],
        agent_name="destination_agent",
        citations_out=citations,
    )
    return {"destination_info": response.content, "citations": citations}
