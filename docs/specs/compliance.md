# WS4 Compliance by design

TwelfthMan is decision support only. It never takes payments, places entries or submits lineups itself. Contests, wallet, entries and lineup writes live behind an `OperatorAdapter` (a mock here). Every write needs explicit human approval; the HITL interrupt stays. All data, regions and help links are synthetic placeholders, not legal advice. `backend/policies/*.md` is the source of truth for rules.

## Shared contract (task 4.0)

Settings (`backend/config.py`, documented in `backend/.env.example`):

| Setting | Env | Default |
|---|---|---|
| `data_provider: Literal["synthetic"]` | `DATA_PROVIDER` | `synthetic` |
| `operator_adapter: Literal["mock"]` | `OPERATOR_ADAPTER` | `mock` |
| `approval_token_ttl_seconds: int` (>=1) | `APPROVAL_TOKEN_TTL_SECONDS` | `300` |
| `compliance_config_file` (property) | n/a | `backend/compliance.json` |

Schemas (`backend/models.py`, mirrored in `frontend/src/types.ts`): `ApprovalToken`, `OperatorReceipt`, `RegionRule`, `HelpLink`, `ResponsibleGamingInfo`, `ComplianceConfigResponse`; `UserProfile.date_of_birth` and computed `age` (None without DOB; serialized); `BookingErrorCode.UNDERAGE` and `REGION_NOT_ALLOWED` (`STATE_RESTRICTED` remains the denylist code).

`backend/compliance.json` keys: `_note`, `mode` (`denylist`|`allowlist`), `default_min_age`, `regions` (code to `{name, min_age, paid_contests_allowed, notes}`; the `code` field of `RegionRule` is the map key), `denylist`, `allowlist`, `responsible_gaming`, `disclaimer`. Denylist is WA, ID, MT, NV, ON (exactly the old `RESTRICTED_STATES`); MA is 21+; BC and NS are 19+; other listed regions 18+. The demo user has DOB 1999-03-15.

## 4.1 Data layer

Goals: decouple the engine from `mock_data.json`. Non-goals: a real database; behaviour change.

Design: `backend/data/repository.py` holds three `typing.Protocol`s (runtime-checkable):
- `MatchDataRepository`: `get_match() -> MatchInfo`, `get_players() -> list[Player]`, `get_player(player_id) -> Player | None`, `update_player_status(player_id, status) -> Player`.
- `UserRepository`: `get_user(user_id) -> UserProfile | None`, `save_user(user) -> None`.
- `RosterRepository`: `get_saved_roster_ids(user_id) -> list[str]`, `set_saved_roster_ids(user_id, ids) -> None`, `get_captain(user_id) -> tuple[str | None, str | None]`, `set_captain(user_id, captain_id, vice_captain_id) -> None`.

`backend/data/synthetic.py`: `SyntheticJsonRepository` implements all three from `mock_data.json` (path from settings) and has `reset()` restoring the file state. `FantasyEngine.__init__(..., repository=None)` defaults to it; `reset_state()` delegates to `reset()`. Exact method set may be adjusted by 4.1 to match what the engine needs, provided the three protocol names hold.

Tests (`test_repository_contract.py`): parametrized over implementations: get/update player status, status persists, save/get user, roster set/get round trip, captain round trip, `reset()` restores; unknown ids return None. All existing tests pass unchanged.

## 4.2 Operator adapter

Goals: the app cannot write without human approval. Non-goals: real operator integration.

Design:
- `backend/operator/adapter.py`: `OperatorAdapter` Protocol: `list_contests()`, `get_wallet(user_id)`, `list_entries(user_id)`, `place_entry(user_id, contest_id, *, approval) -> OperatorReceipt`, `submit_lineup_change(user_id, out_id, in_id, *, approval) -> OperatorReceipt`, `set_captain(user_id, captain_id, vice_captain_id, *, approval) -> OperatorReceipt`, `reset()`.
- `backend/operator/mock.py`: `MockOperator` owns contests, wallet, entries and lineup writes moved out of the engine. Each write calls `verify_approval` first.
- `backend/approvals.py`: `mint_approval(action, user_id, proposal_id) -> ApprovalToken` is an HMAC over a per-process random secret, TTL from settings, single use. `verify_approval(token, action, user_id, proposal_id)` raises `ApprovalError` when invalid, expired, reused, or for the wrong action, user or proposal.
- Flow in `main.py` for approve-swap and confirm-booking: engine re-check (all constraint and eligibility math stays in Python), then `mint_approval`, then the adapter call with the token, then the engine updates its view.
- Graph nodes keep `ReadOnlyEngineView` / `ProposalStagingView` / `BookingStagingView`; none exposes the adapter's write methods or `mint_approval`.
- UI copy: "Sent to your operator for confirmation" and "entry recorded by operator (mock)".

Tests (`test_operator_adapter.py`, `test_router.py`): write without a token raises; tampered, expired, reused, wrong action/user/proposal tokens raise `ApprovalError`; source scan proves `mint_approval` is called only from `backend/main.py` (extends `test_only_the_api_layer_calls_confirm_booking`); existing booking and swap lifecycle tests stay green; `reset()` restores state.

## 4.3 Compliance gates

Goals: region and age rules come from config, not code. Non-goals: real geolocation or KYC.

Design: `backend/compliance.py` loads `compliance.json` (cached, with a reload helper) and exposes `check_region(region_code)` and `check_age(age, region_code)`, returning a small result carrying allowed flag, `BookingErrorCode` and message. Denylist mode blocks listed regions (`STATE_RESTRICTED`); allowlist mode blocks unlisted regions (`REGION_NOT_ALLOWED`); regions with `paid_contests_allowed=false` block paid entries. Age uses the region `min_age`, else `default_min_age`; unknown age (no DOB) is not blocked here, so existing users keep today's outcomes; underage returns `UNDERAGE`. `check_booking_eligibility` uses these instead of `RESTRICTED_STATES` (WA, ID, MT, NV, ON stay restricted). `GET /api/v1/compliance/config` returns `ComplianceConfigResponse`.

Tests (`test_compliance.py`): denylist blocks; allowlist blocks unlisted; underage blocked in a 21+ region (MA) and allowed in an 18+ region (TX); free contests unaffected; endpoint shape; existing booking tests unchanged.

## 4.4 UI

Goals: make the advice-only stance visible. Non-goals: real age verification (backend still enforces).

Design: `ComplianceFooter` renders the disclaimer ("Advice only — not affiliated with any fantasy sports operator"), responsible-gaming helpline and links, and age notice, all from `/compliance/config` (`api.ts` adds the fetch). `AgeGate` is a modal that blocks until the user self-attests, storing the attestation in `localStorage`. Both mount on the landing page and `App`.

Tests (Vitest): disclaimer and links render from a config fixture; gate blocks until attested and persists; gate is skipped once stored.
