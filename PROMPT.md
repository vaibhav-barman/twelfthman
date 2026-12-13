Build a complete, full-stack, resume-ready prototype of **"{TWELFTHMAN} — Autonomous Fantasy Cricket Match-Day Co-Pilot"** from scratch: a production-style agentic AI system for US/Canada real-money fantasy cricket platforms. It runs locally with zero external database installs. All data and policies are synthetic, and the app shows a "demo only, not legal advice" notice.

## 1. Core Architecture: Dual-Mode Intent Router (LangGraph)
Implement a LangGraph state machine with an explicit Intent Router at the entry node, so ordinary questions never mutate the roster.

**Path A, Read-Only Q&A / Advisory (zero side effects):**
- Triggered by questions about scoring, lock deadlines, state-by-state payout/KYC eligibility, or player advice with no lineup change requested (e.g. "Can I withdraw winnings in Texas?", "What are points for a maiden over?", "Who is a good backup batter under 9.0 credits?").
- Uses the hybrid RAG pipeline or a read-only player-stats lookup and returns a grounded answer with inline citations.
- STRUCTURAL GUARANTEE: Path A's nodes and tools must have no access to `apply_roster_swap` or any staging function. This must be enforced by graph wiring, not just by the prompt.

**Path B, Event-Driven + Human-in-the-Loop Action:**
- Triggered ONLY by (a) a toss webhook marking a player in the saved roster as `INJURED` or `NOT IN PLAYING XI`, or (b) an explicit user request in chat to swap or replace a player.
- Runs deterministic Python constraint checks (100-credit cap, role balance, max 7 per team) and produces a **Pending Swap Proposal Card**. The roster changes only after the user explicitly clicks `Approve Swap`.

**Router details:** classify with a structured Pydantic output (`READ_ONLY_QA | ACTION_PROPOSAL`). If every LLM provider fails, fall back to a keyword heuristic router that defaults to READ_ONLY_QA when uncertain.

## 2. Tech Stack
- **Backend:** Python 3.11+, FastAPI, uvicorn, LangGraph, LangChain, Pydantic v2 (strict structured outputs and tool schemas).
- **Frontend:** React + Vite + Tailwind CSS, a single-page dark sports-analytics theme (`#0B1120` background, `#10B981` emerald, `#F59E0B` gold).
- **Vector store:** in-memory Qdrant (`QdrantClient(":memory:")`) plus `rank_bm25` (`BM25Okapi`).
- **Embeddings:** local `fastembed` (`BAAI/bge-small-en-v1.5`), so there is no API key or Docker dependency for retrieval.

## 3. LLM Provider Strategy: Gemini-first with an ordered fallback chain
Create `backend/llm_factory.py`. Use ONLY these providers (no OpenAI). Model IDs come from `.env` so they can be swapped without code changes:

1. PRIMARY: Gemini "Hydrogen" via `langchain-google-genai` (`GOOGLE_API_KEY`, `GEMINI_PRIMARY_MODEL`)
2. FALLBACK 1: Gemini 3.5 Flash Lite via `langchain-google-genai` (`GEMINI_SECONDARY_MODEL`)
3. FALLBACK 2: Groq via `langchain-groq` (`GROQ_API_KEY`, `GROQ_MODEL`)
4. FALLBACK 3: NVIDIA NIM via `langchain-nvidia-ai-endpoints` (`NVIDIA_API_KEY`, `NVIDIA_MODEL`)

Requirements:
- Build the chain with LangChain `.with_fallbacks()`. Apply `.with_structured_output(...)` to EACH model before chaining, so schema-bound calls fall back correctly.
- Fail over on rate limits (429), 5xx errors, timeouts, empty or blocked responses, and Pydantic validation failures. Use a short per-call timeout and at most 1 retry per provider.
- Skip any provider whose API key is missing, and log which providers are active at startup.
- Record `provider_used` and `fallbacks_tried` for every LLM call, and surface them in `rag_trace`, in the response, and as a small provider chip in the UI.
- Graceful degradation: if ALL providers fail, Path B still returns the deterministic swap proposal with a templated explanation (the engine never needs an LLM), and Path A returns an honest "AI temporarily unavailable" message.
- Add `GET /api/v1/health/llm` listing configured providers and their order.
- Use the fast/cheap models in the chain for query decomposition and reranking, and the same chain for final generation.

## 4. Advanced 4-Stage RAG Pipeline (`backend/rag_pipeline.py`)
Create 4 realistic synthetic policy markdown files in `backend/policies/`:
- `contest_rules.md`: lineup lock, pre-toss swap deadlines, Head-to-Head vs Mega contests, 100-credit cap, max 7 per team
- `us_state_compliance.md`: UIGEA skill-game rules, eligible states (Texas, California, New York, Florida), restricted states (Washington, Idaho, Montana, Nevada), Canadian provinces
- `kyc_and_withdrawals.md`: ID verification tiers, $10 minimum withdrawal, ACH/PayPal timelines, $600+ W-9 threshold
- `fantasy_scoring.md`: T20 batting, bowling, fielding, economy and strike-rate bonuses, captain 2x / vice-captain 1.5x

Stages:
1. **Metadata-rich section chunking:** split by `##` headers and attach `doc_type`, `section_title`, and `jurisdiction` metadata.
2. **Query transformation:** split compound questions into 2-3 targeted sub-queries (e.g. "Does swapping now affect my Head-to-Head entry, and can I withdraw winnings from Texas?").
3. **Hybrid search + RRF:** for every sub-query, run dense search in Qdrant and sparse search with BM25Okapi, then fuse with RRF (`score = 1 / (60 + rank)`).
4. **Rerank + Chain-of-Verification grounding:** reduce the top-8 RRF chunks to the top-3 by LLM relevance scoring (if scoring fails, keep the RRF order). The final prompt must verify every number and state against the chunks, cite `[Source: section_title]` inline, and refuse to guess when a policy is not in the retrieved context.

## 5. Deterministic Fantasy Engine (`backend/fantasy_engine.py`) + `mock_data.json`
The LLM never calculates credits, counts, or constraints.

`mock_data.json` for an upcoming **India vs Australia T20**:
- **User:** `usr_901`, "Aarav", state `TX`, `kyc_verified: true`, wallet $45.00, active contest "Mega Head-to-Head ($10 Entry)".
- **Saved 11-player roster:** 98.5/100.0 credits used (1.5 left), valid role split (1 WK, 4 BAT, 3 AR, 3 BOWL), max 7 from one team.
- **22-player match pool:** `id`, `name`, `team`, `role`, `credits`, `playing_xi_status` (CONFIRMED | BENCHED | INJURED), `recent_form_avg`, `venue_avg`.

Functions:
- `get_roster_state(user_id)`: roster, remaining credits, mode badge, and a flag on any player whose status is not CONFIRMED.
- `compute_best_replacement(user_id, out_player_id)`: same role, `credits <= out.credits + remaining`, team count <= 7, status CONFIRMED, sorted by `(venue_avg + recent_form_avg)` descending.
- `apply_roster_swap(user_id, out_player_id, in_player_id)`: re-validate ALL constraints, then update state. Return a typed error if any check fails.
- Keep state in memory with a clean reset from the pristine JSON.

## 6. FastAPI (`backend/main.py`)
Enable CORS for `http://localhost:5173`. Versioned endpoints under `/api/v1`:
- `GET /state`: user, match info, roster, and any pending proposal
- `POST /webhooks/toss`: the real event entry point (payload: player_id, new status). Triggers Path B.
- `POST /simulate-toss`: flips a star batter in the saved XI to INJURED by calling the same internal handler as the webhook, then returns the Swap Proposal Card
- `POST /approve-swap`: executes the confirmed swap, returns the updated roster and a confirmation message
- `POST /chat`: body `{ "message": "..." }`, returns `{ answer, mode, proposal?, rag_trace: { sub_queries, citations, provider_used } }`
- `POST /reset`: restore the demo state
- `GET /health/llm`: see section 3

## 7. Frontend: 3-Panel Match-Day UI
Clean and screen-recordable.
- **Header:** logo and title ("Autonomous Fantasy Match-Day Co-Pilot"), user pill (`Texas • KYC Verified • $45.00 Wallet`), "⚡ Simulate Toss Update" button, "Reset Demo" button.
- **Left (Match & Toss Center):** countdown (`00:28:14 to Lock`), venue pitch report, live toss status feed.
- **Center (My Saved Fantasy XI):** player cards grouped by role (WK, BAT, AR, BOWL) with credits and team badge, a live credit meter (`1.5 Cr Left`), and a pulsing red alert on a player ruled out at the toss.
- **Right (AI Co-Pilot drawer):**
  - A live mode badge: `Read-Only Q&A Mode` or `Human-in-the-Loop Action Mode`.
  - A One-Tap Swap Proposal Card (OUT → IN, credit impact, venue-avg comparison, "Approve Swap" button).
  - 4 clickable demo chips:
    1. "Does swapping now affect my Head-to-Head entry, and can I withdraw in Texas?"
    2. "What are the fantasy points for a maiden over and captain?"
    3. "Who is a safe backup batter under 9.0 credits?"
    4. "Swap out my injured batter for the top recommended replacement"
  - A collapsible "View Grounding & Router Trace" under each AI message showing intent mode, sub-queries, cited sections, and the provider that answered.
- **Footer:** `{PROJECT_NAME} • Event-Driven Pre-Toss Auto-Swap Agent + Compliance-Grounded Hybrid RAG • Modular REST Microservice`

## 8. Tests
Write pytest tests for:
- the engine constraints (credit cap, role balance, max 7 per team, rejection of invalid swaps)
- the router (every example in the demo chips 1-3 must end in READ_ONLY_QA and leave the roster unchanged, and chip 4 must produce a proposal without applying it)
- the fallback chain, simulating primary failure and verifying the next provider is used

## 9. Deliverables
Complete project structure, `backend/requirements.txt`, `backend/.env.example` (all keys and model IDs above, with comments), `Dockerfile`, all backend modules, the 4 policy files, the full React frontend, and a portfolio-grade `README.md` with a Mermaid architecture diagram (router, both paths, RAG stages, provider fallback chain) and 3-step setup instructions.