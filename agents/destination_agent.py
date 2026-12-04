from langchain_core.messages import SystemMessage, HumanMessage
from LLM import llm_with_tools
from agents.tools import build_transport_booking_sources, run_tool_loop


def run_destination_agent(state: dict) -> dict:
    destination = state["destination"]
    origin = (state.get("origin") or "").strip()
    travelers = state["travelers"]
    travel_dates = state["travel_dates"]
    ctx = state.get("trip_context") or {}
    geo = ctx.get("geo")
    origin_geo = ctx.get("origin_geo")
    country_info = ctx.get("country_info")
    wv = ctx.get("wikivoyage") or {}
    wp = ctx.get("wikipedia") or {}

    geo_hint = ""
    if origin:
        origin_desc = (
            f"{origin_geo.get('name')}, {origin_geo.get('country')}"
            if origin_geo and origin_geo.get("country")
            else origin
        )
        geo_hint += f"\nDeparting from (origin): {origin_desc}."
    if geo:
        geo_hint += (
            f"\nVerified destination context: {geo.get('name')}, {geo.get('country')} "
            f"(lat={geo.get('latitude')}, lon={geo.get('longitude')}, timezone={geo.get('timezone')})."
        )
    if country_info:
        currencies_str = ", ".join(f"{c.get('code')} ({c.get('name')})" for c in (country_info.get("currencies") or []))
        langs_str = ", ".join(country_info.get("languages") or [])
        geo_hint += (
            f"\nVerified country facts (ApiCountries): capital={country_info.get('capital')}, "
            f"languages=[{langs_str}], currencies=[{currencies_str}], "
            f"timezones={country_info.get('timezones')}."
        )
    if wp.get("extract"):
        geo_hint += f"\nWikipedia ({wp.get('url')}): {wp['extract'][:700]}"
    if wv.get("summary") or wv.get("sections", {}).get("get_in"):
        wv_get_in = (wv.get("sections") or {}).get("get_in", "")[:800]
        wv_around = (wv.get("sections") or {}).get("get_around", "")[:500]
        geo_hint += (
            f"\nWikivoyage Travel Guide ({wv.get('url')}): {wv.get('summary', '')[:500]}"
            + (f"\nGet in: {wv_get_in}" if wv_get_in else "")
            + (f"\nGet around: {wv_around}" if wv_around else "")
        )
    booking_sources = ctx.get("booking_sources") or build_transport_booking_sources(
        destination,
        geo=geo,
        parsed_dates=ctx.get("parsed_dates"),
        country_info=country_info,
        origin=origin,
        origin_geo=origin_geo,
    )
    if booking_sources:
        links_hint = " | ".join(f"{s['mode']}: {s['provider']} ({s['url']})" for s in booking_sources)
        geo_hint += f"\nAvailable flight/train/transit booking portals: {links_hint}"

    llm, tools = llm_with_tools("destination_agent")

    system = SystemMessage(content="""You are a careful, friendly travel researcher backed by trusted travel guides and encyclopedias (Wikivoyage, Wikipedia, OpenStreetMap, ApiCountries).

WORKFLOW — be fast and thorough:
1. Ground your overview and transit logistics in the Wikivoyage and Wikipedia excerpts provided below (you may also call `search_wikivoyage_guide`, `search_wikipedia_info`, or `search_nearby_places` if you need extra detail).
2. Synthesize facts into a concise, practical travel brief.

Return Markdown under these exact headings:
- `### Quick-look overview` — key facts (currency, language, timezone, visa notes, cultural context)
- `### Getting there & legal basics` — airports/flights, train stations/railways, intercity buses, clickable Markdown links to the booking portals below, entry requirements, insurance, connectivity, and safety

Use compact bullets or a small Markdown table where useful. Ground facts in the provided Wikivoyage/Wikipedia/ApiCountries sources and note details that need official airline/rail verification.""")

    route_line = f"traveling from {origin} to {destination}" if origin else f"visiting {destination}"
    human = HumanMessage(content=f"""Tell me everything I need to know about {route_line}.
We are {travelers} traveler(s) going for {travel_dates}.{geo_hint}
Write the structured brief concisely, tailoring arrival flights, trains, and overland routes to the departure origin when provided.""")

    citations: list[dict] = []
    response = run_tool_loop(
        llm,
        tools,
        [system, human],
        agent_name="destination_agent",
        citations_out=citations,
    )
    dest_text = (getattr(response, "content", "") or "").strip()
    if booking_sources and dest_text and not any(s["url"] in dest_text for s in booking_sources):
        booking_md = " · ".join(f"[{s['provider']} ({s['mode']})]({s['url']})" for s in booking_sources)
        dest_text += f"\n\n**Booking & route portals to reach {destination}:** {booking_md}"
    return {"destination_info": dest_text, "citations": citations}
