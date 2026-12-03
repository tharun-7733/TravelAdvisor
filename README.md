# Voyaura — Multi-Agent Travel Advisor

[![React](https://img.shields.io/badge/React-19-111827?style=flat-square&logo=react)](https://react.dev/)
[![Vite](https://img.shields.io/badge/Vite-8.3-111827?style=flat-square&logo=vite)](https://vitejs.dev/)
[![Tailwind CSS](https://img.shields.io/badge/TailwindCSS-v4-111827?style=flat-square&logo=tailwindcss)](https://tailwindcss.com/)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.110+-111827?style=flat-square&logo=fastapi)](https://fastapi.tiangolo.com/)
[![LangGraph](https://img.shields.io/badge/LangGraph-StateGraph-111827?style=flat-square&logo=langchain)](https://github.com/langchain-ai/langgraph)
[![Python](https://img.shields.io/badge/Python-3.10+-111827?style=flat-square&logo=python)](https://python.org/)

Voyaura coordinates a parallel team of tool-calling LangGraph agents to generate structured, day-accurate travel guides grounded in live weather, currency exchange rates, and geographic data, streamed over Server-Sent Events to a React interface.

---

## Architecture

Each trip runs through a staged, parallel LangGraph pipeline with shared context prefetching and a thread-safe 10-minute HTTP cache for external tool calls:

```mermaid
flowchart TD
    User([Trip Request]) --> Prefetch[Context Prefetch: Dates & Geocoding]
    Prefetch --> Dest[Destination Expert]
    Prefetch --> Weather[Open-Meteo Weather Retriever]
    Dest --> Itin[Itinerary Planner]
    Dest --> Hotel[Hotel Scout]
    Itin --> Budget[Budget Analyst]
    Weather --> Compile[Guide Compiler]
    Hotel --> Compile
    Budget --> Compile
    Compile --> Guide([Structured Travel Guide])
```

### Specialist Agents

| Agent | Key Slot (`max_tokens`) | Bound Tools / Pipeline | Scope |
| :--- | :--- | :--- | :--- |
| **Destination Expert** | `OPENROUTER_API_KEY` (`2000`) | `search_wikivoyage_guide`, `search_wikipedia_info`, `search_country_info`, `search_nearby_places`, `geocode_location` | Overview, transit, entry/visa checks, and local context. |
| **Weather Retriever** | — | Direct Open-Meteo forecast/archive retrieval (free, no API key required) | Cited day-by-day forecast or historical weather. |
| **Itinerary Planner** | `OPENROUTER_API_KEY_2` (`6000`) | `search_wikivoyage_guide`, `search_wikipedia_info`, `calculate_trip_days`, `get_daylight_hours`, `geocode_location` | Exact inclusive day-by-day schedule paced by daylight hours. |
| **Hotel Scout** | `OPENROUTER_API_KEY` (`1800`) | `search_wikivoyage_guide`, `search_hotels_in_area`, `get_local_currency`, `geocode_location` | Three area-grounded stays matched to budget tier and local currency. |
| **Budget Analyst** | `OPENROUTER_API_KEY` (`1800`) | Wikivoyage cost passages embedded and retrieved through persistent FAISS, plus currency and guide tools | Evidence-grounded, live FX-aware cost breakdown across trip categories and nights. |
| **Guide Compiler** | — | — | Assembles all specialist outputs and citations without an extra LLM call. |

---

## Key Capabilities

- **Parallel Graph & Tool Execution**: Independent agents execute concurrently across two OpenRouter keys; multi-tool turns run in parallel via `ThreadPoolExecutor` inside `run_tool_loop`.
- **Weather Retrieval**: Fetches daily Open-Meteo Forecast/Archive data directly. Open-Meteo is free and does not require an API key.
- **Budget RAG Pipeline**: Chunks Wikivoyage lodging, dining, attractions, and transport guidance, embeds and retrieves destination passages with FAISS, then grounds the budget agent's breakdown in those passages and live exchange rates. Vectors are persisted in `vector_store/budget_faiss/`.
- **Trusted Sources & Fallbacks**: Grounds recommendations in Wikivoyage, Wikipedia, OpenStreetMap Nominatim, Open-Meteo (with `wttr.in` fallback), ApiCountries (with CountriesNow fallback), and ExchangeRate-API (`open.er-api.com`), exposing clickable citations in the UI.
- **Deterministic Date Math**: Inclusive day and night counts are calculated in UTC across both backend (`parse_trip_dates`) and frontend (`guideParser.ts`) to prevent off-by-one discrepancies.
- **Structured Result Experience**: Interactive Day Explorer and Full Table itinerary views, category budget cards, accommodation cards, session packing checklist, source citations, Markdown export, and print/PDF support.
- **Split-Key Routing**: Enforces distinct `OPENROUTER_API_KEY` and `OPENROUTER_API_KEY_2` credentials with transient-error retry rather than fabricating missing provider output.

---

## Project Structure

```text
Travel_advisor/
├── agents/
│   ├── tools.py                  # @tool definitions, HTTP cache, prefetch, run_tool_loop
│   ├── supervisor.py             # Final Markdown guide compiler
│   ├── destination_agent.py
│   ├── itinerary_agent.py
│   ├── budget_agent.py
│   ├── hotel_agent.py
│   ├── budget_faiss_store.py     # Persistent FAISS IndexFlatIP for budget evidence
│   └── weather_agent.py          # Direct Open-Meteo weather retrieval
├── wanderful-ui/
│   ├── src/
│   │   ├── components/Header.tsx
│   │   ├── pages/                # HeroPage, PlanPage, ResultPage, AboutPage
│   │   ├── utils/guideParser.ts  # UTC date parsing & structured section parsers
│   │   └── App.tsx
│   ├── package.json
│   └── vite.config.ts
├── api.py                        # FastAPI SSE streaming backend
├── graph.py                      # Parallel LangGraph StateGraph definition
├── LLM.py                        # OpenRouter clients & tool-binding wrapper
├── main.py                       # Terminal CLI mode
└── requirements.txt
```

---

## Quick Start

### Backend

```bash
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
```

Configure `.env` in the project root:

```env
OPENROUTER_API_KEY="your-primary-openrouter-key"
OPENROUTER_API_KEY_2="your-secondary-openrouter-key"
OPENROUTER_MODEL="openai/gpt-oss-120b"
```

Run the API server (`http://localhost:8000`) or optional CLI:

```bash
uvicorn api:app --host 0.0.0.0 --port 8000 --reload
# or: python main.py
```

### Frontend

```bash
cd wanderful-ui
npm install
npm run dev
```

Open `http://localhost:5173`.

---

## API Endpoints

- **`POST /api/plan`**: Accepts `{ destination, travel_dates, travelers, budget }` and streams `start`, `agent_done`, `complete` (including `final_plan`, per-agent sections, `total_days`, and `total_nights`), and `error` SSE events.
- **`GET /`**, **`GET /health`**, **`GET /api/health`**: Returns `{"status": "ok", "service": "Voyaura Travel Advisor"}`.

---

## License

MIT License — see [LICENSE](LICENSE).
