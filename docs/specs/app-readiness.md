# WS5 App and website readiness

Turns the demo into something that can be put in front of users: per-user auth, abuse limits, hardened HTTP, a typed API contract, a mobile layout and an installable PWA. All users, tokens and data stay synthetic. Everything runs locally with no external services.

## Shared contract (task 5.0)

### New dependencies

| Package | Kind | Pinned | Why |
|---|---|---|---|
| `pyjwt` | runtime | `>=2.9.0,<3.0.0` (installed 2.15.1) | Sign and verify demo JWTs (HS256). |
| `slowapi` | runtime | `>=0.1.9,<1.0.0` (installed 0.1.10) | Per-user rate limits, as specified in the brief. |
| `vite-plugin-pwa` | frontend dev | `^2.0.0` (installed 2.0.0, needs Node >= 20.19) | Manifest and service worker generation (task 5.6). Not wired in 5.0. |
| `openapi-typescript` | frontend dev | `^7.13.0` | Generate TS types from `docs/openapi.json` so `types.ts` stops being hand-synced. `npm run gen:types` writes `src/api.generated.ts`. |

### Settings (`backend/config.py`, documented in `backend/.env.example`)

| Setting | Env | Default and notes |
|---|---|---|
| `app_env: Literal["dev","test","prod"]` | `APP_ENV` | `dev` |
| `jwt_secret: SecretStr \| None` | `JWT_SECRET` | `None`; required in prod |
| `jwt_algorithm: Literal["HS256"]` | `JWT_ALGORITHM` | `HS256` |
| `jwt_ttl_minutes: int` | `JWT_TTL_MINUTES` | `60`, >= 1 |
| `webhook_secret: SecretStr \| None` | `WEBHOOK_SECRET` | `None` |
| `rate_limit_enabled: bool` | `RATE_LIMIT_ENABLED` | `True` |
| `rate_limit_chat` | `RATE_LIMIT_CHAT` | `20/minute` (chat and chat stream) |
| `rate_limit_login` | `RATE_LIMIT_LOGIN` | `10/minute` |
| `rate_limit_default` | `RATE_LIMIT_DEFAULT` | `120/minute` |
| `demo_admin_login_enabled: bool \| None` | `DEMO_ADMIN_LOGIN_ENABLED` | `None` |

Helpers on `Settings`:
- `is_prod` (property).
- `resolved_jwt_secret() -> str`: the configured secret; prod without one raises `RuntimeError`; dev and test return a process-stable ephemeral random secret (generated once at import) and log a warning.
- `effective_webhook_secret() -> str | None`: stripped secret, `None` when unset or blank.
- `demo_admin_login_allowed` (property): the explicit `demo_admin_login_enabled` when set, else True in dev and test and False in prod. Code must read this property, not the raw field.
- A model validator refuses `APP_ENV=prod` with `*` in `CORS_ORIGINS`. `cors_origin_list` is unchanged.

Tests build `Settings(_env_file=None, ...)` and clear the env vars with `monkeypatch`, so a real `.env` is never read.

### Error and id conventions used by all tasks

- Error body everywhere: `ErrorResponse {detail: str, code?: str}` (added to `models.py` by 5.4; 5.1 and 5.2 may add it earlier and 5.4 reuses it).
- Id patterns (from `mock_data.json` and engine generators):
  - player: `^[a-z]{3}_[a-z]{2,4}_\d{1,2}$` (`ind_wk_1`, `aus_bowl_3`; matches all 24 ids)
  - contest: `^ct_[a-z0-9_]{1,32}$` (`ct_h2h_10`, `ct_free_practice`)
  - proposal: `^(prop|book)_[0-9a-f]{8}$` (`prop_xxxxxxxx` swap, `book_xxxxxxxx` booking)
  - user: `^usr_\d{3,6}$`
  - session: existing `^[A-Za-z0-9_-]{8,64}$`
- Task ownership of shared files: 5.1 owns `auth.py` and the auth parts of `main.py`; 5.2 owns `rate_limit.py`; 5.3 owns middleware in `main.py`; 5.4 owns route metadata. They run sequentially in `main.py` (5.1, then 5.2, 5.3, 5.4).

## 5.1 Auth

Goals: every state-changing or user-scoped call is tied to a verified user. Non-goals: passwords, registration, refresh tokens, a user database, real identity.

Design:
- `backend/auth.py`:
  - `create_access_token(user_id, role) -> TokenResponse`
  - `decode_token(token) -> TokenClaims`
  - dependencies `current_user` (returns `AuthUser {user_id, role}`) and `require_admin`.
- Claims: `sub` (user id), `role` (`user` | `admin`), `iat`, `exp` (now + `jwt_ttl_minutes`), `iss="twelfthman"`. HS256 with `resolved_jwt_secret()`. Decode requires `exp`, `iat`, `sub` and checks `iss`; `ExpiredSignatureError` and `InvalidTokenError` both map to 401.
- `current_user` reads `Authorization: Bearer <token>` (`HTTPBearer(auto_error=False)`). Missing, malformed, invalid or expired gives 401 with `WWW-Authenticate: Bearer`. `require_admin` gives 403 for role `user`.
- `POST /api/v1/auth/demo-login` body `{user_id: "usr_901" | "usr_902", role?: "user" | "admin"}` (default role `user`). Returns `TokenResponse {access_token, token_type: "bearer", expires_at (ISO UTC), user_id, role}`. `role=admin` gives 403 unless `demo_admin_login_allowed`. Unknown user gives 422.
- `user_id` comes from the token only. Decision: request models **keep** `user_id` as an optional field that is ignored for one release (so older clients and tests do not break), and the OpenAPI marks it `deprecated`. Query `user_id` parameters are ignored the same way. The next release removes them.
- Per-user state: second demo user `usr_902`, a 20 year old Massachusetts resident (DOB gives age 20, region MA is 21+), to demo the age gate (`UNDERAGE`). `usr_901` stays as is. All engine reads and writes go through the WS4 repositories (`UserRepository`, `RosterRepository`) and operator adapter keyed by `user_id`; no engine method may fall back to a default user. `usr_902` gets its own saved roster and wallet in `mock_data.json` (or the synthetic repository seed). Pending proposals are stored per user. `reset` restores both users.
- Ownership: approving a swap or confirming or cancelling a booking looks up the pending proposal for the token user. A `proposal_id` that belongs to another user is not visible, so it returns 404 `PROPOSAL_NOT_FOUND`; if the proposal exists but is owned by someone else the response is 403. Pick 404 for "nothing pending for you" and 403 only when the id exists under another user. Tests assert both users cannot act on each other's proposals.
- `/webhooks/toss` requires header `X-TwelfthMan-Signature: sha256=<hex>`, the HMAC-SHA256 of the raw request body keyed by `WEBHOOK_SECRET`, compared with `hmac.compare_digest`. Bad or missing signature gives 401. No secret in dev/test: accepted unsigned with a warning log. No secret in prod: 503 (webhook disabled). The route reads the raw body before JSON parsing.
- `/simulate-toss`, `/state`, `/contests`, `/approve-swap`, `/confirm-booking`, `/cancel-booking`, `/chat`, `/chat/stream`, `/metrics`: auth required. `/reset`: admin, or any authenticated user when `demo_admin_login_allowed` is true (dev/test demo mode, because the UI has no admin login), otherwise 403. Public: `GET /health`, `GET /api/v1/health/llm`, `GET /api/v1/compliance/config`, `POST /api/v1/auth/demo-login`, and the static SPA.
- Effect of a toss event: it still mutates shared match data (player status) but only evaluates and stages proposals for the calling user (webhook: for all users with an affected saved roster, each stored under its owner).

Interfaces: `TokenResponse`, `TokenClaims`, `AuthUser`, `DemoLoginRequest` in `models.py`; `auth.py` as above.

Tests (`test_auth.py`; existing API tests are updated to log in via a helper fixture): no token 401 with `WWW-Authenticate`; garbage token 401; expired token 401 (issue with negative TTL via monkeypatch); wrong issuer 401; wrong role on `/reset` 403; admin login blocked in prod config 403; demo-login unknown user 422; user A cannot approve or confirm user B's proposal; `user_id` in body or query is ignored; bad, missing and valid webhook signature (401, 401, 200); unsigned webhook accepted in dev and 503 in prod; public routes need no token.

## 5.2 Rate limits and validation

Goals: stop one user exhausting LLM quota; reject oversized input early. Non-goals: distributed limiting (in-memory storage only), IP allowlists.

Design:
- `backend/rate_limit.py` builds the `Limiter(key_func=..., headers_enabled=True, enabled=settings.rate_limit_enabled, default_limits=[rate_limit_default])` and exposes `limiter`, `rate_limit_key(request)`, `install_rate_limit(app)` and the 429 handler.
- `rate_limit_key` is synchronous and reads only headers: if the Authorization header holds a decodable bearer token, key `user:<sub>`; otherwise `ip:<remote address>`. It never raises (a bad token falls back to the IP). Signature validity is not enforced for keying; auth does that separately.
- Setup: `app.state.limiter = limiter`, `app.add_exception_handler(RateLimitExceeded, handler)`, plus `SlowAPIMiddleware` for the default limit.
- Implementation note: `SlowAPIMiddleware` cannot resolve handlers behind `include_router` in the installed FastAPI, and SlowAPI's decorator turns the async-generator SSE endpoint into a plain function. So the default limit is a router-level dependency (one shared `default` bucket per user, skipping chat, login and the health probe), the SSE endpoint is gated by a dependency sharing the `chat` scope, and `/chat` and login use the decorator. Each app builds its own `Limiter`.
- Per-route: `@api.post(...)` above `@limiter.limit(settings.rate_limit_chat)`. The decorated function must declare a `request: Request` parameter or SlowAPI raises at decoration time. Chat and chat stream use `rate_limit_chat`, login uses `rate_limit_login`, everything else the default. Health is exempt.
- 429 response: JSON `ErrorResponse {detail: "Rate limit exceeded: 20 per 1 minute", code: "RATE_LIMITED"}` with `Retry-After` in seconds (integer) and the `X-RateLimit-*` headers.
- Validation (`models.py`): every request model gets `Field` bounds and the patterns from the shared contract above. `ChatRequest.message` stays 1..1500. `ApproveSwapRequest`, booking requests, `SimulateTossRequest` and the toss webhook body bound `player_id`, `contest_id`, `proposal_id`, `status` (enum), `reason` (max 200). Extra unknown fields stay ignored. Oversized or malformed input gives 422.
- Tests keep the limiter off by default via `RATE_LIMIT_ENABLED=false` in the test fixtures, except in `test_rate_limit.py`, which builds an app with small limits and resets the limiter between tests.

Tests (`test_rate_limit.py`): 21st chat call in a minute gives 429 with `Retry-After`; limits are per user (user B unaffected); anonymous falls back to IP; login limit applies; default limit applies to `/state`; disabled limiter never 429s; 429 body matches `ErrorResponse`; oversized message, id with bad pattern and over-long `reason` give 422.

## 5.3 CORS and security headers

Goals: browsers only talk to the API from known origins; baseline hardening headers. Non-goals: TLS termination, cookies.

Design:
- `CORSMiddleware` with `allow_origins=cors_origin_list`, `allow_methods=["GET","POST","OPTIONS"]`, `allow_headers=["Authorization","Content-Type","X-TwelfthMan-Signature"]`, `allow_credentials=False` (bearer tokens, no cookies), `expose_headers=["Retry-After","X-RateLimit-Limit","X-RateLimit-Remaining"]`, `max_age=600`.
- Startup fails on `*` in prod: the `Settings` validator (5.0) raises, and `create_app` also asserts it so an injected settings object cannot bypass it.
- A security headers middleware adds to every response: `X-Content-Type-Options: nosniff`, `Referrer-Policy: strict-origin-when-cross-origin`, `X-Frame-Options: DENY`, `Permissions-Policy: camera=(), microphone=(), geolocation=()`, and a CSP:
  `default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; font-src 'self' data:; connect-src 'self'; manifest-src 'self'; worker-src 'self'; frame-ancestors 'none'; base-uri 'self'; form-action 'self'; object-src 'none'`.
  `style-src 'unsafe-inline'` is needed for React inline style attributes; scripts are never inline (Vite emits external modules). In dev the CSP is skipped for paths served by the Vite dev server (it is a separate process), so the middleware only affects FastAPI. If the web font host differs, add it to `font-src` and `style-src` and document it here. Do not set `Strict-Transport-Security` (the demo serves plain HTTP locally).
- Existing `/docs` and `/redoc` pages load assets from a CDN. Keep them under a relaxed CSP only when `app_env != "prod"`, or disable them in prod.

Tests (`test_security.py`): allowed origin gets `Access-Control-Allow-Origin`; disallowed origin gets none; preflight with a disallowed method or header is rejected; all security headers present on API, health and SPA responses; `create_app` with prod and `*` raises.

## 5.4 OpenAPI

Goals: the API is self-describing and the frontend types are generated, not hand-synced. Non-goals: versioned API, public docs hosting.

Design:
- Every route has `tags` (`auth`, `state`, `toss`, `roster`, `booking`, `chat`, `admin`, `health`, `compliance`), a stable operation id (via `generate_unique_id_function` returning the function name, or an explicit `operation_id`), a `summary`, and documented 4xx responses (`401`, `403`, `404`, `422`, `429` as applicable) using `ErrorResponse` through a shared `responses` dict. Auth-protected routes declare the Bearer security scheme.
- `Makefile` target `openapi` runs a small script (`python -m backend.openapi_dump`, file owned by 5.4) writing `docs/openapi.json` (sorted keys, indent 2, trailing newline) and `make types` runs `npm --prefix frontend run gen:types`. The dump must not need provider keys or network.
- `src/api.generated.ts` is committed. `types.ts` re-exports or aliases from `components["schemas"]` where the shapes match; hand-written types remain only for SSE event payloads and UI-only shapes. The CLAUDE.md note about hand-syncing is updated by 5.4.
- Because FastAPI emits the schema from the live app, the SPA catch-all route is excluded from the schema (`include_in_schema=False`).

Tests (`test_openapi.py`): every non-excluded route has a tag, an operation id (unique) and the 4xx responses its dependencies imply (auth routes list 401, admin 403, bodies 422, limited 429); `docs/openapi.json` equals the freshly generated schema, and the failure message says to run `make openapi`.

## 5.5 Mobile-first UI

Goals: usable at 375px wide with thumbs. Non-goals: native app, redesign of the desktop layout.

Design (Tailwind, `tm` palette unchanged):
- Below the `md` breakpoint (768px) the dashboard's three panels become a tab bar (Match, Saved XI, Co-Pilot) pinned to the bottom; at `md` and up the existing three-panel layout is unchanged. Active tab is local state.
- The AI Co-Pilot drawer becomes a bottom sheet below `md` (full width, rounded top, drag handle, max height 85dvh) and keeps the side drawer at `md` and up.
- The landing chat widget is full-screen on phones (`inset-0`, `100dvh`) with a visible close button, and the floating bubble at `md` and up.
- Every interactive element has a hit area of at least 44x44px (`min-h-11 min-w-11` or padding), checked on buttons, tabs, chips and icon buttons.
- Safe-area insets: `viewport-fit=cover` is set in `index.html` by 5.6; add `pb-[env(safe-area-inset-bottom)]` style utilities (Tailwind `theme.extend.spacing` entries `safe-top`, `safe-bottom`) for the tab bar, sheet and widget input.
- No horizontal scroll at 375px.

Tests (Vitest, jsdom): layout shell renders tabs and hides inactive panels below `md` and all panels at `md`+ (mock `matchMedia`); snapshot per breakpoint (375, 768, 1280); chat widget gets the full-screen class on phones; tap-target classes present on tabs and buttons. Manual screenshots at 375, 768 and 1280px go in the PR.

## 5.6 PWA

Goals: installable, loads the shell offline. Non-goals: offline data, push notifications, background sync.

Design (`frontend/vite.config.ts` using `VitePWA`):
- `registerType: 'autoUpdate'`.
- Manifest: `name` "TwelfthMan", `short_name` "TwelfthMan", `start_url` "/", `scope` "/", `display: "standalone"`, `theme_color` and `background_color` taken from the `tm` palette in `tailwind.config.js`, `icons`: 192x192 and 512x512 PNG (`purpose: any`) plus a 512x512 `maskable` icon, all in `frontend/public/`.
- Workbox: `globPatterns: ['**/*.{js,css,html,svg,png,ico,woff2}']`, `navigateFallback: '/index.html'`, `navigateFallbackDenylist: [/^\/api/, /^\/health/, /^\/docs/, /^\/openapi\.json/]`, and **no `runtimeCaching` for `/api`**. The service worker only precaches the app shell, so API calls and SSE streams always hit the network.
- `index.html` gets `<meta name="theme-color">`, `viewport-fit=cover`, `apple-touch-icon` and manifest link.
- Install prompt: capture `beforeinstallprompt`, show an "Install app" button (44px tap target) in the dashboard header and landing nav, call `prompt()` on click, hide it after install or dismissal. iOS shows nothing.
- CSP (5.3) already allows `worker-src 'self'` and `manifest-src 'self'`.

Tests: the build emits `manifest.webmanifest` and `sw.js` (a Vitest or script check over `dist`); a unit test over the Workbox config asserts the denylist contains `/api` and there is no runtime caching entry; install-button hook test with a fake `beforeinstallprompt` event. Lighthouse installability is checked manually.

## 5.7 Frontend auth

Goals: the UI works with the authenticated API. Non-goals: persistent login across browser sessions, signup.

Design:
- `src/auth.ts`: `getSession()`, `setSession(token)`, `clearSession()`, `onSessionChange(cb)`; the token and its `expires_at`, `user_id`, `role` are stored in `sessionStorage` under one key (never `localStorage`). An expired stored session counts as no session.
- `api.ts`: `request()` and `streamChat()` attach `Authorization: Bearer <token>` when a session exists; `login(userId)` calls `POST /auth/demo-login`. A 401 response (not from login) calls `clearSession()` and the app returns to the login screen. `DEMO_USER_ID` is replaced by the session user id; `user_id` is no longer sent in bodies or queries.
- Login screen (`src/components/Login.tsx`): two cards, `usr_901` (default demo user) and `usr_902` (Massachusetts, 20, shows the age gate), each a 44px+ button. No admin option in the UI. `main.tsx` shows it when there is no session, for both `/` chat widget actions and `/dashboard`. The landing page remains viewable without login; the chat widget prompts for login on first send.
- Logging out clears the session and returns to login.
- Types for `TokenResponse` come from `api.generated.ts`.

Tests (Vitest): token attached to requests and to the `streamChat` fetch; 401 clears the session and fires the session-change callback; expired stored session is ignored; login stores the session; login screen lists both users and calls `login` on click; `user_id` absent from request bodies.

## Done criteria for WS5

`pytest backend/tests evals/tests`, `npm run build` and `npm test` are green; `make openapi` leaves `docs/openapi.json` unchanged; the evals runner authenticates (5.gate) and the scorecard shows no regression.
