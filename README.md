# ✈️ Voyaura — Multi-Agent AI Travel Advisor

[![React](https://img.shields.io/badge/React-19-blue?logo=react)](https://react.dev/)
[![Vite](https://img.shields.io/badge/Vite-8.3-646CFF?logo=vite)](https://vitejs.dev/)
[![Tailwind CSS](https://img.shields.io/badge/TailwindCSS-v4-38B2AC?logo=tailwindcss)](https://tailwindcss.com/)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.110+-009688?logo=fastapi)](https://fastapi.tiangolo.com/)
[![LangGraph](https://img.shields.io/badge/LangGraph-StateGraph-orange?logo=langchain)](https://github.com/langchain-ai/langgraph)
[![Python](https://img.shields.io/badge/Python-3.10+-3776AB?logo=python)](https://python.org/)

> **Voyaura** is an intelligent, multi-agent travel companion that coordinates a team of specialized, tool-calling AI agents to craft personalized, day-by-day travel guides grounded in live weather, currency, and geographic data—with real-time progress streaming, budget estimates, curated accommodations, and local insights.

---

## 🌟 Features

- 🤖 **Multi-Agent Orchestration**: Built with **LangGraph**, where a supervisor agent coordinates specialized agents for destination research, itinerary pacing, budget analysis, hotel scouting, and weather forecasting.
- 🔧 **Per-Agent Tool Calling**: Each specialist agent uses `llm_with_tools(agent_name)` with dedicated LangChain `@tool` bindings and an iterative tool-execution loop (`_run_tool_loop`) to fetch real data instead of guessing:
  - **Open-Meteo** (geocoding, 16-day forecast, historical archive, daylight duration)
  - **REST Countries** (country facts, languages, timezones, local currencies)
  - **ExchangeRate API** (live currency conversion rates)
  - **OpenStreetMap Nominatim** (reverse geocoding & neighborhood context)
- ⚡ **Real-Time Streaming**: Live Server-Sent Events (SSE) update the frontend as each individual specialist agent finishes its research.
- 🎨 **Modern Minimalist UI**: Sleek dark aesthetic built with React 19, Tailwind CSS v4, Lucide icons, and responsive layouts.
- 💻 **Dual Mode Support**:
  - **Web Application**: Interactive web interface running on Vite (`http://localhost:5173`).
  - **CLI Tool**: Interactive terminal application (`python main.py`) that exports `.txt` travel guides.
- 🛡️ **Split-Key Routing & Error Handling**: Powered by **OpenRouter** (`RateLimitedLLM` and `_ToolBoundLLM`), routing specialist agents across two distinct API keys with rate limiting, one retry for transient errors, and explicit configuration/provider error reporting instead of fabricated travel results.
- 📤 **Shareable Itineraries**: Native web share integration and formatted Markdown rendering with section navigation for easy reading and export.

---

## 🏗️ Multi-Agent Architecture

Voyaura models travel planning as a collaborative graph workflow where each specialist executes its own tool-calling loop before returning results to the supervisor:

```mermaid
flowchart TD
    User([User Request]) --> Supervisor[🧭 Supervisor Agent]

    subgraph Specialist Agents ["Specialist Agents (with Tool Calling)"]
        Supervisor --> Dest[🗺️ Destination Expert]
        Dest --> Supervisor

        Supervisor --> Itin[📅 Itinerary Planner]
        Itin --> Supervisor

        Supervisor --> Budg[💰 Budget Analyst]
        Budg --> Supervisor

        Supervisor --> Hotel[🏨 Hotel Scout]
        Hotel --> Supervisor

        Supervisor --> Weather[🌤️ Weather Advisor]
        Weather --> Supervisor
    end

    Supervisor --> Compile[✍️ Master Guide Compiler]
    Compile --> Result([Final Comprehensive Guide])
```

### The Specialist Team & Bound Tools

All tool bindings are registered in `AGENT_TOOLS` inside [`agents/tools.py`](agents/tools.py) and attached per agent via `llm_with_tools()` in [`LLM.py`](LLM.py).

| Agent | Key Slot (`max_tokens`) | Bound Tools | Responsibility |
| :--- | :--- | :--- | :--- |
| **🧭 Supervisor** | — | — | Determines execution order, passes state context, and tracks completed agent milestones. |
| **🗺️ Destination Expert** | `OPENROUTER_API_KEY` (`500`) | `search_country_info`, `geocode_location`, `search_nearby_places` | Looks up country/location facts and summarizes overview, entry/visa checks, highlights, and local tips. |
| **📅 Itinerary Planner** | `OPENROUTER_API_KEY_2` (`1800`) | `calculate_trip_days`, `get_daylight_hours`, `geocode_location` | Calculates exact trip length and daylight hours to build realistic day-by-day schedules. |
| **💰 Budget Analyst** | `OPENROUTER_API_KEY` (`400`) | `convert_currency`, `get_local_currency`, `geocode_location` | Retrieves local currency and live exchange rates, then estimates costs across trip categories. |
| **🏨 Hotel Scout** | `OPENROUTER_API_KEY` (`450`) | `search_hotels_in_area`, `geocode_location`, `get_local_currency` | Resolves city/area context and local currency to recommend 3 stays matched to the budget tier. |
| **🌤️ Weather Advisor** | `OPENROUTER_API_KEY_2` (`350`) | `geocode_location`, `get_weather_forecast`, `get_historical_weather` | Geocodes the destination and fetches either live 16-day forecast or historical archive weather and packing notes. |
| **✍️ Guide Compiler** | — | — | Synthesizes all specialist reports into a structured Markdown travel guide without an extra LLM call. |

---

## 📁 Repository Structure

```
Travel_advisor/
├── agents/                       # Specialized LangGraph agents & tool registry
│   ├── __init__.py
│   ├── tools.py                  # LangChain @tool definitions & AGENT_TOOLS registry
│   ├── supervisor.py             # Supervisor router & master guide compiler
│   ├── destination_agent.py      # Destination overview & cultural highlights
│   ├── itinerary_agent.py        # Day-by-day itinerary builder
│   ├── budget_agent.py           # Currency-aware financial breakdowns
│   ├── hotel_agent.py            # Area-grounded accommodation recommendations
│   ├── weather_agent.py          # Tool-calling weather forecast/archive & packing notes
│   └── weather_provider.py       # Standalone Open-Meteo helper module
├── wanderful-ui/                 # Frontend React + Vite application
│   ├── src/
│   │   ├── components/
│   │   │   └── Header.tsx        # Shared navigation header
│   │   ├── pages/
│   │   │   ├── HeroPage.tsx      # Landing page with video background
│   │   │   ├── PlanPage.tsx      # Travel input form with live SSE progress
│   │   │   ├── ResultPage.tsx    # Formatted Markdown guide with section navigation
│   │   │   └── AboutPage.tsx     # Project and architecture overview
│   │   ├── App.tsx               # Client-side routing
│   │   ├── main.tsx              # React entry point
│   │   └── index.css             # Tailwind v4 theme and font definitions
│   ├── package.json              # Frontend scripts & dependencies
│   ├── vercel.json               # Vercel deployment configuration
│   └── vite.config.ts            # Vite configuration (port 5173)
├── api.py                        # FastAPI backend serving SSE stream endpoint
├── graph.py                      # LangGraph StateGraph definition & edge wiring
├── LLM.py                        # OpenRouter clients (llm_for_agent & llm_with_tools)
├── main.py                       # Interactive Terminal CLI interface
├── requirements.txt              # Python backend dependencies
└── .env                          # API keys and environment variables
```

---

## 🚀 Getting Started

### Prerequisites

- **Python**: 3.10 or higher
- **Node.js**: 18.0 or higher
- **Package Manager**: `npm` or `pnpm`

---

### 1. Backend Setup

1. **Clone the repository**:
   ```bash
   git clone <repo-url>
   cd Travel_advisor
   ```

2. **Create and activate a virtual environment**:
   ```bash
   python3 -m venv venv
   source venv/bin/activate  # On Windows: venv\Scripts\activate
   ```

3. **Install Python dependencies**:
   ```bash
   pip install -r requirements.txt
   ```

4. **Configure Environment Variables**:
   Create or edit the `.env` file in the project root:
   ```env
   OPENROUTER_API_KEY="your-openrouter-api-key-here"
   OPENROUTER_API_KEY_2="your-second-openrouter-api-key-here"
   OPENROUTER_MODEL="openai/gpt-oss-120b"
   ```
   > *Both API keys are required and must be distinct. Destination research, budget analysis, and hotel recommendations use `OPENROUTER_API_KEY`; itinerary and weather agents use `OPENROUTER_API_KEY_2`. The backend reports a configuration error instead of silently sending every agent through one key. The final guide is assembled from these agent results without an extra model call. `OPENROUTER_MODEL` is optional and defaults to `openai/gpt-oss-120b` (choose a tool-calling–capable model ID available on OpenRouter). All external data tools (Open-Meteo, REST Countries, ExchangeRate API, Nominatim) work without additional API keys.*

5. **Start the FastAPI server**:
   ```bash
   uvicorn api:app --host 0.0.0.0 --port 8000 --reload
   ```
   The backend will be live at `http://localhost:8000`.

---

### 2. Frontend Setup

1. **Navigate to the UI directory**:
   ```bash
   cd wanderful-ui
   ```

2. **Install Node dependencies**:
   ```bash
   npm install
   ```

3. **Start the Vite development server**:
   ```bash
   npm run dev
   ```
   Open your browser at **`http://localhost:5173`**.

---

### 3. Running via Terminal CLI (Optional)

You can also run the advisor directly in your terminal without starting the web server:

```bash
python main.py
```

Follow the interactive prompts (Destination, Dates, Travelers, Budget). When complete, your travel guide is printed directly in the terminal and saved as a formatted text file (e.g., `travel_guide_Tokyo_Japan.txt`).

---

## 🔌 API Reference

### `POST /api/plan`
Initiates the multi-agent planning workflow and streams updates over SSE.

#### Request Body
```json
{
  "destination": "Kyoto, Japan",
  "travel_dates": "October 2026",
  "travelers": 2,
  "budget": "mid-range"
}
```

#### SSE Stream Events
- `start`: Workflow initiated
  ```json
  {"type": "start", "message": "Assembling your travel team for Kyoto, Japan..."}
  ```
- `agent_done`: Individual agent completed its task
  ```json
  {"type": "agent_done", "agent": "destination_agent", "label": "Destination Expert"}
  ```
- `complete`: Final guide assembled
  ```json
  {
    "type": "complete",
    "final_plan": "# Complete Travel Guide...",
    "destination": "Kyoto, Japan",
    "travel_dates": "October 2026",
    "travelers": 2,
    "budget": "mid-range",
    "destination_info": "...",
    "itinerary": "...",
    "budget_estimate": "...",
    "hotel_recommendations": "...",
    "weather_info": "..."
  }
  ```
- `error`: Emitted if an unhandled error occurs
  ```json
  {"type": "error", "message": "Error details..."}
  ```

### `GET /`, `GET /health`, `GET /api/health`
Healthcheck endpoints returning server status.

```json
{
  "status": "ok",
  "service": "Voyaura Travel Advisor"
}
```

---

## 🛠️ Tech Stack

- **Frontend**: React 19, TypeScript, Tailwind CSS v4, Lucide React, React Router v7, React Markdown, Vite 8.
- **Backend**: FastAPI, Uvicorn, LangGraph, LangChain (`@tool` / `bind_tools`), `langchain-openai` for OpenRouter.
- **LLM**: OpenRouter model configured by `OPENROUTER_MODEL` (defaults to `openai/gpt-oss-120b`).
- **External Data APIs (Tools)**: Open-Meteo (Geocoding, Forecast, Archive), REST Countries, ExchangeRate API (`open.er-api.com`), OpenStreetMap Nominatim.

---

## 📄 License

This project is open-source and available under the [MIT License](LICENSE).
