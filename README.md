# RescueNet AI

**RescueNet AI** is a local decision-support prototype for emergency relief supply coordination (food, water, medicines, and emergency kits) across multi-agent logistics pipelines.

> **IMPORTANT SAFETY NOTICE:** This is a **DEMO / SIMULATED** decision-support prototype, not an autonomous emergency dispatch authority. All coordinates, weather feeds, road statuses, and vehicle telemetry are simulated or user-entered unless an optional external API key is configured. Proposed routes are suggestions only and require authoritative local confirmation and explicit human operator approval prior to dispatch.

## Quickstart (Windows PowerShell)

```powershell
py -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
streamlit run app.py
```

*(Note: If your default `py` points to a pre-release Python without binary wheels, create the virtual environment with `py -3.12 -m venv .venv`.)*

No paid API keys or external services are required. Optional configuration variables are documented in `.env.example`.

## Running Tests

```powershell
pytest -v
```

## Demo Walkthrough

1. Launch the dashboard with `streamlit run app.py`.
2. Inspect the pre-seeded **DEMO / SIMULATED** coastal cyclone incident (`INC-001`), two affected shelters, two warehouses, and four vehicles.
3. Click **Run Multi-Agent Coordination** in the sidebar (or trigger another preset under **Trigger Demo Disaster**).
4. Review the **Overview & Risk Map** tab for incident risk, affected shelter needs, and color-coded simulated road segments / proposed primary and alternative routes.
5. Open **Inventory, Orders & Fleet** to inspect prioritized relief orders, warehouse stock levels, low-stock/shortage flags, and vehicle capacity assignments.
6. Open **Human Approval & Dispatch** to review Safety Agent advisories, acknowledge any warnings, explicitly **Approve** or **Reject** dispatch, and advance delivery statuses (`PENDING_DISPATCH` → `DISPATCHED` → `IN_TRANSIT` → `DELIVERED`).
7. Inspect **Agent Decision Log** for full structured audit events.

## Multi-Agent Architecture

All agents exchange typed `SharedWorkflowState` and `AgentResult` payloads (`database/models.py`) backed by SQLite (`database/db.py`):

- **`OrchestratorAgent`** (`agents/orchestrator.py`): Runs the sequential coordination pipeline, handles errors, and logs orchestration checkpoints.
- **`WeatherDisasterAgent`** (`agents/weather.py`): Assesses incident severity, weather data (optional OpenWeather with timeout-safe `SIMULATED` fallback), and overall risk.
- **`InventoryAgent`** (`agents/inventory.py`): Audits warehouse stock, flags low-stock thresholds, and detects network-wide supply deficits.
- **`OrderPriorityAgent`** (`agents/orders.py`): Validates positive supply requests and ranks orders deterministically by urgency, affected population, incident severity, and volume.
- **`RouteAgent`** (`agents/routes.py`): Computes risk-weighted primary routes and alternatives over the simulated road graph (`services/routing.py`), flagging `FLOODED`, `BLOCKED`, and `UNKNOWN` segments.
- **`FleetAgent`** (`agents/fleet.py`): Matches available vehicles to cargo weight and warehouse location, catching capacity mismatches (`services/optimization.py`).
- **`SafetyAgent`** (`agents/safety.py`): Validates inventory allocation, vehicle capacity, route hazards, and enforces the mandatory `PENDING_HUMAN_APPROVAL` dispatch gate.

## Project Structure

- `app.py` — Streamlit operations dashboard and Folium map
- `agents/` — `base.py`, `orchestrator.py`, `weather.py`, `inventory.py`, `orders.py`, `routes.py`, `fleet.py`, `safety.py`
- `database/` — `models.py`, `db.py`, `seed.py`
- `services/` — `routing.py`, `optimization.py`, `integrations.py`
- `data/` — `demo_network.py` (simulated road graph, supply catalog, disaster presets)
- `tests/` — `test_rescuenet.py`

## Known Limitations

- **Simulated Road & Telemetry Data:** Road conditions, node coordinates, and vehicle positions are static simulated data in `data/demo_network.py` unless extended with authorized live feeds.
- **Single-Warehouse Allocation per Order:** Each order is fulfilled from the best-scoring single warehouse rather than splitting one order across multiple warehouses.
- **Deterministic Heuristics:** Prioritization, routing, and vehicle matching use transparent deterministic algorithms (an LLM reasoning layer can be plugged into `BaseAgent` subclasses later).
- **Local SQLite Persistence:** Designed for single-operator local demonstration (`rescuenet.db`).
