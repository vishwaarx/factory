# Factory (TML) — Working notes for Claude Code

## What this project is
Tata Motors Factory agent: Production / Subassembly / Dispatch orchestrator. Built on **Claude Agent SDK** (not LangChain / CrewAI).

## Non-negotiable rules
1. **The Factory ends at `DEALER_RECEIVED`.** There is no `delivered` stage. PDI / customer handover belong to the Dealer agent.
2. **The Factory never communicates with the customer.** All outbound messages target the dealer.
3. **Factory only talks to Tier 1 suppliers.** Never Tier 2 or 3.
4. Every tool returns this universal envelope (as JSON inside the SDK's `content[0].text`):
   `{ "data": {...}, "state_update": {...}, "logs": [...], "dealer_messages": [...] }`
5. Use the SDK patterns: `@tool` for tools, `create_sdk_mcp_server` for per-agent tool servers, `ClaudeSDKClient` for running sub-agents, `allowed_tools` for permissions.

## Architecture in one paragraph
`Dealer demand → Orchestrator → Factory sub-agent → Subassembly sub-agent → Dispatch sub-agent → Dealer receipt confirmation.`
Each sub-agent has its own MCP server and its own allowed_tools list. The orchestrator advances vehicles through the `VehicleStage` state machine defined in `src/pipeline/state_machine.py`.

## Where things live
- Models (the contracts): `src/models/`
- Tools (the actions): `src/tools/`
- Sub-agents (LLM + tool servers): `src/agents/`
- Pipeline state machine: `src/pipeline/`
- Dealer-facing API: `src/dealer_interface/`
- Dashboards / KPIs: `src/management/`
- DB layer: `src/db/`
- Seeds + example: `scripts/`

## Tool envelope (universal contract)
```json
{
  "data": { "...tool-specific output..." },
  "state_update": { "stage": "factory_calloff", "key": "value" },
  "logs": ["human-readable log line"],
  "dealer_messages": [{"dealer_id": "BLR-042", "vin": "...", "message": "..."}]
}
```

## Run quickly
```bash
pip install -e .
python scripts/seed_data.py
uvicorn src.main:app --reload
python scripts/run_example.py
```
