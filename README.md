# Factory — TML Supply Chain Orchestrator

Tata Motors supply chain automation agent. Sits between the Tier 1 supplier agent and the Dealer agent.

## What it does

The Factory is an **orchestrator with 3 sub-agents** built on the Claude Agent SDK:

1. **Production** — Receives demand, explodes BOM, sends call-offs to **Tier 1 only**, locks schedule, runs Press → Weld → Paint.
2. **Subassembly** — Trim → Chassis → Final → Testing & QC.
3. **Dispatch** — Allocates vehicles, plans logistics, tracks transit, confirms dealer receipt.

**Boundaries:**
- The Factory **never** talks to the customer. All communication goes to the Dealer agent.
- Production **only** talks to Tier 1. Never Tier 2 or 3.
- The Factory ends at `DEALER_RECEIVED`. PDI, finance, RTO, customer handover belong to the Dealer agent.

## Install

```bash
pip install -e .
cp .env.example .env  # then add your ANTHROPIC_API_KEY (or drop a Vertex JSON in .secrets/)
```

## Run

### Standalone (Factory only, simulated Tier 1)

```bash
python scripts/seed_data.py
uvicorn src.main:app --port 8000
# UI:   http://localhost:8000
```

### Full stack (Factory + T1 agent)

The Tier 1 agent (`shadow_net/t1`) is a separate FastAPI service that wraps a
LangGraph-driven T3 → T2 → T1 build pipeline. The Factory reaches it at
`T1_AGENT_URL` (default `http://localhost:9001`). If T1 is offline, the Factory
falls back to its simulated Tier 1 — the pipeline always runs.

```bash
# Terminal 1 — T1 agent (port 9001)
cd Y:\Hackathon\Hyderabad\shadow_net\t1\t1
python -m uvicorn tml_agentic_os.server:app --port 9001

# Terminal 2 — Factory (port 8000)
cd C:\Users\GenAIHYDSYPUSR98\Desktop\Hothouse\agent2-tml
python -m uvicorn src.main:app --port 8000
```

Or just double-click `run_both.bat` from this directory — it opens both consoles for you.

Once running, the top bar of the UI shows a **T1: online** pill when the T1
service is reachable. Submit any demand and the call-off step calls T1's
`/api/t1/build`, which returns real T2/T3 supplier results.

## Project layout

```
src/
  models/              Pydantic contracts
  tools/               @tool-decorated async functions
  agents/              Sub-agent MCP servers + ClaudeSDKClient wrappers
  pipeline/            State machine (IDLE → DEALER_RECEIVED) + runner
  dealer_interface/    Dealer message bus + FastAPI routes
  management/          KPI dashboard + alert engine
  integrations/        T1 agent HTTP client
  db/                  SQLite + repositories
```

## Tech stack

`claude-agent-sdk` · `fastapi` · `uvicorn` · `pydantic` · `aiosqlite` · `anyio` · `httpx`
