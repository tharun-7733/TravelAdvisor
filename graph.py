from typing import Annotated, Any, cast
from typing_extensions import NotRequired, TypedDict
from langgraph.graph import StateGraph, START, END

from agents.supervisor import compile_final_plan
from agents.destination_agent import run_destination_agent
from agents.itinerary_agent import run_itinerary_agent
from agents.budget_agent import run_budget_agent
from agents.hotel_agent import run_hotel_agent
from agents.weather_agent import run_weather_agent
from agents.tools import prefetch_trip_context


def _merge_completed(existing: list[str] | None, new_items: list[str] | None) -> list[str]:
    merged = list(existing or [])
    for item in new_items or []:
        if item not in merged:
            merged.append(item)
    return merged


def _merge_citations(existing: list[dict] | None, new_items: list[dict] | None) -> list[dict]:
    merged = list(existing or [])
    seen_exact = {(c.get("provider"), c.get("title"), c.get("url")) for c in merged}
    seen_section_url = {(c.get("section"), c.get("provider"), c.get("url")) for c in merged if c.get("url")}
    for item in new_items or []:
        key_exact = (item.get("provider"), item.get("title"), item.get("url"))
        key_sec_url = (item.get("section"), item.get("provider"), item.get("url"))
        if key_exact not in seen_exact and (not item.get("url") or key_sec_url not in seen_section_url):
            seen_exact.add(key_exact)
            if item.get("url"):
                seen_section_url.add(key_sec_url)
            merged.append(item)
    return merged


class TravelState(TypedDict):
    origin: NotRequired[str]
    destination: str
    travelers: int
    travel_dates: str
    budget: str
    trip_context: NotRequired[dict]
    destination_info: str
    itinerary: str
    budget_estimate: str
    hotel_recommendations: str
    weather_info: str
    final_plan: str
    next: str
    completed_agents: Annotated[list[str], _merge_completed]
    citations: Annotated[list[dict], _merge_citations]


def prefetch_node(state: TravelState) -> dict:
    ctx = prefetch_trip_context(state["destination"], state["travel_dates"], state.get("origin", ""))
    return {"trip_context": ctx, "citations": ctx.get("citations", [])}


def wrap_agent(agent_fn, agent_name: str):
    def node(state: TravelState) -> dict:
        result = agent_fn(state)
        return {**result, "completed_agents": [agent_name]}
    return node


def build_graph():
    graph = StateGraph(cast(Any, TravelState))

    graph.add_node("prefetch", prefetch_node)
    graph.add_node("destination_agent", wrap_agent(run_destination_agent, "destination_agent"))
    graph.add_node("weather_agent", wrap_agent(run_weather_agent, "weather_agent"))
    graph.add_node("itinerary_agent", wrap_agent(run_itinerary_agent, "itinerary_agent"))
    graph.add_node("hotel_agent", wrap_agent(run_hotel_agent, "hotel_agent"))
    graph.add_node("budget_agent", wrap_agent(run_budget_agent, "budget_agent"))
    graph.add_node("compile", compile_final_plan)

    # Stage 0: fast shared prefetch (dates + geocoding)
    graph.add_edge(START, "prefetch")

    # Stage 1 (parallel across primary + secondary OpenRouter keys)
    graph.add_edge("prefetch", "destination_agent")
    graph.add_edge("prefetch", "weather_agent")

    # Stage 2 (parallel once destination overview is ready)
    graph.add_edge("destination_agent", "itinerary_agent")
    graph.add_edge("destination_agent", "hotel_agent")

    # Stage 3 (budget uses itinerary)
    graph.add_edge("itinerary_agent", "budget_agent")

    # Stage 4: compile once weather, hotel, and budget have all completed
    graph.add_edge(["weather_agent", "hotel_agent", "budget_agent"], "compile")
    graph.add_edge("compile", END)

    return graph.compile()
