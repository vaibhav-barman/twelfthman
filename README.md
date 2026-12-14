<p align="center">
  <img src="docs/assets/banner.svg" alt="TwelfthMan: AI match-day co-pilot for fantasy cricket" width="100%">
</p>

<p align="center">
  <img src="https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white" alt="Python 3.12">
  <img src="https://img.shields.io/badge/FastAPI-009688?logo=fastapi&logoColor=white" alt="FastAPI">
  <img src="https://img.shields.io/badge/LangGraph-1C3C3C?logo=langchain&logoColor=white" alt="LangGraph">
  <img src="https://img.shields.io/badge/React_18-20232A?logo=react&logoColor=61DAFB" alt="React 18">
  <img src="https://img.shields.io/badge/LLMs-Gemini%20%C2%B7%20Groq%20%C2%B7%20NVIDIA%20NIM-4285F4" alt="LLMs: Gemini, Groq, NVIDIA NIM">
  <img src="https://img.shields.io/badge/license-MIT-green" alt="MIT license">
</p>

<table align="center"><tr>
  <td align="center" width="20%"><img src="docs/assets/feature-rag.svg" width="48" alt=""><br><b>Grounded answers</b><br>Cited policy RAG</td>
  <td align="center" width="20%"><img src="docs/assets/feature-hitl.svg" width="48" alt=""><br><b>Human-approved</b><br>No action without your OK</td>
  <td align="center" width="20%"><img src="docs/assets/feature-resilience.svg" width="48" alt=""><br><b>Graceful degradation</b><br>Provider fallback chain</td>
  <td align="center" width="20%"><img src="docs/assets/feature-speed.svg" width="48" alt=""><br><b>Fast and cached</b><br>Low latency and cost</td>
  <td align="center" width="20%"><img src="docs/assets/feature-mobile.svg" width="48" alt=""><br><b>Installable PWA</b><br>Works on your phone</td>
</tr></table>

# TWELFTHMAN — Autonomous Fantasy Cricket Match-Day Co-Pilot

> **Demo Notice:** All match data, rosters, wallets, and US/Canada compliance policies in this prototype are **synthetic** and provided for demonstration only. Nothing in this application constitutes legal, tax, or financial advice.

**TWELFTHMAN** is a full-stack, zero-external-database agentic AI system built for US/Canada real-money fantasy cricket match-day operations (**India vs Australia T20**). It has a landing page with an AI chat assistant that **answers questions** and **takes actions** (books contest entries, swaps injured players), but never writes anything until you confirm. It combines a **proactive Contest-Booking Agent**, an **Event-Driven Pre-Toss Auto-Swap Agent** (with deterministic Python constraint solving and Human-in-the-Loop approval) and a **4-Stage Compliance-Grounded Hybrid RAG Pipeline** inside a **LangGraph Dual-Mode Intent Router** backed by a **Gemini-first ordered multi-provider LLM fallback chain**.

---

## What it does

| You say | The agent does |
| :--- | :--- |
| "What are points for a maiden over?" | Answers from the policy docs, with citations. Nothing changes. |
| "Book me into the $10 head-to-head" | Checks KYC, state eligibility, wallet, spots and lock time, then shows a confirm card. The entry is placed only when you click **Confirm booking**. |
| "Swap out my injured batter" | Finds the best legal replacement and stages it for your approval. |

`/` is the landing page with the chat widget. `/dashboard` is the match-day operations view.

## Why an AI engineer?

A chatbot demo is easy. One that can safely touch a user's money takes engineering:

- **Guardrails live in code, not in prompts.** The nodes that read and stage have no method that writes. Only the confirm endpoints can change a roster or a wallet.
- **The model never does the math.** Fees, balances, salary caps and eligibility are computed in Python and re-checked at confirm time.
- **Outages degrade safely.** Four-step provider failover, then a keyword router and templated replies if every provider is down.
- **Answers are grounded.** Hybrid retrieval with inline citations.
- **Behaviour is tested.** The test suite asserts that asking a question never changes state.

## Architecture

```mermaid
flowchart TD
    UI["React + Tailwind<br/>Landing page + chat widget (/) | Dashboard (/dashboard)"]
    WEBHOOK["POST /api/v1/webhooks/toss<br/>or /api/v1/simulate-toss"]
    CHAT["POST /api/v1/chat"]
    APPROVE["POST /api/v1/approve-swap<br/>(Explicit Human Approval)"]
    CONFIRM["POST /api/v1/confirm-booking<br/>(Explicit Human Confirm)"]

    UI --> CHAT
    UI --> WEBHOOK
    UI --> APPROVE
    UI --> CONFIRM

    subgraph LG["LangGraph Dual-Mode Intent Router (backend/agent_graph.py)"]
        ROUTER{"Entry Node: Intent Router<br/>Pydantic IntentClassification<br/>(Heuristic Fallback -> READ_ONLY_QA)"}
        CHAT --> ROUTER
        WEBHOOK -->|Saved XI INJURED / OUT| PATH_B

        subgraph PATH_A["Path A — Read-Only Q&A / Advisory (ReadOnlyEngineView: ZERO mutation access)"]
            RAG_NODE["read_only_policy_rag"]
            ADV_NODE["read_only_player_advisory"]
        end

        subgraph PATH_B["Path B — Action Proposal (ProposalStagingView: stages ONLY, never mutates)"]
            PROP_NODE["action_proposal<br/>Deterministic Constraint Solver<br/>(100 Cr Cap | Role Balance | Max 7/Team | CONFIRMED)"]
        end

        subgraph PATH_C["Path C — Contest Booking (BookingStagingView: stages ONLY)"]
            BOOK_NODE["action_booking_proposal<br/>Eligibility checks in Python"]
        end

        ROUTER -->|"ACTION_PROPOSAL (CONTEST_BOOKING)"| BOOK_NODE
        ROUTER -->|"READ_ONLY_QA (POLICY_RAG)"| RAG_NODE
        ROUTER -->|"READ_ONLY_QA (PLAYER_ADVISORY)"| ADV_NODE
        ROUTER -->|"ACTION_PROPOSAL (ROSTER_SWAP)"| PROP_NODE
    end

    subgraph RAG["4-Stage Hybrid RAG Pipeline (backend/rag_pipeline.py)"]
        S1["Stage 1: ## Header Section Chunking<br/>(doc_type, section_title, jurisdiction)"]
        S2["Stage 2: Query Decomposition<br/>(2-3 Sub-Queries via Fast LLM Chain)"]
        S3["Stage 3: Hybrid Retrieval + RRF<br/>In-Memory Qdrant (BAAI/bge-small-en-v1.5)<br/>+ BM25Okapi -> score = 1/(60 + rank) -> Top-8"]
        S4["Stage 4: LLM Rerank (Top-8 -> Top-3)<br/>+ Chain-of-Verification Inline [Source: ...] Grounding"]
        S1 --> S2 --> S3 --> S4
    end

    subgraph LLM["Gemini-First Ordered Fallback Chain (backend/llm_factory.py)"]
        P1["1. Primary: Gemini 4 Hydrogen<br/>(langchain-google-genai)"]
        P2["2. Fallback 1: Gemini 3.5 Flash Lite<br/>(langchain-google-genai)"]
        P3["3. Fallback 2: Groq<br/>(openai/gpt-oss-120b | 20b | qwen3.8-27b)"]
        P4["4. Fallback 3: NVIDIA NIM<br/>(nemotron-3.5 | kimi-k3.1-pro | glm-5.3-flash)"]
        DEG["Graceful Degradation<br/>Path B: Templated Swap Card<br/>Path A: Honest 'AI unavailable'"]
        P1 -->|429 / 5xx / timeout / invalid| P2
        P2 -->|failover| P3
        P3 -->|failover| P4
        P4 -->|all failed| DEG
    end

    ENGINE["Deterministic Fantasy Engine (backend/fantasy_engine.py)<br/>apply_roster_swap() re-validates ALL constraints"]

    RAG_NODE --> RAG
    RAG -.-> LLM
    ROUTER -.-> LLM
    PROP_NODE -.-> LLM
    PROP_NODE -->|Pending Swap Proposal Card| UI
    APPROVE --> ENGINE
    BOOK_NODE -->|Pending Booking Card| UI
    CONFIRM -->|"confirm_booking() re-checks everything"| ENGINE
    ENGINE -->|Updated XI + Confirmation| UI
```

### Key Engineering Guarantees

1. **Structural Read-Only Isolation (Graph-Enforced, Not Prompt-Only):**
   - Path A nodes receive `ReadOnlyEngineView`, which exposes **no** `stage_swap_proposal` or `apply_roster_swap` methods.
   - Path B receives `ProposalStagingView`, which can compute replacements and stage a `Pending Swap Proposal Card`, but has **no** `apply_roster_swap`.
   - Only `POST /api/v1/approve-swap` (triggered after the user clicks **Approve Swap**) can invoke `apply_roster_swap`.
   - Path C receives `BookingStagingView`, which can stage a booking but has **no** `confirm_booking`. Only `POST /api/v1/confirm-booking` debits the wallet, after re-running every eligibility check.
2. **Deterministic Python Constraint Engine (`backend/fantasy_engine.py`):**
   - The LLM never computes salary caps, team counts, or role splits.
   - Enforces **100.0-credit cap**, **role bounds** (`WK 1–4`, `BAT 3–6`, `AR 1–4`, `BOWL 3–6`), **max 7 players per team**, and **`CONFIRMED` Playing XI status**, ranking replacements by `(venue_avg + recent_form_avg)` descending.
3. **Ordered Multi-Provider LLM Chain (`backend/llm_factory.py`, zero OpenAI provider):**
   - Uses LangChain `.with_fallbacks()` with `.with_structured_output(schema)` bound to **each model before chaining**.
   - Fails over on 429 rate limits, 5xx errors, timeouts, empty/safety-blocked replies, and Pydantic validation failures.
   - Surfaces `provider_used`, `model_used`, and `fallbacks_tried` in every response, `rag_trace`, and UI provider chip.
4. **Zero External Databases:**
   - Runs 100% locally with `QdrantClient(":memory:")`, `rank_bm25` (`BM25Okapi`), and local `fastembed` (`BAAI/bge-small-en-v1.5`) embeddings.

---

## 3-Step Local Setup

### 1. Configure Environment & Install Backend Dependencies

```bash
cp backend/.env.example .env
# Add your GOOGLE_API_KEY (or GEMINI_API_KEY), GROQ_API_KEY, and/or NVIDIA_API_KEY in .env

uv venv --python 3.12 .venv
uv pip install --python .venv/bin/python -r backend/requirements.txt
```

### 2. Start the FastAPI Microservice

```bash
.venv/bin/uvicorn backend.main:app --reload --port 8000
```

Verify active LLM providers:

```bash
curl http://127.0.0.1:8000/api/v1/health/llm
```

### 3. Start the React + Tailwind Match-Day UI

```bash
cd frontend && npm install && npm run dev
```

Open **http://localhost:5173** for the landing page and chat widget, or **http://localhost:5173/dashboard** for the match-day dashboard.

---

## Docker (Single-Container Build)

Build and run both the FastAPI backend and production React UI on port `8000`:

```bash
docker build -t twelfthman .
docker run --rm -p 8000:8000 --env-file .env twelfthman
```

Then open **http://localhost:8000**.

---

## LLM Provider Configuration & Swappable Models

All model IDs are driven via `.env` with zero code changes (`backend/.env.example`):

| Priority | Provider | LangChain Package | Default Primary Model | Default Fast Model | Additional Supported Models |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **1 (Primary)** | Gemini "Hydrogen" | `langchain-google-genai` | `gemini-4-hydrogen` | `gemini-4-hydrogen` | `gemini-3.5-flash-lite` |
| **2 (Fallback 1)** | Gemini Flash Lite | `langchain-google-genai` | `gemini-3.5-flash-lite` | `gemini-3.5-flash-lite` | — |
| **3 (Fallback 2)** | Groq | `langchain-groq` | `openai/gpt-oss-120b` | `openai/gpt-oss-20b` | `qwen/qwen3.8-27b` |
| **4 (Fallback 3)** | NVIDIA NIM | `langchain-nvidia-ai-endpoints` | `nvidia/nemotron-3.5-super-vl-120b-a12b` | `nvidia/nemotron-3.5-lightning-30b-a3b` | `nvidia/nemotron-3-ultra-550b-a55b`, `deepseek-ai/deepseek-v4.1-flash`, `moonshotai/kimi-k3.1-pro`, `z-ai/glm-5.3-flash` |

---

## API Reference (`/api/v1`)

| Method | Endpoint | Purpose |
| :--- | :--- | :--- |
| `GET` | `/api/v1/state` | Returns user profile, match & pitch info, saved XI, credit meter, and any pending swap proposal |
| `POST` | `/api/v1/webhooks/toss` | Production toss event webhook (`{ player_id, status, reason }`) — triggers Path B if a saved-XI player is `INJURED` or `NOT IN PLAYING XI` |
| `POST` | `/api/v1/simulate-toss` | Flips star batter (`ind_bat_1`, Suryakumar Yadav) to `INJURED` via the same internal webhook handler and returns the Swap Proposal Card |
| `POST` | `/api/v1/approve-swap` | Human-in-the-Loop confirmation: re-validates all constraints and executes `apply_roster_swap` |
| `GET` | `/api/v1/contests` | Contest catalogue, the user's entries and wallet balance |
| `POST` | `/api/v1/confirm-booking` | Human-in-the-Loop confirmation (`{ user_id, proposal_id }`): re-checks eligibility, debits the wallet, creates the entry |
| `POST` | `/api/v1/cancel-booking` | Discards the pending booking |
| `POST` | `/api/v1/chat` | Dual-Mode Intent Router chat (`{ message }`) returning `{ answer, mode, mode_badge, proposal?, booking_proposal?, rag_trace }` |
| `POST` | `/api/v1/reset` | Restores pristine demo state from `backend/mock_data.json` |
| `GET` | `/api/v1/health/llm` | Reports configured providers, active primary/fast fallback order, and supported models |

---

## Running Tests

```bash
.venv/bin/pytest backend/tests/ -v
```

Test coverage includes:
- `backend/tests/test_fantasy_engine.py`: 100-credit cap, role balance, max 7 per team, benched/duplicate rejection, replacement ranking, staging vs approval, clean reset.
- `backend/tests/test_llm_fallback.py`: 429/5xx/timeout/empty/safety-blocked failover, per-model `.with_structured_output()` validation failover, missing-key skipping, fast-tier prioritization, total-outage trace.
- `backend/tests/test_rag_pipeline.py`: `##` header metadata chunking, Qdrant + BM25 + RRF retrieval accuracy, total-outage graceful degradation.
- `backend/tests/test_router.py`: Structural isolation assertions (`ReadOnlyEngineView` & `ProposalStagingView`), all 4 demo chips routing & non-mutation guarantees, total-outage degradation for both Path A & Path B.
- `backend/tests/test_api.py`: End-to-end FastAPI lifecycle (`health/llm` -> `state` -> `chat` -> `simulate-toss` -> `approve-swap` -> `reset` -> constraint rejection -> non-roster webhook).

---

## Project Structure

```text
twelfthman/
├── backend/
│   ├── config.py              # Pydantic Settings & .env loader
│   ├── models.py              # Strict Pydantic v2 API, Engine, RAG & Router schemas
│   ├── mock_data.json         # Synthetic India vs Australia T20 pool (22 players) & Aarav's XI
│   ├── fantasy_engine.py      # Deterministic rules engine (zero LLM math)
│   ├── llm_factory.py         # Ordered multi-provider LangChain fallback chain
│   ├── rag_pipeline.py        # 4-stage Qdrant + BM25 + RRF + Rerank + CoV pipeline
│   ├── agent_graph.py         # LangGraph Dual-Mode Intent Router + structural facades
│   ├── main.py                # FastAPI /api/v1 microservice + CORS + SPA fallback
│   ├── policies/              # 4 synthetic compliance, KYC, rules & T20 scoring docs
│   ├── tests/                 # Pytest suite (engine, fallback chain, RAG, router, API)
│   ├── requirements.txt
│   └── .env.example
├── frontend/
│   ├── src/
│   │   ├── App.tsx
│   │   ├── api.ts
│   │   ├── types.ts
│   │   ├── landing/           # Landing page + floating chat widget
│   │   └── components/        # Dashboard panels, swap & booking cards, grounding trace
│   ├── index.html
│   ├── package.json
│   ├── tailwind.config.js
│   └── vite.config.ts
├── Dockerfile                 # Multi-stage Node + Python 3.12 container
├── .dockerignore
└── README.md
```

---

## License

[MIT](LICENSE)
