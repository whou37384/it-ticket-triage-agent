# IT Ticket Triage & Resolution Agent

**Track:** Enterprise Agents  
**Framework:** Google Agent Development Kit (ADK-Python) + Gemini + FastAPI

A synthetic, production-structured multi-agent IT support assistant for a fictional company (**Northstar Gadgets**, `@northstargadgets.example`). It triages incoming employee IT tickets, enriches context concurrently from a synthetic employee directory, cross-session memory, and runbook knowledge base, enforces deterministic severity/security guardrails, pauses high-risk (`P1` / security / privileged access) tickets for **human-in-the-loop (HITL)** manager approval, and refines its reply through an automated quality-review loop.

> **Disclaimer:** All company names, employee profiles, email addresses (`*.example`), tickets, and KB articles in this repository are **100% synthetic/fictional**. No real customer data, proprietary code, or credentials are included.

---

## Problem & Solution

- **Problem:** Enterprise IT service desks spend excessive time on repetitive triage—manually pulling requester context, digging through runbooks, assigning severity/SLAs, and checking whether a ticket needs security escalation.
- **Solution:** Instead of a single monolithic prompt, this project applies a **decomposed multi-agent workflow** backed by typed tools, bounded context, short- and long-term memory, deterministic guardrails, and an audit-friendly HITL escalation queue.

---

## Architecture

```mermaid
flowchart TD
    User([Employee / Caller]) --> Entry{Interface}
    Entry -->|REST| API[FastAPI Server<br/>app/server.py]
    Entry -->|CLI / ADK Web| ADK[ADK Runner + App<br/>EventsCompactionConfig]
    API --> ADK

    ADK --> Coord[intake_coordinator<br/>root_agent + Guardrails]
    Coord -->|Status / History| Lookup[status_lookup_agent]
    Coord -->|New Issue / Request| Seq[ticket_resolution_pipeline<br/>SequentialAgent]

    subgraph Seq [SequentialAgent]
        direction TB
        Par[context_enrichment_stage<br/>ParallelAgent]
        Emp[employee_context_agent<br/>Profile + load_memory]
        KB[kb_research_agent<br/>search_knowledge_base]
        Par --> Emp
        Par --> KB
        Emp --> Clf[triage_classifier_agent<br/>output_schema: TriageClassification]
        KB --> Clf
        Clf --> Loop[response_refinement_loop<br/>LoopAgent max=2]
        subgraph Loop [LoopAgent]
            Draft[draft_writer_agent<br/>upsert ticket + HITL approval]
            Rev[quality_reviewer_agent<br/>policy audit + exit_loop]
            Draft --> Rev
            Rev -.->|Critique| Draft
        end
    end

    Draft --> Store[(SQLite TicketStore<br/>Synthetic Data)]
    Lookup --> Store
    Coord -->|after_agent_callback| Mem[(MemoryService<br/>InMemory / Vertex AI)]
    ADK --> Obs[OpenTelemetry Traces<br/>+ JSON Logs w/ Redaction]
```

---

## Evaluation Criteria Mapping

| Criterion | Implementation Highlights | Key Files |
| :--- | :--- | :--- |
| **Tool & Interface Design** | 6 typed, docstring-documented ADK function tools returning structured dicts with input validation and deterministic SLA/queue routing; FastAPI REST endpoints (`/health`, `/api/v1/triage`, `/api/v1/tickets`, `/api/v1/tickets/{id}/decision`), interactive CLI, and standard `adk web` discovery. | [ticket_tools.py](app/tools/ticket_tools.py), [models.py](app/models.py), [server.py](app/server.py), [cli.py](app/cli.py) |
| **Context & Memory** | Configurable `SessionService` (`memory`, `sqlite`, `vertex`) with shared state across sub-agents via `output_key` and `tool_context.state`; configurable cross-session `MemoryService` (`memory`, `vertex`) populated by `persist_session_to_memory` and recalled via `load_memory`; ADK `EventsCompactionConfig` plus bounded, redacted KB snippets. | [memory.py](app/memory.py), [context.py](app/context.py), [agent.py](app/agent.py) |
| **Orchestration & Logic** | Hierarchical multi-agent graph combining `LlmAgent` routing, `SequentialAgent`, `ParallelAgent` (concurrent context enrichment), structured Pydantic `TriageClassification`, and `LoopAgent` (draft + quality reviewer with `exit_loop`). **Strategic tiered model routing** (`flash-lite` for routing/lookup/enrichment, `flash` for triage/drafting, `pro` for policy review and dynamic escalation on `P1`/security or reviewer-critique retries). Deterministic `before_model_guardrail`, `before_tool_guardrail`, and HITL approval queue. | [agent.py](app/agent.py), [routing.py](app/routing.py), [callbacks.py](app/callbacks.py), [runtime.py](app/runtime.py) |
| **Observability & Tracing** | OpenTelemetry `TracerProvider` (`none` / `console` / `otlp`) with custom spans across HTTP requests, agent turns, tool calls, model-routing decisions, and DLP de-identification; structured JSON logging enriched with `trace_id`, `span_id`, `session_id`, `user_id`, `ticket_id`; **Google Cloud DLP API** (`DlpServiceClient.deidentify_content`) PII redaction with deterministic regex fallback; ADK evalset + offline deterministic evaluation runner. | [observability.py](app/observability.py), [dlp.py](app/dlp.py), [ticket_triage.evalset.json](eval/ticket_triage.evalset.json), [run_eval.py](eval/run_eval.py) |
| **Infrastructure & CI/CD** | Multi-stage, non-root `Dockerfile` with `HEALTHCHECK` and locked `uv.lock`; GitHub Actions CI running `ruff`, `pytest --cov`, offline eval, secret hygiene check, and Docker build; least-privilege Terraform (`roles/aiplatform.user`, `roles/cloudtrace.agent`, `roles/logging.logWriter`), Cloud Run manifest, and deploy script. | [Dockerfile](Dockerfile), [ci.yml](.github/workflows/ci.yml), [main.tf](infra/main.tf), [deploy_cloud_run.sh](scripts/deploy_cloud_run.sh) |

---

## Project Structure

```text
it-ticket-triage-agent/
├── app/
│   ├── __init__.py
│   ├── agent.py              # Multi-agent hierarchy + root_agent & ADK App exports
│   ├── callbacks.py          # Prompt-injection, secret redaction, tool audit guardrails
│   ├── cli.py                # Interactive local CLI REPL
│   ├── config.py             # Pydantic Settings loaded from environment
│   ├── context.py            # Truncation & sanitization helpers
│   ├── dlp.py                # Google Cloud DLP API PII redactor w/ regex fallback
│   ├── memory.py             # SessionService & MemoryService factories + callback
│   ├── models.py             # Domain enums, SLA maps, TriageClassification, API schemas
│   ├── observability.py      # OpenTelemetry tracing + structured JSON logger
│   ├── routing.py            # Strategic tiered model router & dynamic escalation rules
│   ├── runtime.py            # TicketAgentRuntime wrapping ADK Runner
│   ├── server.py             # FastAPI service + HITL manager decision endpoint
│   ├── data/
│   │   ├── seed_data.py      # Synthetic employees, KB runbooks, sample tickets
│   │   └── store.py          # SQLite repository for tickets and approvals
│   └── tools/
│       └── ticket_tools.py   # Typed ADK function tools
├── eval/
│   ├── ticket_triage.evalset.json  # ADK-compatible synthetic evaluation cases
│   └── run_eval.py                 # Offline deterministic eval (KB recall, guardrails, P1 guard)
├── infra/
│   ├── main.tf                     # Terraform: APIs, least-privilege SA, AR, Cloud Run v2
│   └── cloudrun-service.yaml       # Declarative Cloud Run service manifest
├── scripts/
│   └── deploy_cloud_run.sh         # One-command Cloud Run deployment script
├── tests/                          # Offline pytest suite (mocked runtime, temp SQLite)
├── .github/workflows/ci.yml        # GitHub Actions CI pipeline
├── Dockerfile
├── Makefile
├── pyproject.toml
├── uv.lock
└── .env.example
```

---

## Quickstart (Local)

### Prerequisites
- Python 3.11+ (3.12 recommended)
- [uv](https://docs.astral.sh/uv/getting-started/installation/)
- Either a **Gemini API key** (Google AI Studio) or a **Google Cloud project** with Vertex AI enabled.

### 1. Clone and install
```bash
git clone https://github.com/whou37384/it-ticket-triage-agent.git
cd it-ticket-triage-agent
uv sync --extra dev
cp .env.example .env
# Edit .env and set GOOGLE_API_KEY (or Vertex AI settings)
```

### 2. Run via ADK Web UI, CLI, or FastAPI
```bash
# Option A: ADK Developer UI (select "app" in the dropdown)
make run-adk

# Option B: Interactive CLI
make run-cli

# Option C: FastAPI HTTP Server on http://localhost:8080
make run-api
```

### 3. Example API Calls
```bash
# Health check
curl http://localhost:8080/health

# Submit a new VPN issue (P3, self-service KB-101)
curl -X POST http://localhost:8080/api/v1/triage \
  -H "Content-Type: application/json" \
  -d '{
    "user_id": "alex.rivera@northstargadgets.example",
    "message": "Hi, my CorpVPN fails with error 408 timeout from home."
  }'

# Submit a P1 phishing report (triggers HITL approval queue)
curl -X POST http://localhost:8080/api/v1/triage \
  -H "Content-Type: application/json" \
  -d '{
    "user_id": "jordan.kim@northstargadgets.example",
    "message": "Urgent! I entered my password on a fake SSO phishing link."
  }'

# Inspect pending approvals / tickets
curl "http://localhost:8080/api/v1/tickets?status=awaiting_approval"

# Record a manager decision (replace INC-1003 with the created ticket ID)
curl -X POST http://localhost:8080/api/v1/tickets/INC-1003/decision \
  -H "Content-Type: application/json" \
  -d '{
    "approved": true,
    "reviewer": "sec.lead@northstargadgets.example",
    "comment": "Approved forced session revocation."
  }'
```

---

## Testing & Evaluation

All unit tests and offline evaluations run **without** calling external LLMs or cloud APIs:

```bash
make lint   # ruff check + format check
make test   # pytest with coverage report
make eval   # offline KB recall@1, guardrail accuracy, and P1 HITL guard
```

To run the live ADK evaluation set against Gemini (requires valid credentials in `.env`):

```bash
uv run adk eval app eval/ticket_triage.evalset.json
```

---

## Deployment (Google Cloud)

### Cloud Run (via script)
```bash
export GOOGLE_CLOUD_PROJECT="your-gcp-project-id"
export GOOGLE_CLOUD_LOCATION="us-central1"
bash scripts/deploy_cloud_run.sh
```
The script creates a dedicated, least-privilege service account (`it-ticket-agent-sa`) with only `roles/aiplatform.user`, `roles/cloudtrace.agent`, and `roles/logging.logWriter`, and deploys the service with `--no-allow-unauthenticated`.

### Managed Vertex AI Sessions & Memory Bank
When hosting with Vertex AI Agent Engine, set:
```bash
GOOGLE_GENAI_USE_VERTEXAI=TRUE
SESSION_BACKEND=vertex
MEMORY_BACKEND=vertex
AGENT_ENGINE_ID=your-agent-engine-id
```

---

## Production Hardening Notes

To keep this assessment repository self-contained and easy to review locally, tickets default to a local SQLite database and sessions/memory default to in-memory backends. For a real multi-instance deployment, pair the provided `Dockerfile` and Terraform with:
- Persistent `SESSION_BACKEND=vertex` and `MEMORY_BACKEND=vertex` (or Cloud SQL / Firestore for tickets).
- Identity-Aware Proxy (IAP) or OAuth2 authentication in front of FastAPI, binding `user_id` to verified caller claims.
- Model Armor floor settings and dedicated workload/agent identities for defense-in-depth.

---

## License

MIT — see [LICENSE](LICENSE).
