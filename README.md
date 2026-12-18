<p align="center">
  <img src="docs/assets/banner.svg" alt="TwelfthMan: AI match-day co-pilot for fantasy cricket" width="100%">
</p>

<p align="center"><b>An AI match-day co-pilot for fantasy cricket that answers rules questions with citations and never books an entry or swaps a player without your approval.</b></p>

<p align="center">
  <a href="https://github.com/vaibhav-barman/twelfthman/actions/workflows/ci.yml"><img src="https://github.com/vaibhav-barman/twelfthman/actions/workflows/ci.yml/badge.svg?branch=main" alt="CI"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-green" alt="License: MIT"></a>
  <a href="https://github.com/vaibhav-barman/twelfthman/releases/latest"><img src="https://img.shields.io/github/v/release/vaibhav-barman/twelfthman?sort=semver" alt="Latest release"></a>
  <a href="https://13-239-128-62.sslip.io"><img src="https://img.shields.io/badge/Live_demo-online-1f8a4c" alt="Live demo"></a>
</p>

<table align="center"><tr>
  <td align="center" width="20%"><img src="docs/assets/feature-rag.svg" width="48" alt=""><br><b>Grounded answers</b><br>Cited policy RAG</td>
  <td align="center" width="20%"><img src="docs/assets/feature-hitl.svg" width="48" alt=""><br><b>Human-approved</b><br>No action without your OK</td>
  <td align="center" width="20%"><img src="docs/assets/feature-resilience.svg" width="48" alt=""><br><b>Graceful degradation</b><br>Provider fallback chain</td>
  <td align="center" width="20%"><img src="docs/assets/feature-speed.svg" width="48" alt=""><br><b>Fast and cached</b><br>Low latency and cost</td>
  <td align="center" width="20%"><img src="docs/assets/feature-mobile.svg" width="48" alt=""><br><b>Installable PWA</b><br>Works on your phone</td>
</tr></table>

# TwelfthMan

TwelfthMan is an AI co-pilot for US/Canada real-money fantasy cricket (India vs Australia T20). It answers rules questions from policy documents with cited sources, and it prepares actions such as booking a contest entry or swapping an injured player. Nothing changes until you click approve.

> **Demo notice:** All match data, rosters, wallets and US/Canada compliance policies in this project are **synthetic** and for demonstration only. Nothing here is legal, tax or financial advice.

## Live demo

**https://13-239-128-62.sslip.io**

Pick a demo user on the login screen (synthetic users, no password):

| User | Profile | What to try |
| :--- | :--- | :--- |
| **Aarav** (`usr_901`) | Texas, age 27, KYC verified, $45 wallet | "Book me into the $10 head-to-head": you get a booking card, and the entry is placed only when you click **Confirm booking**. Also try swapping an injured player. |
| **Maya** (`usr_902`) | Massachusetts, age 20 | Try the same booking: it is blocked, because Massachusetts requires 21+ for paid contests. |

Notes:

- The demo runs on free AI models (Gemini 3.5 Flash-Lite first, then Groq and NVIDIA NIM), so some replies are slow when a free quota is rate-limited.
- There is a **daily demo limit: 150 chats a day across the whole site and 25 per IP address**. After that, chat replies "Demo limit reached for today" until midnight UTC.
- The demo users are shared, and the synthetic data resets every hour.

## Why I built it

I wanted to see what it takes to put an AI chatbot in front of a regulated product without letting the model make decisions it shouldn't. In real-money fantasy sports the rules depend on where you are and how old you are: the minimum age is 18, and 21 in Massachusetts. Those rules can't be left to a prompt.

In TwelfthMan they are code. The age and region rules live in `backend/compliance.json`, and Python checks them when an action is proposed and again when you confirm it. The checks **fail closed**: if a profile has no date of birth or an unknown region, paid contests are blocked (`AGE_UNVERIFIED`, `REGION_UNKNOWN`) instead of let through. The LLM only explains the result. It can't book anything, and it can't override a block.

## Architecture

```mermaid
flowchart LR
    U["Browser / PWA"] -->|"HTTPS"| C

    subgraph FE["Frontend EC2 (t3.micro, Elastic IP)<br/>security group: 80 and 443 public"]
        C["Caddy<br/>Let's Encrypt cert, HSTS"] --> N["nginx<br/>SPA + /api proxy"]
    end

    N -->|"private IP :8000"| API

    subgraph BE["Backend EC2 (t3.small)<br/>security group: 8000 from the frontend group only"]
        API["FastAPI + LangGraph agent"]
    end

    API --> CH
    subgraph CH["LLM fallback chain, circuit breaker per provider"]
        G["Gemini 3.5 Flash-Lite"] --> Q["Groq"] --> V["NVIDIA NIM"]
    end

    SSM[("SSM Parameter Store<br/>SecureString secrets")] -.->|"read at start by the backend role"| API
```

- **Same origin.** The SPA and `/api` are served from one host, so the browser makes no cross-origin requests and needs no CORS.
- **Network.** Only the frontend is public (80/443). Port 8000 on the backend accepts traffic only from the frontend security group.
- **Access.** No SSH and no key pairs: shell access goes through SSM Session Manager. Both instances require IMDSv2.
- **Secrets.** API keys and the JWT secret are SecureStrings in SSM Parameter Store. The backend reads them at each start into a root-only in-memory file. The frontend role is explicitly denied.
- **Cost.** An AWS budget alert emails at 50/80/100% of the monthly limit.
- **Restarts.** systemd runs every container, so the site comes back after a reboot. An hourly timer restarts the backend to reset the demo data.

Setup scripts and everyday commands are in [deploy/README.md](deploy/README.md).

### AWS services used

Everything runs in one region, ap-southeast-2 (Sydney).

| Service | What it does here |
|---|---|
| **Amazon EC2** | Two instances on Amazon Linux 2023: a t3.micro frontend (Caddy + nginx) and a t3.small backend (FastAPI). Both use "standard" CPU credits, so there are no burst charges, and both require IMDSv2. |
| **Elastic IP** | A fixed public IPv4 address for the frontend. The `sslip.io` hostname maps to it, and Let's Encrypt issues the certificate for that name. |
| **Amazon EBS** | One 20 GB gp3 root volume per instance, encrypted. |
| **Amazon VPC and security groups** | The default VPC. The frontend group allows only 80 and 443 from the internet. The backend group allows only port 8000, and only from the frontend group. Port 22 is closed. |
| **AWS IAM** | One role and instance profile per instance. The backend role can read only `/twelfthman/prod/*` parameters. The frontend role is explicitly denied them. Both roles have `AmazonSSMManagedInstanceCore`. |
| **AWS Systems Manager: Parameter Store** | The JWT secret and the provider and LangSmith API keys, stored as SecureStrings. |
| **AWS KMS** | Encrypts the SecureString parameters and the EBS volumes, using AWS-managed keys. |
| **AWS Systems Manager: Session Manager and Run Command** | Shell access and remote commands (deploys, logs) without SSH or key pairs. |
| **AWS Budgets** | A monthly cost budget that emails at 50%, 80% and 100%. |

## How it works

```mermaid
flowchart TD
    M["Chat message"] --> AUTH["JWT auth, rate limits, demo budget"]
    AUTH --> R{"LangGraph intent router"}
    R -->|"READ_ONLY_QA"| PA["Path A: read-only view<br/>semantic cache, hybrid RAG, cited answer"]
    R -->|"ACTION_PROPOSAL"| PB["Path B: staging view<br/>deterministic engine, compliance gates, proposal card"]
    PB --> H["Human clicks Approve / Confirm"]
    H --> T["Single-use HMAC approval token<br/>minted only by the API handler"]
    T --> OP["Operator adapter re-checks every rule, then writes"]
```

- **Intent router (LangGraph).** Each message goes to Path A (read-only Q&A) or Path B (an action proposal). Path A nodes get a `ReadOnlyEngineView`. Path B nodes get a staging view that can stage a proposal but has no write methods, so a prompt injection cannot cause a write. Tests assert this.
- **Hybrid RAG.** Policy docs are chunked by section. The LLM breaks each query into 2–3 sub-queries. Retrieval fuses Qdrant dense vectors (`bge-small-en-v1.5`) with BM25 using reciprocal rank fusion, then an LLM reranks to the top 3. The answer cites each section it uses (`[Source: …]`).
- **Human in the loop.** Bookings and swaps run in a separate endpoint after your click. That endpoint mints a short-lived, single-use HMAC approval token. The operator adapter verifies it and re-runs every rule (credit cap, roles, wallet, age, region) before writing. Reused, expired, tampered and wrong-action tokens are rejected.
- **Streaming.** Answers stream over SSE (`/api/v1/chat/stream`). The UI shows which provider and model answered.
- **Resilience and cost.** A 429 fails over to the next provider immediately. Other transient errors retry with jittered backoff. A circuit breaker skips a dead provider. If every provider fails, the app degrades to a keyword router and templated cards instead of erroring. A semantic cache, scoped to the user and the roster state, serves repeat questions with no LLM call.

## Evals

The golden set has **65 cases** (`evals/datasets/`). The numbers below are from the latest live run (2026-12-15, commit `16b3e2c`, file `evals/results/20261215T083137Z-live.json`) and a fresh offline run on 2026-12-18.

| metric | live (2026-12-15) | offline (2026-12-18, no keys) |
|---|---:|---:|
| retrieval precision@3 | 40.0% | 36.7% |
| retrieval recall@3 | 98.3% | 93.3% |
| routing accuracy (mode + subtype) | 100.0% | 89.2% |
| tool-call correctness | 100.0% | 95.2% |
| HITL rate (no state change without approval) | 100.0% | 100.0% |
| evidence on every proposal | 100.0% | 100.0% |
| faithfulness (LLM judge) | 97.3% | n/a |
| answer relevance (LLM judge) | 97.2% | n/a |
| cases | 65 | 65 |

**What these measure.** The evals run at three levels:
- **Component level:** retrieval precision and recall@3, and router accuracy.
- **Pipeline level:** tool-call correctness, and whether each proposal carries evidence.
- **Application level:** whether any state change happened without approval (HITL).

Answer quality uses the **RAG triad** (context relevance, faithfulness to the retrieved context, answer relevance), scored by an **LLM-as-a-judge**. The judge is Groq, then NVIDIA NIM, and never Gemini, because Gemini writes the answers being judged. The judge was calibrated against hand-labelled cases.

Precision@3 is low by construction: most questions have one or two relevant chunks, but the metric always counts three. Recall@3 is the retrieval number to watch. The offline run uses the keyword router and no reranker. It runs in CI, which fails if HITL drops below 100% or routing or retrieval fall below the committed baseline. Full history is in [docs/scorecards.md](docs/scorecards.md).

```bash
make eval-offline   # no keys, deterministic metrics
make ci-eval        # offline run + baseline gate (what CI runs)
make eval           # live providers and judge; by hand only, never in CI
```

## Observability

The backend traces the agent with **LangSmith**:
- Each chat produces a `chat_turn` trace with child runs for the LangGraph nodes, the RAG stages (query decomposition, hybrid search, rerank) and each provider attempt in the fallback chain.
- Every trace is tagged with the `route` (Q&A or action), the `provider` and `model` that answered, the semantic `cache` hit or miss, and `age_blocked` (whether the 21+ rule blocked the request).
- The demo user ID is attached as metadata.
- An anonymizer redacts API keys, JWTs, approval tokens and `Authorization` headers before anything leaves the server. A test checks this.
- Tracing is off unless `LANGSMITH_API_KEY` is set, so local runs and CI need no key.
- Production samples **25%** of chats to stay inside the free plan. Local runs and production send traces to separate LangSmith projects.

## Security

**AI security review (Strix + Claude sub-agents).** The code, a local production-mode stack and the AWS configuration (read-only) were reviewed with:
- the [Strix](https://github.com/usestrix/strix) AI pentesting agent
- five Claude sub-agent review tracks: auth, LLM safety, API/web, deployment and dependencies

The Strix runs that completed reported no exploitable vulnerability. The issues below came from the manual review tracks, and each was reproduced locally. No issue allowed a booking or swap without approval, a bypass of the age or region rules, or a forged approval token.

Fixed, each with a regression test:

- **Provider error leakage:** raw LLM provider errors (which can include request URLs or account details) are replaced with generic labels in API responses and redacted in logs.
- **HTTPS downgrade:** HSTS on every response, and the `Server` header removed.
- **Approval integrity:** approving a proposal now uses the proposal's own player IDs, and mismatched IDs are rejected.
- **Fail-open compliance:** a missing date of birth or an unknown region now blocks paid contests.
- **Quota abuse:** a daily demo budget, app-wide plus per IP, that survives restarts.
- **Hardening:** nginx version hidden, a dead proxy route removed, the end-of-life nginx 1.27 image upgraded, and test tooling removed from the production image.

The full report, including what was not tested and the open Low items, is in [docs/security-report.md](docs/security-report.md).

## Tests

Counts from a run on 2026-12-18:

| suite | command | result |
|---|---|---|
| Backend + evals (pytest) | `make test` | 712 passed, 1 skipped |
| Frontend (vitest) | `cd frontend && npm test` | 85 passed (18 files) |
| Offline eval gate | `make ci-eval` | no regression against baseline |

`make lint` (ruff) and `make typecheck` (mypy) are clean. CI (`.github/workflows/ci.yml`) runs three jobs on every pull request:
- `python`: ruff, mypy and pytest
- `frontend`: build and vitest
- `eval-offline`

Live evals never run in CI.

## Run locally

```bash
docker compose up --wait        # http://localhost:8080, demo mode, no .env needed
docker compose down
```

To turn on the LLMs, put `GOOGLE_API_KEY`, `GROQ_API_KEY` and/or `NVIDIA_API_KEY` in a root `.env`. All settings are listed in [backend/.env.example](backend/.env.example). Without keys the app still runs in degraded mode. To keep vectors in Qdrant instead of in memory, run `VECTOR_STORE=qdrant docker compose --profile qdrant up --wait`.

Without Docker:

```bash
uv venv --python 3.12 .venv
uv pip install --python .venv/bin/python -r backend/requirements-dev.txt
cp backend/.env.example .env      # optional: add provider keys
.venv/bin/uvicorn backend.main:app --reload --port 8000
cd frontend && npm install && npm run dev    # http://localhost:5173, proxies /api to :8000
```

Swagger UI is at http://127.0.0.1:8000/docs (dev only). The committed OpenAPI spec is [docs/openapi.json](docs/openapi.json).

## Deploy

The live site runs on two EC2 instances in ap-southeast-2. Docker and systemd run the containers, and first-boot user-data scripts set the instances up. Setup, updates, logs, costs and teardown are in [deploy/README.md](deploy/README.md).

Release images are published to GitHub Container Registry on every `v*` tag:
- `ghcr.io/vaibhav-barman/twelfthman-backend`
- `ghcr.io/vaibhav-barman/twelfthman-frontend`

## Tech stack

- **Backend:** Python 3.12, FastAPI, LangGraph / LangChain, Pydantic, slowapi, PyJWT
- **LLMs:** Gemini 3.5 Flash-Lite, Groq and NVIDIA NIM
- **Retrieval:** Qdrant or in-memory vectors, fastembed (`bge-small-en-v1.5`), BM25, RRF
- **Frontend:** React 18, Vite, Tailwind, TypeScript, an installable PWA
- **Observability and evals:** LangSmith, a custom eval runner and an LLM-as-a-judge
- **Infrastructure:** Docker, nginx, Caddy (Let's Encrypt), AWS EC2, SSM Parameter Store and Session Manager, GitHub Actions, GHCR

## License

[MIT](LICENSE)
