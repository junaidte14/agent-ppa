# Agent PPA — Personal Productivity Assistant

**A persistent, tool-using AI assistant built with Python, FastAPI, PostgreSQL, React, and TypeScript.**

Agent PPA is a hands-on engineering project exploring how to build more reliable tool-using AI agents by combining LLM-based tool selection with application-level validation, authorization, human approval, persistent execution state, idempotency, retry handling, and recovery mechanisms.

The project has evolved from an experimental command-line agent into a full-stack personal productivity assistant with persistent conversations, notes management, and a browser-based human-in-the-loop approval workflow.

> **Project status:** Educational and experimental implementation. This project is not production-ready for high-impact external actions or unrestricted multi-user deployment.

---

## Why this project?

Connecting an LLM to tools is relatively straightforward. Building an agent that executes those tools safely, consistently, and reliably is a much harder engineering problem.

An agent may:

- Select an inappropriate tool.
- Generate invalid or incomplete arguments.
- Request an unauthorized operation.
- Repeat an operation after a timeout.
- Lose execution state when an application process stops.
- Encounter provider rate limits or transient failures.
- Require human authorization before performing a sensitive action.

Agent PPA explores an important design principle:

**The LLM proposes actions; the application validates, authorizes, approves, executes, and records them.**

The objective is to understand and implement the engineering mechanisms surrounding tool-using LLM agents rather than relying entirely on an agent framework to manage their execution.

## Key capabilities

### 1. LLM-powered conversations

- Interactive chat interface.
- Provider-independent LLM integration through LiteLLM.
- Structured tool calling.
- Persistent conversation history.
- Conversation loading, renaming, deletion, and pagination.
- Multi-step tool execution within an agent turn.

### 2. Notes management

The assistant supports persistent notes operations:

- Create notes.
- Retrieve notes.
- Update notes.
- Delete notes.
- List notes.
- Search notes.

Notes are persisted in PostgreSQL and accessed through separated repository, service, and API layers.

### 3. Application-level tool execution controls

The application controls how LLM-proposed tool calls are processed.

- Centralized tool registry.
- Structured tool definitions.
- Pydantic argument validation.
- Permission-based authorization.
- Controlled tool execution.
- Tool-call identity and idempotency handling.

The LLM is not treated as an authorization authority. Application code determines whether an operation is permitted.

### 4. Persistent human-in-the-loop approval

Sensitive operations can require explicit human approval.

The browser-based approval workflow follows this general process:

1. The LLM proposes a tool call.
2. The backend validates its arguments and checks its permissions.
3. The application creates a persistent approval request.
4. The agent turn pauses while waiting for a decision.
5. The frontend presents the approval request.
6. The user approves or rejects the operation.
7. The backend persists the decision.
8. If approved, execution resumes using the original tool-call identity.
9. The agent continues its workflow and persists the resulting execution state.

Important design consideration: the application does not hold an idempotency execution lease while waiting for human approval. The operation is claimed when it is ready to execute.

The backend uses the previously stored, validated arguments rather than trusting arguments supplied by the browser during approval.

### 5. PostgreSQL-backed persistence

The V1 implementation uses PostgreSQL as its primary persistence layer.

SQLAlchemy provides database interaction, while Alembic manages schema migrations.

Persistent application data includes:

- Notes.
- Conversations.
- Conversation messages.
- Agent turns and execution state.
- Approval requests.
- Idempotency and operation lifecycle records.

### 6. Idempotency and execution ownership

The execution layer uses PostgreSQL-backed operation records to manage repeated tool calls.

Implemented mechanisms include:

- Idempotency keys.
- Atomic operation claiming.
- Unique operation identity.
- Execution leases.
- Lease expiration and renewal.
- Ownership-token checks.
- Operation finalization.
- Explicit recovery-required states.
- Reconciliation of uncertain operations.

These mechanisms help prevent duplicate execution within the application's execution model.

**Important:** Database idempotency alone cannot guarantee exactly-once execution of external side effects. Reliable external integrations require cooperation from the external service, such as its own idempotency support, or a suitable reconciliation process.

### 7. Durable agent turns and recovery

Agent execution state is persisted so that interrupted workflows can be resumed.

The implementation includes:

- Persistent agent-turn lifecycle states.
- Execution checkpoints.
- Conversation and message persistence.
- Resumable approval workflows.
- Recovery of interrupted turns.
- Durable retry state.
- Persisted retry deadlines.
- Explicit retry handling after provider rate limits.

The system distinguishes between a workflow waiting for approval, a workflow waiting for a retry, and a workflow that has completed or failed.

### 8. Retry and rate-limit handling

LLM requests can encounter provider rate limits and transient errors.

The application includes:

- LLM request timeouts.
- Rate-limit error handling.
- Retry-delay extraction where available.
- Persisted retry deadlines.
- Explicit user-triggered retry.
- Recovery-aware execution state.

A workflow waiting for a retry is not automatically resumed simply because the application restarts. Its persisted state is used to determine when and how it can resume.

Retries are not universally safe for operations with external side effects.

---

## Architecture overview

The application separates the user interface, API layer, agent execution, business services, repositories, and persistence.

```text
                  User
                   |
                   v
          React / TypeScript UI
                   |
                   v
             FastAPI Backend
                   |
          +--------+--------+
          |                 |
          v                 v
      Chat API          Notes API
          |
          v
    Agent Execution Service
          |
          v
       Agent Loop
          |
          v
    LLM Client / LiteLLM
          |
          v
     Structured Tool Calls
          |
          v
      Tool Registry
          |
          v
  Validation and Authorization
          |
          v
    Approval Requirement?
          |
       +--+--+
       |     |
      Yes    No
       |     |
       v     |
 Persistent  |
  Approval   |
       |     |
       v     |
 Browser Decision
       |
       v
  Approved / Rejected
       |
       v
 Idempotency Claim
       |
       v
  Tool Execution
       |
       v
 Operation Finalization
       |
       v
 Persistent Agent State
       |
       v
   PostgreSQL
```

The exact execution path depends on the tool's permissions, approval requirements, and existing operation state.

### Architectural separation

The main architectural responsibilities are:

| Layer | Responsibility |
|---|---|
| Frontend | Chat, notes, conversation management, approval interface |
| API | HTTP endpoints and request/response handling |
| Agent execution | Tool-call orchestration and resumable agent workflows |
| Services | Business logic, approval management, turn management |
| Repositories | Database operations and persistence |
| Database | Persistent application and execution state |
| LLM adapter | Provider-independent model communication |

---

## Technology stack

| Component | Technology |
|---|---|
| Programming language | Python |
| Backend framework | FastAPI |
| Frontend | React |
| Frontend language | TypeScript |
| Frontend tooling | Vite |
| Database | PostgreSQL |
| ORM | SQLAlchemy |
| Database migrations | Alembic |
| Data validation | Pydantic |
| LLM integration | LiteLLM |
| Testing | pytest |

---

## Project structure

The project is organized around separate application responsibilities.

```text
agent-ppa/
│
├── api/
│   ├── dependencies/
│   ├── routes/
│   ├── schemas/
│   └── main.py
│
├── database/
│   ├── models/
│   ├── base.py
│   └── connection.py
│
├── repositories/
│
├── services/
│
├── tools/
│
├── migrations/
│   └── versions/
│
├── tests/
│
├── frontend/
│
├── prompts.py
├── agent.py
├── litellm_adapter.py
├── llm_interface.py
├── requirements.txt
├── alembic.ini
└── README.md
```

The tree is a high-level overview; individual modules may evolve as the application develops.

---

## Getting started

### Requirements

- Python 3.12 or compatible version.
- PostgreSQL.
- Node.js and npm.
- An API key for a supported LLM provider.
- Git.

### 1. Clone the repository

```powershell
git clone https://github.com/junaidte14/agent-ppa.git
cd agent-ppa
```

### 2. Set up the Python environment

```powershell
python -m venv venv
.\venv\Scripts\Activate.ps1
```

Install backend dependencies:

```powershell
python -m pip install -r requirements.txt
```

### 3. Configure PostgreSQL

Create a PostgreSQL database for the application.

The current development database is named:

```text
agent_ppa_v1
```

Configure the database connection using the environment-variable convention expected by the current database connection module.

Do not commit database credentials, API keys, or other secrets.

### 4. Configure the LLM provider

Configure the required provider credentials and model settings according to the current project configuration.

The LLM integration is implemented through a provider-independent interface and LiteLLM adapter.

### 5. Apply database migrations

From the project root:

```powershell
alembic upgrade head
```

To inspect the current migration revision:

```powershell
alembic current
```

### 6. Start the backend

The FastAPI application is defined in:

```text
api/main.py
```

A typical development startup command is:

```powershell
uvicorn api.main:app --reload
```

The API documentation is available at:

```text
http://127.0.0.1:8000/docs
```

The health endpoint is:

```text
http://127.0.0.1:8000/api/health
```

### 7. Start the frontend

Open another terminal and navigate to the frontend directory:

```powershell
cd frontend
npm install
npm run dev
```

Vite normally serves the development frontend at:

```text
http://localhost:5173
```

Follow the frontend configuration if the development port differs.

---

## Testing

The backend uses pytest for automated testing.

Run the complete test suite from the repository root:

```powershell
python -m pytest -v
```

The latest reported full test run for this development milestone was:

**383 passing tests.**

This is a point-in-time result, not a guarantee that every checkout or environment will produce the same result. Run the suite against the release commit to verify it independently.

The tests cover areas including:

- Tool execution and validation.
- Permission enforcement.
- Idempotency and operation claiming.
- Lease ownership and expiration.
- Approval creation and decisions.
- Approval-based execution resumption.
- Conversation persistence.
- Agent-turn lifecycle management.
- Recovery of interrupted workflows.
- Rate-limit retry handling.
- API behavior.

---

## Current limitations and security considerations

Agent PPA is an evolving engineering and research project. Several limitations remain.

- **Authentication and authorization:** A complete identity-aware, multi-user authentication and resource-ownership system has not yet been implemented.
- **Multi-worker coordination:** The current process-local turn lock coordinates execution within one application process. It is not a distributed locking mechanism for multiple Uvicorn workers.
- **External side effects:** Database idempotency does not independently guarantee exactly-once behavior in external services.
- **Approval security:** Persistent approval is implemented, but production deployment requires authenticated users, secure authorization boundaries, and additional operational controls.
- **Monitoring:** Structured execution observability and a comprehensive activity/event history are planned.
- **Prompt injection:** Prompt instructions and tool descriptions are not sufficient security boundaries against malicious or untrusted input.
- **Production deployment:** Additional work is required for secret management, access control, isolation, rate limiting, monitoring, security testing, and operational reliability.

The current implementation should be evaluated in a controlled environment and should not be used for unrestricted high-impact actions.

---

## Development roadmap

The project is being developed incrementally, with an emphasis on understanding the underlying engineering concepts before introducing higher-level agent frameworks.

Planned work includes:

### 1. Durable execution observability

- Structured agent execution events.
- Activity history and execution timelines.
- Tool-call lifecycle tracking.
- Approval, retry, and recovery event tracking.
- Failure attribution and execution metrics.

### 2. Experiment tracking

- Reproducible experiment configurations.
- Model and prompt version tracking.
- Agent and tool-definition version tracking.
- Trial-level execution records.

### 3. Benchmark-driven evaluation

- Custom PPA task benchmark.
- Automated final-state verification.
- Repeated-run consistency measurements.
- Tool-selection and argument accuracy.
- Reliability and safety metrics.
- Latency and token-cost analysis.

### 4. Research and comparative evaluation

Potential evaluation directions include:

- Berkeley Function Calling Leaderboard (BFCL).
- τ-bench.
- AgentDojo.

The objective is to investigate how application-level execution controls influence reliability, safety, and consistency in tool-using LLM agents.

These are planned evaluation activities; no comparative benchmark performance claims are made by this release.

---

## Learning and research motivation

Agent PPA is also a practical foundation for research into reliable and explainable safety enforcement in tool-using LLM agents.

The broader research interest is to investigate:

1. **Execution reliability:** How do application-level controls affect repeated execution, failures, retries, and recovery?
2. **Safety enforcement:** How effectively can permission policies and human approval prevent unauthorized operations?
3. **Consistency:** How stable are agent decisions and execution outcomes across repeated requests?
4. **Observability:** How can execution traces support failure attribution and reproducible evaluation?
5. **Trade-offs:** What impact do safety mechanisms have on task completion, latency, and operational cost?

The application is intended to serve as an experimental platform for controlled comparisons and empirical evaluation.

The existence of a safety or reliability mechanism does not establish that it is universally effective. Such claims require systematic testing and comparative evidence.

---

## References

### Engineering documentation

- [FastAPI documentation](https://fastapi.tiangolo.com/)
- [React documentation](https://react.dev/)
- [TypeScript documentation](https://www.typescriptlang.org/docs/)
- [LiteLLM documentation](https://docs.litellm.ai/docs/)
- [Pydantic documentation](https://docs.pydantic.dev/latest/)
- [SQLAlchemy documentation](https://docs.sqlalchemy.org/en/20/)
- [Alembic documentation](https://alembic.sqlalchemy.org/en/latest/)
- [PostgreSQL documentation](https://www.postgresql.org/docs/)
- [pytest documentation](https://docs.pytest.org/en/stable/)

### Reliability and agent evaluation research

- [AWS Builders' Library: Making retries safe with idempotent APIs](https://aws.amazon.com/builders-library/making-retries-safe-with-idempotent-apis/)
- [τ-bench: A Benchmark for Tool-Agent-User Interaction in Real-World Domains](https://arxiv.org/abs/2406.12045)
- [AgentDojo: A Dynamic Environment to Evaluate Prompt Injection Attacks and Defenses for LLM Agents](https://arxiv.org/abs/2406.13352)
- [Berkeley Function Calling Leaderboard](https://gorilla.cs.berkeley.edu/leaderboard)
- [AgentBench: Evaluating LLMs as Agents](https://arxiv.org/abs/2308.03688)

---

## Author

[Junaid Hassan](https://github.com/junaidte14)

## Repository

[GitHub — Agent PPA](https://github.com/junaidte14/agent-ppa)

---

**Agent PPA is an evolving engineering project. Its releases preserve implementation milestones while the project progresses toward systematic reliability, safety, and benchmark-driven evaluation.**