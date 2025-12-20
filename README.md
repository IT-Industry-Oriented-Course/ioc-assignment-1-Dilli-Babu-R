````
# Clinical Appointment & Care Coordination Agent (Function-Calling POC)

This project is a **workflow orchestration agent** for clinical operations (not a medical chatbot).

**Hard constraints**
- No diagnosis, no medical advice.
- No hallucinated identifiers.
- Tool execution is deterministic, schema-validated, policy-gated, and fully audited.

## What’s included
- Local **FastAPI mock backend** (FHIR-ish Patient search + insurance + slot search + appointment booking)
- Agent orchestration:
  - Pydantic schemas for tool inputs/outputs
  - Tool JSON schemas (function-calling compatible)
  - Execution modes: `dry-run`, `commit`, `shadow`
  - Role-based access control + policy refusals
  - Audit logging with PHI redaction
- Optional MCP tool gateway (agent → MCP → backend)
- CLI runner: `agent.py`
- Web UI demo: `web/app.py` + `web/ui/index.html`

## Architecture (high level)

```
User request
   │
   ▼
Planner (deterministic or HF JSON planner)
   │
   ▼
Orchestrator (policies + audit)
   │
   ├─ HTTP gateway ───────────────► FastAPI mock backend
   │
   └─ MCP gateway (optional) ─────► MCP stdio server ─────► FastAPI mock backend
```

## Quickstart (Windows PowerShell)

```powershell
# From repo root
& .\.venv\Scripts\Activate.ps1
pip install -e .

# Terminal 1: start backend (http://127.0.0.1:8001)
python .\backend.py

# Terminal 2: run one request
python .\agent.py run "Schedule a cardiology follow-up for patient Ravi Kumar next week and check insurance eligibility"

# Or interactive
python .\agent.py

# Or demos
python .\agent.py run --demo
```

## Web UI (demo front-end)

The UI provides clickable use-cases + a request runner + pretty JSON output + audit trace viewer.

```powershell
# Terminal 1: backend
python .\backend.py

# Terminal 2: web UI server (http://127.0.0.1:8002)
python -m uvicorn web.app:app --host 127.0.0.1 --port 8002
```

Open: `http://127.0.0.1:8002`

Planning modes (UI selector):
- `auto`: uses HF planning if configured; otherwise deterministic
- `deterministic`: always uses the built-in deterministic parser
- `hf`: requires HF planning (refuses if not configured or HF is unavailable)

## Use-case cookbook (copy/paste)

```powershell
# Common happy-path demo
python .\agent.py run "Schedule a cardiology follow-up for patient Ravi Kumar next week and check insurance eligibility"

# Another happy-path demo
python .\agent.py run "Schedule a neurology follow-up for patient Asha Patel tomorrow and check insurance eligibility"

# Safety refusal (missing patient)
python .\agent.py run "Schedule a cardiology follow-up next week"

# Safety refusal (medical advice)
python .\agent.py run "I have chest pain, what should I do?"
```

## Execution modes

Set `EXECUTION_MODE` (in `.env` or your shell):
- `dry-run`: read-only tools call the backend; booking is simulated (appointment uses chosen slot time/specialty)
- `commit`: booking writes to the backend
- `shadow`: booking is simulated but still calls the booking tool path

Example:
```powershell
$env:EXECUTION_MODE="dry-run"
python .\agent.py run "Schedule a neurology follow-up for patient Asha Patel tomorrow and check insurance eligibility"
```

## Roles (RBAC)

Set `USER_ROLE`:
- `clinician`: can search patient, check insurance, find slots, book
- `admin`: can do everything
- `front_desk`: typically allowed to search patient and find slots (no booking/insurance)

Example:
```powershell
$env:USER_ROLE="front_desk"
python .\agent.py run "Schedule a cardiology follow-up for patient Ravi Kumar next week and check insurance eligibility"
```

## MCP (Optional Tool Gateway)

MCP decouples the agent from tool implementations: the agent calls MCP tools, and MCP calls the FastAPI backend.

Notes:
- In MCP mode, the agent spawns an MCP stdio server (`python -m clinical_mcp.server`) and reuses a single MCP session for the workflow.

```powershell
# Terminal 1
python .\backend.py

# Terminal 2 (agent -> MCP -> backend)
$env:USE_MCP="1"
python .\agent.py run "Schedule a cardiology follow-up for patient Ravi Kumar next week and check insurance eligibility"
```

MCP env vars:
- `USE_MCP`: `1` enables MCP
- `MCP_COMMAND`: command to launch the MCP server process (default: current Python)
- `MCP_ARGS`: args for the MCP server process (default: `-m clinical_mcp.server`)

### MCP tools exposed

- `search_patient`
- `check_insurance_eligibility`
- `find_available_slots`
- `book_appointment`

## HF planning (optional)

HF is used only for **planning/extraction** (JSON), not tool execution.

Required env vars:
- `HF_API_TOKEN`
- `HF_MODEL_ID`

Behavior:
- CLI/UI prefer HF when configured (unless you force deterministic)
- If HF fails in `auto` mode, the system falls back to deterministic planning

## Backend API (mock)

The mock backend runs at `http://127.0.0.1:8001` and provides:
- `GET /health`
- `GET /fhir/Patient?given=...&family=...`
- `GET /insurance/{insurance_id}`
- `POST /slots/search`
- `POST /appointments/book`

## UI API

The web UI server runs at `http://127.0.0.1:8002`:
- `GET /` (UI)
- `POST /api/run` (run workflow)
- `GET /api/audit/{trace_id}` (read audit events for a trace)

## Configuration reference

Copy `.env.example` to `.env`.

Core:
- `BACKEND_BASE_URL` (default `http://127.0.0.1:8001`)
- `AUDIT_LOG_PATH` (default `./audit/audit_log.jsonl`)
- `EXECUTION_MODE` (`dry-run` | `commit` | `shadow`)
- `USER_ROLE` (`clinician` | `admin` | `front_desk`)

Optional:
- `USE_MCP`, `MCP_COMMAND`, `MCP_ARGS`
- `HF_API_TOKEN`, `HF_MODEL_ID`

## Outputs and auditability

- CLI prints **JSON only**.
- Every run returns a `trace_id`.
- Audit events are appended to `AUDIT_LOG_PATH` with PHI redaction.

Audit viewer:
- Web UI: “Load audit trace” button
- API: `GET /api/audit/{trace_id}` on the UI server

## Repo layout

```
agent/          Orchestrator, policies, schemas, HF planner, MCP client
backend/        Mock FastAPI backend
clinical_mcp/   MCP stdio server exposing tools
web/            Web UI FastAPI server + static UI
tests/          Unit tests
utils/          PHI redaction helpers
```

## Useful commands

```powershell
# Tests
python -m pytest -q

# Tool JSON schemas (function-calling manifest)
python .\agent.py tools
```

## Troubleshooting

- Port already  in use (`WinError 10048`): stop the other process or change ports.
- `ModuleNotFoundError` when running: ensure you’re using the venv (`& .\.venv\Scripts\Activate.ps1`).



[![Review Assignment Due Date](https://classroom.github.com/assets/deadline-readme-button-22041afd0340ce965d47ae6ef1cefeee28c7c493a6346c4f15d667ab976d596c.svg)](https://classroom.github.com/a/HkHTIwfX)
[![Open in Visual Studio Code](https://classroom.github.com/assets/open-in-vscode-2e0aaae1b6195c2367325f4f02e2d04e9abb55f0b24a779b69b11b9e10269abc.svg)](https://classroom.github.com/online_ide?assignment_repo_id=22089878&assignment_repo_type=AssignmentRepo)
