# TwelfthMan security report

Date: 2026-12-18. Branch: `security-hardening`. Testing was authorized by the owner of the
repository, the AWS account and the live site. No keys, account numbers or resource IDs
appear in this report; AWS resources are named by role.

## Summary

| Severity | Found | Fixed in this branch | Accepted / documented |
|---|---|---|---|
| Critical | 0 | 0 | 0 |
| High | 0 | 0 | 0 |
| Medium | 3 | 2 | 1 (shared demo identities, by design; quota abuse mitigated by a daily chat budget) |
| Low | 17 | 7 | 10 |

No finding let an attacker book, swap or move money without the human approval click, get
around the age or region rules, forge or replay an approval token, or act on another demo
user's proposals. The two Strix runs that completed found no exploitable vulnerability; the
findings below come from the five manual review tracks and were each reproduced locally.

## Scope and method

1. **Strix white-box scan of the code** (`strix -n -t ./`, Gemini free tier as the Strix model).
2. **Strix against the local Docker Compose stack plus the source**, with the stack in
   `APP_ENV=prod`, no provider keys (degraded mode) and tracing off.
3. **Five manual review tracks**, each with proofs of concept run locally through FastAPI's
   TestClient and deterministic fake models (no real LLM calls):
   auth and sessions; agent and LLM safety (prompt injection, HITL, approval tokens, age
   and region rules, cache and memory isolation, prompt and key leakage); API and web
   (validation, IDOR, CORS, CSP and headers, SSE, error leakage, XSS through model output);
   deployment and AWS (read-only: security groups, IAM roles, IMDS, EBS, Caddy, Docker
   images, deploy scripts, git history); dependencies (`pip-audit`, `npm audit`).
4. **Proxy-header check**: a local Caddy container in front of the stack, as in production,
   to see whether a spoofed `X-Forwarded-For` gets past the login rate limit.

## Findings

| ID | Severity | What an attacker could do | Fix | Test | Status |
|---|---|---|---|---|---|
| SEC-01 | Medium | Read raw provider error text in `rag_trace.fallbacks_tried` on `/chat` and the SSE `final` event. Some SDK errors carry request URLs (with `?key=`), quota or account details. Proven with a fake provider error that contained a fake key; whether a real provider message includes the key was not tested. | Clients get only the exception type and a category (`rate limited (429)`, `timeout`, ...). Full text stays in server logs, with keys, JWTs, approval tokens and Authorization headers masked by `backend/redaction.py`. | `test_sec01_fallback_error_is_classified_not_raw_provider_text`, `test_sec01_chat_response_does_not_echo_provider_error_text`, `test_sec01_redact_secrets_masks_common_key_shapes` | Fixed |
| SEC-02 | Low (fixed as a human-approval integrity issue) | Approve a pending swap by its `proposal_id` but send different player ids; the handler checked ownership of the id and then applied the body's players. Own account only; every constraint was still re-checked. | With a `proposal_id`, the handler applies the pending proposal's players; mismatching ids get 409 `PROPOSAL_MISMATCH`. | `test_sec02_approve_swap_rejects_player_ids_that_differ_from_the_proposal`, `test_sec02_approve_swap_with_matching_ids_still_works` | Fixed |
| SEC-03 | Medium | Downgrade a first visit to plain HTTP (SSL strip): HTML and static responses had no `Strict-Transport-Security`; only proxied API responses had it. | Caddyfile in `deploy/frontend-setup.sh` sets HSTS (one year, include subdomains) on every response and drops the `Server` header. | `test_sec03_caddyfile_sets_hsts_for_the_whole_site` | Fixed in repo; live after a frontend redeploy (needs owner approval) |
| SEC-04 | Medium | `/auth/demo-login` gives anyone a token for one of two shared demo users with no password, so visitors can see each other's chats, approve or cancel each other's proposals, run `/simulate-toss`, and use up the shared per-user rate limit and the free AI quota. `/reset` and admin login are blocked in prod. | Shared demo users kept by owner decision. Mitigation: a daily chat budget for the whole app (150) and per client IP (25), UTC day. When reached, chat answers "Demo limit reached for today ... try again tomorrow" and calls no LLM. Counts persist across the hourly restart in a file (IPs stored as salted hashes). | `test_sec04_app_wide_daily_chat_cap_returns_friendly_message`, `test_sec04_per_ip_daily_cap`, `test_sec04_stream_endpoint_is_capped_too`, `test_sec04_budget_survives_restart_and_resets_next_day`, `test_sec04_prod_deploy_persists_the_demo_budget_across_hourly_restarts` | Accepted by design; quota abuse mitigated (live after a backend redeploy) |
| SEC-05 | Low | Bypass the IP-keyed login rate limit (10/min) with a spoofed `X-Forwarded-For`, because the backend trusts proxy headers from any peer (`FORWARDED_ALLOW_IPS=*`). Reproduced against nginx directly (13/13 succeeded). Through Caddy the limit holds (10 then 429), and in prod only Caddy is published and the backend accepts traffic only from the frontend's security group. | Optional: trust only the frontend's private address. | manual check | Mitigated by deployment |
| SEC-06 | Low | None (fails safe): prod has no `WEBHOOK_SECRET`, so `/api/v1/webhooks/toss` returns 503; only `/simulate-toss` works. | Documented here; add the secret to Parameter Store if the real webhook is wanted. | existing tests | Documented |
| SEC-07 | Low (fixed: booking is the core feature) | The age and region checks passed when data was missing: a profile without a date of birth passed the age check, and an empty or unlisted region passed in denylist mode. Latent: both demo users have a date of birth. | Paid contests fail closed: no date of birth gives `AGE_UNVERIFIED`; an empty region, or (denylist mode) one with no rule, gives `REGION_UNKNOWN`. Checked at proposal and again at confirm. Free contests unchanged. | `test_sec07_compliance_blocks_unknown_age_and_region_for_paid_entries`, `test_sec07_profile_without_dob_or_region_cannot_book_a_paid_contest`, `test_no_dob_is_blocked_for_paid_contests` | Fixed |
| SEC-08 | Low | `/api/v1/health/llm` is public and shows provider names and model ids; `/openapi.json` is open in prod (nginx does not route it). | Require auth or trim the health response; `openapi_url=None` in prod. | none | Open |
| SEC-09 | Low | Any logged-in user reads app-wide token, cost and latency totals at `/api/v1/metrics`. No per-user data. | Admin-only (the dashboard StatsPanel uses it today). | none | Open |
| SEC-10 | Low (suspected) | `/simulate-toss` flips a player's status for everyone; if both demo users held the same player, one could mark the other's player injured. | Per-user or admin-only in prod. | none | Open |
| SEC-11 | Low | The nginx SSE location drops Referrer-Policy, X-Frame-Options and Permissions-Policy. Low impact for an event stream. | Repeat the headers in that location. | none | Open |
| SEC-12 | Low | Container hardening: the frontend nginx container runs as root; no `--cap-drop`, `--read-only` or `no-new-privileges` on any container. | `nginx-unprivileged` and docker run hardening flags. | none | Open |
| SEC-13 | Low | Supply chain: images pinned by tag, not digest; `requirements.txt` has ranges and no lock; servers build the tip of `main` as root on update. | Digest pins, a hashed lock file, branch protection on `main`, deploy from tags. | none | Open |
| SEC-14 | Low | Toss webhook signatures cover the body only, so a captured signed request can be replayed (the event is idempotent). | Sign a timestamp and enforce a short window. | none | Open |
| SEC-15 | Low | JWTs have no audience and the subject is not checked against known users; login limits are in memory and reset on restart. | Add `aud`, check `sub`. | none | Open |
| SEC-16 | Low | No request body size limit or per-user concurrent SSE cap in the app (nginx's 1 MB default and the 20/min chat limit bound it in prod). | App-level limits. | none | Open |
| SEC-17 | Low | Backend allows all egress and both instances have public IPs (needed for model APIs; makes exfiltration easier after a compromise). | Restrict egress to 443/53 or use NAT. | none | Open |
| SEC-18 | Low | nginx showed its version in responses and error pages. | `server_tokens off`. | `test_low_nginx_hides_version_and_has_no_dead_webhook_proxy` | Fixed |
| SEC-19 | Low | nginx proxied `/webhooks/` to a backend route that does not exist (dead config). | Removed. | same as SEC-18 | Fixed |
| SEC-20 | Low | The internet-facing frontend image used `nginx:1.27-alpine`, a branch that no longer gets fixes. | `nginx:1.28-alpine`. | `test_low_frontend_runtime_image_is_not_the_eol_nginx_1_27_branch` | Fixed |
| SEC-21 | Low | `pytest` was a runtime dependency, so it shipped in the backend image. | Moved to `requirements-dev.txt`. | `test_low_pytest_is_a_dev_dependency_not_baked_into_the_backend_image` | Fixed |
| SEC-22 | Low (local only) | `backend/config.py` loads `.env` into the environment, so with `LANGSMITH_TRACING` set there, every local `pytest` run sent test traces to LangSmith. Fake models and fake keys only. | Root `conftest.py` forces tracing off for tests; the app now decides tracing in `backend/observability.py`. | `test_tracing_stays_off_without_a_key_even_if_tracing_flag_is_true` | Fixed |

### Strix runs

| Run | Target | Result |
|---|---|---|
| 1 | Code, deep mode | Stopped on the Gemini free-tier tokens-per-minute limit (two scans shared the key); no findings recorded |
| 1, retry | Code, standard mode, run alone | Completed: 0 vulnerabilities. Ruled out JWT/IDOR, approval-token replay or forgery, prompt injection to booking or swap, compliance bypass, CORS/CSP and SSE abuse. It also ruled out provider error leakage, which the manual review then reproduced (SEC-01): a Strix miss |
| 2 | Local stack (`APP_ENV=prod`) plus source, standard mode | Completed: 0 vulnerabilities. Ruled out admin-route access, cross-user proposal actions, the Massachusetts 21+ bypass, and header/CORS gaps (it tested over plain HTTP, so it did not see the missing HSTS on HTML) |
| Retest | Local stack rebuilt from the fixed code, quick mode | Confirmed SEC-02 (409 `PROPOSAL_MISMATCH`, roster unchanged) and SEC-18 (no nginx version), then stopped on the free-tier limit. SEC-01 cannot show on a stack with no provider keys and SEC-03 lives in the production Caddyfile, so both rest on their tests |

### Dependencies

`npm audit --omit=dev`: 0 advisories. The 7 in the full audit (vitest, tinypool, glob,
minimatch, workbox-build) are test or build tools that never reach users. `pip-audit`
reports 19 advisories in 7 packages (langgraph, langgraph-checkpoint, langgraph-sdk,
langchain-core, langchain-nvidia-ai-endpoints, orjson, pytest); none is reachable here: the
app uses an in-memory checkpointer, no cache backend, no OpenAI provider, no image input,
and never imports `langgraph_sdk` or `orjson`. The `<1.0` caps on langgraph and
langchain-core block every available fix, so lifting them is a separate upgrade.

### Checked and sound

- JWT: `alg=none`, a wrong secret, an expired token and a missing issuer are rejected;
  HS256 is pinned; prod refuses to start without `JWT_SECRET` and refuses `CORS_ORIGINS=*`.
- Identity comes only from the token; a `user_id` in a body or query is ignored. Approve,
  confirm and cancel on another user's proposal return 403.
- Prompt injection: a fake model that obeys "book it, no approval needed" staged a proposal
  but changed no wallet, entry or roster. Graph nodes only get read-only or staging views;
  only the approve and confirm handlers mint approval tokens.
- Approval tokens: HMAC over action, user, proposal, expiry and nonce; constant-time
  compare; single use under a lock; per-process random key; TTL enforced.
- Age and region rules run in Python at proposal time and again at confirm time. Maya
  (Massachusetts, 20) cannot enter a paid contest. The configured default minimum age is
  18, with 21 in Massachusetts and 19 in BC and Nova Scotia (confirmed as intended).
- The semantic cache is per user and per roster version and never serves action answers;
  conversation memory is keyed by the token's user.
- Model output renders as plain React text (no `innerHTML`, no markdown library).
- AWS (read-only): the frontend accepts only 80/443; the backend accepts only its port from
  the frontend's security group; no SSH and no key pairs (Session Manager only); IMDSv2
  required with hop limit 1 on both instances; EBS encrypted; the backend role can read only
  `/twelfthman/prod/*`; the frontend role is explicitly denied `/twelfthman/*`.
- The backend image runs as a non-root user and contains no `.env` or keys. Git history
  (all refs) has no keys; the only secret-looking values are fake test fixtures.

## LangSmith tracing (added in this branch)

Off unless `LANGSMITH_TRACING=true` and `LANGSMITH_API_KEY` are both set. Inputs, outputs,
errors and metadata pass through `backend/redaction.py` before upload, so provider keys,
JWTs, approval tokens and Authorization headers are masked
(`test_traces_redact_keys_jwts_approval_tokens_and_authorization`). In prod the key comes
from Parameter Store with the other SecureStrings and only the backend role can read it;
traces are sampled at 25% to stay inside the free plan's 5,000 traces a month.

## Not tested

- **The live site.** The Strix quick scan of https://13-239-128-62.sslip.io was not run;
  it is waiting for the owner's go-ahead. The live findings above come from reading the
  deploy scripts and from read-only AWS calls.
- **Real LLM providers.** Prompt injection and the age rule were tested with deterministic
  fake models and with the stack in degraded mode, not against Gemini, Groq or NVIDIA NIM.
- **Strix deep mode.** The deep code scan stopped on the free-tier tokens-per-minute limit;
  the retry ran in standard mode. The fix retest also stopped early (see "Strix runs").
- Denial of service, load and brute force (out of scope by rule), Qdrant mode, the PWA
  offline cache, and AWS account-wide settings beyond the two instances, their security
  groups and roles.
