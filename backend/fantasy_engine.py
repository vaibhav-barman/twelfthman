"""Deterministic Fantasy Cricket Engine.

All salary-cap arithmetic, role-balance constraints, max-per-team limits,
candidate ranking, roster mutations, contest eligibility, and wallet debits
happen strictly in Python. The LLM NEVER calculates credits, fees, balances,
counts, or constraint validity.
"""

from __future__ import annotations

import re
import threading
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from backend.approvals import ApprovalError  # noqa: F401  (re-exported for callers)
from backend.compliance import ComplianceResult, check_age, check_region, get_compliance
from backend.config import get_settings
from backend.data.synthetic import SyntheticJsonRepository
from backend.models import (
    ApprovalToken,
    AppStateResponse,
    BookingErrorCode,
    BookingProposal,
    BookingResult,
    CaptainCandidate,
    ConstraintCheckSummary,
    Contest,
    ContestEntry,
    ContestType,
    EligibilityCheck,
    MatchInfo,
    Player,
    PlayerRole,
    PlayingXIStatus,
    RosterPlayerView,
    RosterState,
    SwapErrorCode,
    SwapProposal,
    SwapResult,
    TossFeedItem,
    UserProfile,
)
from backend.operator.adapter import OperatorAdapter
from backend.operator.mock import MockOperator

CREDIT_CAP: float = 100.0
SQUAD_SIZE: int = 11
MAX_PER_TEAM: int = 7

ROLE_BOUNDS: dict[PlayerRole, tuple[int, int]] = {
    PlayerRole.WK: (1, 4),
    PlayerRole.BAT: (3, 6),
    PlayerRole.AR: (1, 4),
    PlayerRole.BOWL: (3, 6),
}

ROLE_ORDER: list[PlayerRole] = [
    PlayerRole.WK,
    PlayerRole.BAT,
    PlayerRole.AR,
    PlayerRole.BOWL,
]


# Region and age rules live in backend/compliance.json (see backend/compliance.py).
# Kept as a derived alias of the configured denylist for existing importers.
RESTRICTED_STATES: frozenset[str] = frozenset(get_compliance()._denylist)


@dataclass
class ContestResolution:
    """Which contest(s) a piece of user text points to.

    `candidates` is only filled for MATCHED, best first. A request that names something
    we don't have (NOT_FOUND / UNRECOGNISED) never carries a candidate, so it cannot be
    silently swapped for a different contest.
    """

    status: Literal["MATCHED", "UNSPECIFIED", "NOT_FOUND", "UNRECOGNISED", "AMBIGUOUS"]
    candidates: list[Contest] = field(default_factory=list)
    selector: Literal["cheapest", "biggest", "priciest"] | None = None
    paid_only: bool = False  # "a bet" / "a paid contest": never default to a free one


_WORD_AMOUNTS = {"twenty five": "25", "twenty-five": "25", "fifty": "50", "ten": "10", "five": "5"}

_TYPE_PATTERNS: tuple[tuple[ContestType, str], ...] = (
    (ContestType.HEAD_TO_HEAD, r"head[\s-]*(?:to|2)[\s-]*head|\bh2h\b|\b1\s*v\s*1\b|\b(?:1|one)[\s-]on[\s-](?:1|one)\b"),  # noqa: E501
    (ContestType.MEGA, r"\bmega\b|high[\s-]*roller"),
    (ContestType.SMALL_LEAGUE, r"\bsmall\b|\b(?:5|five)[\s-]*(?:player|person)s?\b"),
    (ContestType.FREE, r"\bfree\b|\bpractice\b"),
)

_SELECTOR_PATTERNS: tuple[tuple[str, str], ...] = (
    ("cheapest", r"\bcheap(?:est)?\b|\blowest\b|\bsmallest (?:fee|entry|stake)\b"),
    ("biggest", r"\bbiggest\b|\blargest\b|\bbig one\b|\btop prize\b"),
    ("priciest", r"\bpriciest\b|\bmost expensive\b|\bhigh stakes\b"),
)

# Words that may surround a booking command without naming a specific contest.
# Anything outside this list might be a contest we don't run, so we ask instead of guessing.
_GENERIC_WORDS: frozenset[str] = frozenset(
    """
    a about add again ahead all also am an and another any anything are as at available entries twice
    aus aussie australia be before best bet book booking can choose contest contests
    could cricket current decent do eligible enter entry fantasy find for game get go
    good great grab hello hey hi i i'd i'm in ind india indian into is it join just
    league let let's lineup lock man match me money my new next nice now of ok okay on
    one open paid pick place play please pls proactive put quick quickly reasonable
    recommend register right safe saved select sign so some something squad stake
    suggest suitable sure t20 t20i take team thank thanks that the then this today
    tonight tonight's today's match's toss twelfthman up us vs wager want wanna
    whatever whichever will with would xi yeah yes you your
    """.split()
)


def _to_view(
    player: Player, *, captain: bool = False, vice_captain: bool = False
) -> RosterPlayerView:
    """Player card. C/VC badges are per user, so the caller says whether they apply."""
    data = player.model_dump(exclude={"composite_score", "is_flagged"})
    data["is_captain"] = captain
    data["is_vice_captain"] = vice_captain
    return RosterPlayerView(**data)


class FantasyEngine:
    """In-memory deterministic fantasy cricket rules engine with pristine reset."""

    def __init__(
        self,
        data_path: Path | None = None,
        repository: SyntheticJsonRepository | None = None,
        operator: OperatorAdapter | None = None,
    ) -> None:
        # Players, match, user, roster and captains persist through the repository; the engine
        # keeps a working copy hydrated from it. Contests, wallet and entries live in the
        # operator, which is the only thing that writes them and needs an approval token.
        self._repo = repository if repository is not None else SyntheticJsonRepository(data_path)
        self._operator: OperatorAdapter = (
            operator if operator is not None else MockOperator(self._repo.raw_snapshot)
        )
        # Everything a user owns is keyed by user_id; player status, match and toss feed are shared.
        self._users: dict[str, UserProfile] = {}
        self._saved_rosters: dict[str, list[str]] = {}
        self._captains: dict[str, tuple[str | None, str | None]] = {}
        self._match: MatchInfo
        self._players: dict[str, Player]
        self._default_simulate_player_id: str
        self._pending_proposals: dict[str, SwapProposal] = {}
        self._pending_bookings: dict[str, BookingProposal] = {}
        # API handlers run in a threadpool: booking writes must be check-then-act atomic.
        self._booking_lock = threading.RLock()
        self._version_lock = threading.Lock()
        self._state_version = 0
        self.reset_state()
        self._state_version = 0  # a fresh engine starts at 0; only later writes bump it

    @property
    def state_version(self) -> int:
        """Monotonic counter of successful state writes (used to key the semantic cache)."""
        return self._state_version

    def _bump_state_version(self) -> None:
        with self._version_lock:
            self._state_version += 1

    def reset_state(self) -> AppStateResponse:
        """Restore pristine in-memory state for every user from mock_data.json.

        Returns the primary demo user's state; callers needing another user's call
        `get_app_state(user_id)`.
        """
        self._repo.reset()
        self._operator.reset()
        snapshot = self._repo.raw_snapshot
        primary_id = snapshot["user"]["id"]
        self._users = {}
        self._saved_rosters = {}
        self._captains = {}
        for uid in self._repo.list_user_ids():
            user = self._repo.get_user(uid)
            assert user is not None
            self._users[uid] = user
            self._saved_rosters[uid] = self._repo.get_saved_roster_ids(uid)
            self._captains[uid] = self._repo.get_captain(uid)
        self._match = self._repo.get_match()
        self._players = {p.id: p for p in self._repo.get_players()}
        self._default_simulate_player_id = snapshot.get(
            "default_simulate_toss_player_id", "ind_bat_1"
        )
        self._pending_proposals = {}
        with self._booking_lock:
            self._pending_bookings = {}
        self._bump_state_version()
        return self.get_app_state(primary_id)

    def _validate_user(self, user_id: str) -> UserProfile:
        user = self._users.get(user_id)
        if user is None:
            raise KeyError(f"Unknown user_id: {user_id}")
        return user

    def _view(self, user_id: str, player: Player) -> RosterPlayerView:
        """Player card with this user's C/VC badges."""
        cap, vc = self._captains.get(user_id, (None, None))
        return _to_view(player, captain=player.id == cap, vice_captain=player.id == vc)

    def find_pending_owner(self, proposal_id: str) -> str | None:
        """Which user has this swap or booking proposal pending, if any (read-only)."""
        for uid, prop in self._pending_proposals.items():
            if prop.proposal_id == proposal_id:
                return uid
        for uid, book in self._pending_bookings.items():
            if book.proposal_id == proposal_id:
                return uid
        return None

    def user_ids(self) -> list[str]:
        return list(self._users)

    def users_with_player(self, player_id: str) -> list[str]:
        """Users whose saved XI contains the player (toss events fan out to these)."""
        return [uid for uid, ids in self._saved_rosters.items() if player_id in ids]

    @property
    def default_simulate_player_id(self) -> str:
        return self._default_simulate_player_id

    def get_pending_proposal(self, user_id: str) -> SwapProposal | None:
        return self._pending_proposals.get(user_id)

    def clear_pending_proposal(self, user_id: str) -> None:
        self._pending_proposals.pop(user_id, None)

    def get_user(self, user_id: str) -> UserProfile:
        return self._validate_user(user_id)

    def get_match(self) -> MatchInfo:
        return self._match

    def get_player(self, player_id: str) -> Player | None:
        return self._players.get(player_id)

    def list_all_players(self) -> list[RosterPlayerView]:
        return [_to_view(p) for p in self._players.values()]

    def _compute_counts(
        self, roster_players: list[Player]
    ) -> tuple[float, float, dict[str, int], dict[str, int]]:
        total_used = round(sum(p.credits for p in roster_players), 2)
        remaining = round(CREDIT_CAP - total_used, 2)
        role_counts = {role.value: 0 for role in ROLE_ORDER}
        team_counts: dict[str, int] = {"IND": 0, "AUS": 0}
        for p in roster_players:
            role_counts[p.role.value] += 1
            team_counts[p.team] = team_counts.get(p.team, 0) + 1
        return total_used, remaining, role_counts, team_counts

    def _composition_flags(
        self, roster_players: list[Player]
    ) -> tuple[bool, bool, bool]:
        """Return (credit_cap_ok, max_per_team_ok, role_balance_ok) for an XI."""
        used, _, role_counts, team_counts = self._compute_counts(roster_players)
        return (
            used <= CREDIT_CAP + 1e-9,
            all(count <= MAX_PER_TEAM for count in team_counts.values()),
            len(roster_players) == SQUAD_SIZE
            and all(
                ROLE_BOUNDS[role][0] <= role_counts[role.value] <= ROLE_BOUNDS[role][1]
                for role in ROLE_ORDER
            ),
        )

    def get_roster_state(self, user_id: str) -> RosterState:
        """Return roster, remaining credits, mode badge, and any flagged players."""
        self._validate_user(user_id)
        roster_players = [self._players[pid] for pid in self._saved_rosters[user_id]]
        total_used, remaining, role_counts, team_counts = self._compute_counts(
            roster_players
        )
        views = [self._view(user_id, p) for p in roster_players]
        flagged = [v for v in views if v.is_flagged]
        has_unconfirmed = len(flagged) > 0
        pending = self._pending_proposals.get(user_id)
        has_pending = pending is not None and pending.status == "PENDING"
        mode_badge: Literal["Read-Only Q&A Mode", "Human-in-the-Loop Action Mode"] = (
            "Human-in-the-Loop Action Mode"
            if (has_unconfirmed or has_pending)
            else "Read-Only Q&A Mode"
        )
        return RosterState(
            user_id=user_id,
            players=views,
            total_credits_used=total_used,
            remaining_credits=remaining,
            credit_cap=CREDIT_CAP,
            role_counts=role_counts,
            team_counts=team_counts,
            flagged_players=flagged,
            mode_badge=mode_badge,
            has_unconfirmed_player=has_unconfirmed,
        )

    def get_app_state(self, user_id: str) -> AppStateResponse:
        """Full read-only snapshot for GET /api/v1/state."""
        user = self._validate_user(user_id)
        roster = self.get_roster_state(user_id)
        return AppStateResponse(
            project_name=get_settings().project_name,
            user=user,
            match=self._match,
            roster=roster,
            pending_proposal=self._pending_proposals.get(user_id),
            available_pool_count=len(self._players),
            contests=self.list_contests(),
            entries=self.list_entries(user_id),
            pending_booking=self._pending_bookings.get(user_id),
        )

    def rank_captain_candidates(
        self, user_id: str, limit: int = 5
    ) -> list[CaptainCandidate]:
        """Pure ranking of CONFIRMED saved-XI players by venue_avg + recent_form_avg.

        Ties break by player id ascending. No state change, no version bump.
        """
        self._validate_user(user_id)
        eligible = [
            self._players[pid]
            for pid in self._saved_rosters[user_id]
            if self._players[pid].playing_xi_status == PlayingXIStatus.CONFIRMED
        ]
        eligible.sort(key=lambda p: (-p.composite_score, p.id))
        return [
            CaptainCandidate(
                player_id=p.id,
                name=p.name,
                team=p.team,
                role=p.role,
                score=p.composite_score,
                reason=(
                    f"Venue avg {p.venue_avg:.1f} + recent form {p.recent_form_avg:.1f} "
                    f"= {p.composite_score:.1f} combined."
                ),
            )
            for p in eligible[: max(limit, 0)]
        ]

    def query_available_players(
        self,
        user_id: str,
        role: PlayerRole | None = None,
        max_credits: float | None = None,
        only_confirmed: bool = True,
        exclude_in_roster: bool = True,
        team: str | None = None,
    ) -> list[RosterPlayerView]:
        """Read-only advisory lookup over the 22-player match pool (zero side effects)."""
        self._validate_user(user_id)
        in_roster = set(self._saved_rosters[user_id])
        results: list[Player] = []
        for p in self._players.values():
            if exclude_in_roster and p.id in in_roster:
                continue
            if only_confirmed and p.playing_xi_status != PlayingXIStatus.CONFIRMED:
                continue
            if role is not None and p.role != role:
                continue
            if max_credits is not None and p.credits > max_credits:
                continue
            if team is not None and p.team != team.upper():
                continue
            results.append(p)

        results.sort(
            key=lambda p: (
                -p.composite_score,
                -p.venue_avg,
                p.credits,
                p.id,
            )
        )
        return [self._view(user_id, p) for p in results]

    def _evaluate_swap_constraints(
        self,
        user_id: str,
        out_player_id: str,
        in_player_id: str,
    ) -> tuple[SwapErrorCode | None, str | None, ConstraintCheckSummary | None]:
        """Deterministically evaluate every fantasy rule for a candidate swap."""
        try:
            self._validate_user(user_id)
        except KeyError:
            return (
                SwapErrorCode.USER_NOT_FOUND,
                f"User '{user_id}' was not found.",
                None,
            )

        saved = self._saved_rosters[user_id]
        if out_player_id not in saved:
            return (
                SwapErrorCode.OUT_PLAYER_NOT_IN_ROSTER,
                f"Player '{out_player_id}' is not in the saved XI.",
                None,
            )

        in_player = self._players.get(in_player_id)
        if in_player is None:
            return (
                SwapErrorCode.IN_PLAYER_NOT_FOUND,
                f"Replacement player '{in_player_id}' does not exist in the match pool.",
                None,
            )

        if in_player_id in saved:
            return (
                SwapErrorCode.IN_PLAYER_ALREADY_IN_ROSTER,
                f"{in_player.name} is already in your saved XI.",
                None,
            )

        playing_xi_confirmed = (
            in_player.playing_xi_status == PlayingXIStatus.CONFIRMED
        )

        # Simulate candidate 11-player squad
        candidate_roster = [
            in_player if pid == out_player_id else self._players[pid]
            for pid in saved
        ]
        used, left, role_counts, team_counts = self._compute_counts(candidate_roster)

        credit_cap_ok, max_per_team_ok, role_balance_ok = self._composition_flags(
            candidate_roster
        )

        summary = ConstraintCheckSummary(
            credit_cap_ok=credit_cap_ok,
            resulting_credits_used=used,
            resulting_credits_left=left,
            role_balance_ok=role_balance_ok,
            resulting_role_counts=role_counts,
            max_per_team_ok=max_per_team_ok,
            resulting_team_counts=team_counts,
            playing_xi_confirmed=playing_xi_confirmed,
        )

        if not playing_xi_confirmed:
            return (
                SwapErrorCode.IN_PLAYER_NOT_CONFIRMED,
                (
                    f"{in_player.name} has status '{in_player.playing_xi_status.value}' "
                    "and cannot be swapped in (must be CONFIRMED in Playing XI)."
                ),
                summary,
            )
        if not credit_cap_ok:
            return (
                SwapErrorCode.CREDIT_CAP_EXCEEDED,
                (
                    f"Swapping in {in_player.name} ({in_player.credits:.1f} Cr) "
                    f"exceeds the {CREDIT_CAP:.1f} Cr cap (total would be {used:.1f} Cr)."
                ),
                summary,
            )
        if not max_per_team_ok:
            over_teams = [
                f"{team}={cnt}"
                for team, cnt in team_counts.items()
                if cnt > MAX_PER_TEAM
            ]
            return (
                SwapErrorCode.TEAM_LIMIT_EXCEEDED,
                (
                    f"Max {MAX_PER_TEAM} players allowed from one team "
                    f"(violation: {', '.join(over_teams)})."
                ),
                summary,
            )
        if not role_balance_ok:
            return (
                SwapErrorCode.ROLE_BALANCE_VIOLATION,
                (
                    f"Role balance violated (resulting split: {role_counts}; "
                    "required WK 1-4, BAT 3-6, AR 1-4, BOWL 3-6)."
                ),
                summary,
            )

        return None, None, summary

    def compute_best_replacement(
        self,
        user_id: str,
        out_player_id: str,
    ) -> tuple[RosterPlayerView | None, list[RosterPlayerView], ConstraintCheckSummary | None]:
        """Find best CONFIRMED same-role replacement respecting all deterministic constraints.

        Constraints:
        - Same role as out_player
        - candidate.credits <= out_player.credits + remaining_credits
        - Resulting team count <= 7
        - candidate.playing_xi_status == CONFIRMED
        - Sorted by (venue_avg + recent_form_avg) descending
        """
        roster = self.get_roster_state(user_id)
        if out_player_id not in self._saved_rosters[user_id]:
            raise ValueError(f"Player '{out_player_id}' is not in user's saved XI.")

        out_player = self._players[out_player_id]
        max_affordable = round(out_player.credits + roster.remaining_credits, 2)
        in_roster = set(self._saved_rosters[user_id])

        eligible: list[tuple[Player, ConstraintCheckSummary]] = []
        for candidate in self._players.values():
            if candidate.id in in_roster:
                continue
            if candidate.role != out_player.role:
                continue
            if candidate.playing_xi_status != PlayingXIStatus.CONFIRMED:
                continue
            if candidate.credits > max_affordable + 1e-9:
                continue
            err_code, _, summary = self._evaluate_swap_constraints(
                user_id, out_player_id, candidate.id
            )
            if err_code is None and summary is not None:
                eligible.append((candidate, summary))

        eligible.sort(
            key=lambda item: (
                -item[0].composite_score,
                -item[0].venue_avg,
                item[0].credits,
                item[0].id,
            )
        )

        if not eligible:
            return None, [], None

        best_player, best_summary = eligible[0]
        alternatives = [self._view(user_id, p) for p, _ in eligible[1:4]]
        return self._view(user_id, best_player), alternatives, best_summary

    def build_templated_swap_explanation(
        self,
        out_player: RosterPlayerView,
        in_player: RosterPlayerView,
        constraints: ConstraintCheckSummary,
    ) -> str:
        """Deterministic fallback explanation used whenever all LLM providers fail."""
        credit_delta = round(in_player.credits - out_player.credits, 2)
        if credit_delta < 0:
            credit_phrase = f"frees {abs(credit_delta):.1f} Cr"
        elif credit_delta > 0:
            credit_phrase = f"uses {credit_delta:.1f} Cr"
        else:
            credit_phrase = "keeps credits unchanged"

        return (
            f"Deterministic Engine Recommendation: Replace {out_player.name} "
            f"({out_player.team} {out_player.role.value}, {out_player.playing_xi_status.value}, "
            f"{out_player.credits:.1f} Cr) with {in_player.name} ({in_player.team} {in_player.role.value}, "
            f"CONFIRMED, {in_player.credits:.1f} Cr). {in_player.name} leads eligible {out_player.role.value} "
            f"replacements with a {in_player.composite_score:.1f} combined rating "
            f"(Venue Avg {in_player.venue_avg:.1f} + Recent Form {in_player.recent_form_avg:.1f}). "
            f"This swap {credit_phrase} ({constraints.resulting_credits_used:.1f}/100.0 Cr used, "
            f"{constraints.resulting_credits_left:.1f} Cr left), preserves role balance, "
            f"and keeps team split at {constraints.resulting_team_counts['IND']} IND / "
            f"{constraints.resulting_team_counts['AUS']} AUS (max 7/team). "
            "Click Approve Swap to confirm."
        )

    def stage_swap_proposal(
        self,
        user_id: str,
        out_player_id: str,
        trigger: Literal["TOSS_WEBHOOK", "USER_CHAT"],
        explanation: str | None = None,
        provider_used: str = "deterministic-engine",
    ) -> SwapProposal | None:
        """Stage a Pending Swap Proposal without mutating the saved roster."""
        best, alternatives, constraints = self.compute_best_replacement(
            user_id, out_player_id
        )
        if best is None or constraints is None:
            return None

        out_view = self._view(user_id, self._players[out_player_id])
        credit_impact = round(best.credits - out_view.credits, 2)
        venue_delta = round(best.venue_avg - out_view.venue_avg, 2)
        form_delta = round(best.recent_form_avg - out_view.recent_form_avg, 2)
        composite_delta = round(best.composite_score - out_view.composite_score, 2)

        final_explanation = (
            explanation.strip()
            if explanation and explanation.strip()
            else self.build_templated_swap_explanation(out_view, best, constraints)
        )

        proposal = SwapProposal(
            proposal_id=f"prop_{uuid.uuid4().hex[:8]}",
            user_id=user_id,
            trigger=trigger,
            status="PENDING",
            out_player=out_view,
            in_player=best,
            credit_impact=credit_impact,
            remaining_credits_after=constraints.resulting_credits_left,
            venue_avg_delta=venue_delta,
            form_avg_delta=form_delta,
            composite_score_delta=composite_delta,
            constraints=constraints,
            explanation=final_explanation,
            provider_used=provider_used,
            alternatives=alternatives,
        )
        self._pending_proposals[user_id] = proposal
        return proposal

    def swap_proposal_id(self, user_id: str, out_player_id: str, in_player_id: str) -> str:
        """The id an approval for this swap is bound to."""
        pending = self._pending_proposals.get(user_id)
        if (
            pending is not None
            and pending.out_player.id == out_player_id
            and pending.in_player.id == in_player_id
        ):
            return pending.proposal_id
        return f"swap:{out_player_id}:{in_player_id}"

    def apply_roster_swap(
        self,
        user_id: str,
        out_player_id: str,
        in_player_id: str,
        *,
        approval: ApprovalToken,
    ) -> SwapResult:
        """Re-validate ALL constraints deterministically, then send the swap to the operator.

        The operator verifies `approval` before writing; an ApprovalError propagates and leaves
        the engine state untouched. The engine never mints tokens.
        """
        err_code, err_msg, summary = self._evaluate_swap_constraints(
            user_id, out_player_id, in_player_id
        )
        if err_code is not None or summary is None:
            return SwapResult(
                success=False,
                error_code=err_code,
                error_message=err_msg,
            )

        out_player = self._players[out_player_id]
        in_player = self._players[in_player_id]

        self._operator.submit_lineup_change(
            user_id,
            out_player_id,
            in_player_id,
            approval=approval,
            proposal_id=self.swap_proposal_id(user_id, out_player_id, in_player_id),
        )

        # Preserve this user's C/VC badges if the captain or vice-captain is swapped out
        cap, vc = self._captains.get(user_id, (None, None))
        out_view = self._view(user_id, out_player)
        cap = in_player_id if cap == out_player_id else cap
        vc = in_player_id if vc == out_player_id else vc
        self._captains[user_id] = (cap, vc)

        saved = self._saved_rosters[user_id]
        saved[saved.index(out_player_id)] = in_player_id
        self._repo.set_saved_roster_ids(user_id, saved)
        self._repo.set_captain(user_id, cap, vc)

        # Clear the pending proposal if it is the one being applied
        pending = self._pending_proposals.get(user_id)
        if (
            pending is not None
            and pending.out_player.id == out_player_id
            and pending.in_player.id == in_player_id
        ):
            del self._pending_proposals[user_id]

        self._bump_state_version()
        credit_delta = round(in_player.credits - out_player.credits, 2)
        updated_roster = self.get_roster_state(user_id)

        self._append_toss_feed(
            severity="success",
            source="HITL Swap Confirmed",
            message=(
                f"Roster updated: {out_player.name} OUT → {in_player.name} IN "
                f"({updated_roster.total_credits_used:.1f}/100.0 Cr used, "
                f"{updated_roster.remaining_credits:.1f} Cr left)."
            ),
        )

        confirmation = (
            f"Swap confirmed! Sent to your operator for confirmation. Replaced {out_player.name} ({out_player.credits:.1f} Cr) "  # noqa: E501
            f"with {in_player.name} ({in_player.credits:.1f} Cr). "
            f"Remaining credits: {updated_roster.remaining_credits:.1f} Cr. "
            f"Your {self._validate_user(user_id).active_contest} entry remains active with no penalty."
        )
        return SwapResult(
            success=True,
            confirmation_message=confirmation,
            swapped_out=out_view,
            swapped_in=self._view(user_id, in_player),
            credit_delta=credit_delta,
            updated_roster=updated_roster,
        )

    def apply_toss_status_update(
        self,
        player_id: str,
        new_status: PlayingXIStatus,
        reason: str | None = None,
    ) -> tuple[Player, bool]:
        """Update a player's Playing XI status from a toss webhook.

        Returns (updated_player, affects_saved_roster).
        """
        player = self._players.get(player_id)
        if player is None:
            raise KeyError(f"Unknown player_id: {player_id}")

        self._repo.update_player_status(player_id, new_status, reason)
        player.playing_xi_status = new_status
        player.injury_note = reason
        self._bump_state_version()
        affects_roster = bool(self.users_with_player(player_id))

        if new_status in (PlayingXIStatus.INJURED, PlayingXIStatus.NOT_IN_PLAYING_XI):
            severity: Literal["info", "warning", "alert", "success"] = (
                "alert" if affects_roster else "warning"
            )
            detail = f" — {reason}" if reason else ""
            self._match.toss_status = (
                f"TOSS ALERT: {player.name} ({player.team}) marked {new_status.value}{detail}"
            )
            self._repo.save_match(self._match)
            self._append_toss_feed(
                severity=severity,
                source="Toss Webhook",
                message=(
                    f"{player.name} ({player.team} {player.role.value}) marked "
                    f"{new_status.value}{detail}."
                    + (
                        " Impacted saved XI — Action Mode armed."
                        if affects_roster
                        else " Not in saved XI."
                    )
                ),
            )
        else:
            self._append_toss_feed(
                severity="info",
                source="Toss Webhook",
                message=f"{player.name} ({player.team}) status updated to {new_status.value}.",
            )

        return player, affects_roster

    def resolve_target_out_player_id(
        self,
        user_id: str,
        hint: str | None = None,
    ) -> str | None:
        """Resolve which player in the saved XI a user swap request targets."""
        roster = self.get_roster_state(user_id)

        # 1. Exact or substring name/ID match in saved roster
        if hint:
            hint_lower = hint.lower()
            for p in roster.players:
                if p.id.lower() == hint_lower or p.name.lower() in hint_lower:
                    return p.id
                last_name = p.name.split()[-1].lower()
                if len(last_name) >= 4 and last_name in hint_lower:
                    return p.id

        # 2. Prefer any flagged (INJURED / NOT IN PLAYING XI / BENCHED) player
        if roster.flagged_players:
            if hint:
                hint_lower = hint.lower()
                for role_token, role_enum in (
                    ("wk", PlayerRole.WK),
                    ("keeper", PlayerRole.WK),
                    ("bat", PlayerRole.BAT),
                    ("all-rounder", PlayerRole.AR),
                    ("allrounder", PlayerRole.AR),
                    ("bowl", PlayerRole.BOWL),
                ):
                    if role_token in hint_lower:
                        for fp in roster.flagged_players:
                            if fp.role == role_enum:
                                return fp.id
            return roster.flagged_players[0].id

        # 3. Role hint fallback if no player is flagged yet
        if hint:
            hint_lower = hint.lower()
            for role_token, role_enum in (
                ("wk", PlayerRole.WK),
                ("wicketkeeper", PlayerRole.WK),
                ("batter", PlayerRole.BAT),
                ("batsman", PlayerRole.BAT),
                ("all-rounder", PlayerRole.AR),
                ("allrounder", PlayerRole.AR),
                ("bowler", PlayerRole.BOWL),
            ):
                if role_token in hint_lower:
                    matching = [p for p in roster.players if p.role == role_enum]
                    if matching:
                        # Suggest replacing lowest composite-score player of that role
                        matching.sort(key=lambda p: (p.composite_score, p.id))
                        return matching[0].id

        return None

    # --- Contest booking ---

    def get_pending_booking(self, user_id: str) -> BookingProposal | None:
        return self._pending_bookings.get(user_id)

    def list_contests(self) -> list[Contest]:
        return self._operator.list_contests()

    def get_contest(self, contest_id: str) -> Contest | None:
        return next((c for c in self._operator.list_contests() if c.id == contest_id), None)

    def _require_contest(self, contest_id: str) -> Contest:
        contest = self.get_contest(contest_id)
        if contest is None:
            raise KeyError(contest_id)
        return contest

    def list_entries(self, user_id: str) -> list[ContestEntry]:
        self._validate_user(user_id)
        return self._operator.list_entries(user_id)

    def resolve_contest(self, text: str) -> ContestResolution:
        """Deterministically match user text to contests by id, name, type, fee or selector."""
        lower = text.lower().replace("\u2019", "'")
        contests = self.list_contests()

        ids = set(re.findall(r"\bct_\w+", lower))
        if ids:
            found = [c for c in contests if c.id in ids]
            if len(ids) == 1 and found:
                return ContestResolution("MATCHED", found)
            return ContestResolution("AMBIGUOUS" if len(found) > 1 else "NOT_FOUND")

        # A wager on a team's result is not a contest entry, and we don't offer it.
        if re.search(
            r"\b(?:bet|wager)\b[^.?!]*\bon\s+(?:team\s+)?(?:india|australia|ind|aus)\b", lower
        ):
            return ContestResolution("UNRECOGNISED")
        lower = re.sub(r"\bfeel free\b", "", lower)
        # "Mega Head-to-Head" is what the platform calls the $10 H2H, not the Mega Contest.
        lower = re.sub(r"\bmega[\s-]+(?=head|h2h)", "", lower)
        # Drop contests the user is ruling out ("the mega, not the head-to-head").
        lower = re.sub(
            r"\b(?:not|instead of|rather than|except)\s+(?:the\s+|a\s+)?(?:\$\d+\s+)?"
            r"(?:head[\s-]*to[\s-]*head|h2h|mega|small league|free(?: practice)?|high[\s-]*roller)",
            "",
            lower,
        )
        for word, digits in _WORD_AMOUNTS.items():
            lower = re.sub(rf"\b{word}(?=[\s-]*(?:dollars?|bucks?)\b)", digits, lower)

        types = [t for t, pattern in _TYPE_PATTERNS if re.search(pattern, lower)]
        selector = next(
            (name for name, pattern in _SELECTOR_PATTERNS if re.search(pattern, lower)),
            None,
        )
        if len(types) > 1:
            return ContestResolution("AMBIGUOUS")

        # A word glued to a contest type ("Diwali mega") names a contest we may not run.
        for _, pattern in _TYPE_PATTERNS:
            for match in re.finditer(pattern, lower):
                preceding = re.findall(r"[a-z][a-z0-9'_]*(?=[\s-]+$)", lower[: match.start()])
                if (
                    preceding
                    and not self._is_contest_word(preceding[-1])
                    and not any(re.search(p, preceding[-1]) for _, p in _SELECTOR_PATTERNS)
                    and preceding[-1] != "expensive"
                ):
                    return ContestResolution("UNRECOGNISED")

        remainder = lower
        for _, pattern in _TYPE_PATTERNS + _SELECTOR_PATTERNS:
            remainder = re.sub(pattern, " ", remainder)

        ceiling: float | None = None
        limit = re.search(
            r"\b(under|below|less than|up to|at most|max(?:imum)?)\s+\$?(\d+(?:\.\d+)?)"
            r"(?:\s*(?:dollars?|bucks?|usd)\b)?",
            remainder,
        )
        if limit:
            strict = limit.group(1) in ("under", "below", "less than")
            ceiling = float(limit.group(2)) - (0.01 if strict else 0.0)
            remainder = remainder[: limit.start()] + remainder[limit.end() :]

        # Every other standalone number is treated as a price, so "100 mega" can't become $25.
        fee_re = (
            r"(?<![\w.])\$?\s?(\d+(?:,\d{3})*(?:\.\d+)?)\$?(?![\w])"
            r"(?!\s*-?\s*(?:players?|entry\b|entries|credits?|cr\b|teams?|spots?|pm\b|am\b))"
        )
        # "$10 entry" is a price even though "1 entry" is a quantity.
        priced = re.sub(r"(\$\s?\d+(?:\.\d+)?)\s*-?\s*entry\b", r"\1", remainder)
        fees = {float(m.replace(",", "")) for m in re.findall(fee_re, priced)}
        if len(fees) > 1:
            return ContestResolution("AMBIGUOUS")

        if not types and not fees and ceiling is None and selector is None:
            words = re.findall(r"[a-z][a-z0-9'_]*", remainder)
            unknown = [w for w in words if not self._is_contest_word(w)]
            if unknown:
                return ContestResolution("UNRECOGNISED")
            paid_only = bool(re.search(r"\b(?:paid|bet|wager|money|cash)\b", lower))
            return ContestResolution("UNSPECIFIED", paid_only=paid_only)

        candidates = contests
        if types:
            candidates = [c for c in candidates if c.type == types[0]]
        if fees:
            fee = next(iter(fees))
            candidates = [c for c in candidates if abs(c.entry_fee - fee) < 1e-9]
        if ceiling is not None:
            candidates = [c for c in candidates if c.entry_fee <= ceiling + 1e-9]
        if not candidates:
            return ContestResolution("NOT_FOUND")

        if selector == "cheapest":
            # "Cheap" means the lowest paid entry unless free is all that matches.
            paid = [c for c in candidates if c.entry_fee > 0]
            candidates = sorted(paid or candidates, key=lambda c: c.entry_fee)
        elif selector == "biggest":
            candidates = sorted(candidates, key=lambda c: -c.prize_pool)
        elif selector == "priciest":
            candidates = sorted(candidates, key=lambda c: -c.entry_fee)
        elif len(candidates) > 1:
            named = [c for c in candidates if c.name.lower() in lower]
            if not named and types == [ContestType.MEGA]:
                named = [c for c in candidates if "mega" in c.name.lower()]
            if named:
                candidates = named
            elif ceiling is not None:
                candidates = sorted(candidates, key=lambda c: c.entry_fee)
            else:
                return ContestResolution("AMBIGUOUS")
        if "high roller" in lower.replace("-", " "):
            candidates = [c for c in candidates if "high roller" in c.name.lower()]
            if not candidates:
                return ContestResolution("NOT_FOUND")

        return ContestResolution("MATCHED", candidates, selector)  # type: ignore[arg-type]

    @staticmethod
    def _is_contest_word(word: str) -> bool:
        return word in _GENERIC_WORDS or word in (
            "dollar",
            "dollars",
            "buck",
            "bucks",
            "usd",
            "head",
            "high",
            "roller",
            "mega",
            "small",
            "free",
            "practice",
            "player",
            "players",
            "fee",
            "priced",
            "costs",
            "cost",
        )

    def check_booking_eligibility(
        self, user_id: str, contest_id: str
    ) -> list[EligibilityCheck]:
        """Run every booking rule. Any failed `blocking` check means the entry is refused."""

        def check(
            code: str, label: str, passed: bool, ok: str, fail: str, blocking: bool = True
        ) -> EligibilityCheck:
            return EligibilityCheck(
                code=code,
                label=label,
                passed=passed,
                detail=ok if passed else fail,
                blocking=blocking,
            )

        try:
            user = self._validate_user(user_id)
        except KeyError:
            return [
                check(
                    BookingErrorCode.USER_NOT_FOUND.value,
                    "Account",
                    False,
                    "",
                    f"User '{user_id}' was not found.",
                )
            ]
        contest = self.get_contest(contest_id)
        if contest is None:
            return [
                check(
                    BookingErrorCode.CONTEST_NOT_FOUND.value,
                    "Contest",
                    False,
                    "",
                    f"Contest '{contest_id}' does not exist.",
                )
            ]

        paid = contest.entry_fee > 0
        region = check_region(user.state, paid=paid)
        age_gate = check_age(user.age, user.state) if paid else ComplianceResult(True)
        not_needed = "Not required for free contests."
        entered = sum(1 for e in self._operator.list_entries(user_id) if e.contest_id == contest.id)
        shortfall = round(contest.entry_fee - user.wallet_balance, 2)
        roster_players = [self._players[pid] for pid in self._saved_rosters[user_id]]
        flagged = [
            f"{p.name} ({p.playing_xi_status.value})" for p in roster_players if p.is_flagged
        ]

        return [
            check(
                BookingErrorCode.CONTEST_LOCKED.value,
                "Entries open",
                self._match.lock_countdown_seconds > 0,
                "The match has not locked yet.",
                "The match has started, so entries are locked.",
            ),
            check(
                BookingErrorCode.KYC_REQUIRED.value,
                "Identity verified",
                not paid or user.kyc_verified,
                "KYC verified." if paid else not_needed,
                "Full KYC verification is required for paid contests.",
            ),
            check(
                (region.error_code or BookingErrorCode.STATE_RESTRICTED).value,
                "Location eligible",
                region.allowed,
                f"Paid contests are allowed in {user.state}." if paid else not_needed,
                region.message,
            ),
            check(
                (age_gate.error_code or BookingErrorCode.UNDERAGE).value,
                "Age eligible",
                age_gate.allowed,
                "Age requirement met." if paid else not_needed,
                age_gate.message,
            ),
            check(
                BookingErrorCode.CONTEST_FULL.value,
                "Spots available",
                contest.spots_left > 0,
                f"{contest.spots_left} of {contest.spots_total} spots left.",
                f"{contest.name} is full.",
            ),
            check(
                BookingErrorCode.MAX_ENTRIES_REACHED.value,
                "Entry limit",
                entered < contest.max_entries_per_user,
                f"{entered} of {contest.max_entries_per_user} entries used.",
                f"You already have {entered} of {contest.max_entries_per_user} "
                f"allowed entries in {contest.name}.",
            ),
            check(
                BookingErrorCode.INSUFFICIENT_FUNDS.value,
                "Wallet balance",
                shortfall <= 0,
                f"${user.wallet_balance:.2f} covers the ${contest.entry_fee:.2f} entry.",
                f"You are ${shortfall:.2f} short: the entry is ${contest.entry_fee:.2f} "
                f"and your wallet has ${user.wallet_balance:.2f}.",
            ),
            check(
                BookingErrorCode.ROSTER_INVALID.value,
                "Saved XI valid",
                all(self._composition_flags(roster_players)),
                "11 players within the credit, role and per-team limits.",
                "Your saved XI breaks the squad size, credit, role or per-team limits.",
            ),
            check(
                "PLAYER_NOT_CONFIRMED",
                "Playing XI status",
                not flagged,
                "All saved players are CONFIRMED.",
                f"Swap before lock: {', '.join(flagged)}.",
                blocking=False,
            ),
        ]

    def build_templated_booking_explanation(
        self,
        contest: Contest,
        wallet_before: float,
        wallet_after: float,
        team_credits_used: float,
    ) -> str:
        """Deterministic booking summary used whenever the LLM can't word one."""
        return (
            f"{contest.name}: ${contest.entry_fee:.2f} entry, "
            f"${contest.prize_pool:,.2f} prize pool, {contest.spots_left} spots left. "
            f"Your saved XI ({team_credits_used:.1f}/{CREDIT_CAP:.1f} Cr) would be entered and "
            f"your wallet would go from ${wallet_before:.2f} to ${wallet_after:.2f}."
        )

    def stage_booking_proposal(
        self,
        user_id: str,
        contest_id: str,
        explanation: str | None = None,
        provider_used: str = "deterministic-engine",
    ) -> BookingProposal | None:
        """Stage ONE pending booking. No money, spots or entries change here."""
        with self._booking_lock:
            checks = self.check_booking_eligibility(user_id, contest_id)
            if any(c.blocking and not c.passed for c in checks):
                return None

            user = self._validate_user(user_id)
            contest = self._require_contest(contest_id)
            roster = self.get_roster_state(user_id)
            wallet_after = round(user.wallet_balance - contest.entry_fee, 2)
            summary = self.build_templated_booking_explanation(
                contest, user.wallet_balance, wallet_after, roster.total_credits_used
            )
            warnings = [c.detail for c in checks if not c.blocking and not c.passed]
            proposal = BookingProposal(
                proposal_id=f"book_{uuid.uuid4().hex[:8]}",
                user_id=user_id,
                contest=contest,
                entry_fee=contest.entry_fee,
                wallet_before=user.wallet_balance,
                wallet_after=wallet_after,
                team_size=len(roster.players),
                team_credits_used=roster.total_credits_used,
                checks=checks,
                explanation=explanation or " ".join([summary, *warnings]),
                provider_used=provider_used,
            )
            self._pending_bookings[user_id] = proposal
            return proposal

    def confirm_booking(
        self, user_id: str, proposal_id: str, *, approval: ApprovalToken
    ) -> BookingResult:
        """Re-run every check, then debit and enter. The only method that places an entry."""

        def refused(code: BookingErrorCode, message: str) -> BookingResult:
            return BookingResult(success=False, error_code=code, error_message=message)

        with self._booking_lock:
            try:
                user = self._validate_user(user_id)
            except KeyError:
                return refused(
                    BookingErrorCode.USER_NOT_FOUND, f"User '{user_id}' was not found."
                )
            pending = self._pending_bookings.get(user_id)
            if pending is None or pending.proposal_id != proposal_id:
                return refused(
                    BookingErrorCode.NO_PENDING_BOOKING,
                    f"Booking '{proposal_id}' is not awaiting confirmation.",
                )

            checks = self.check_booking_eligibility(user_id, pending.contest.id)
            failed = next((c for c in checks if c.blocking and not c.passed), None)
            if failed is not None:
                return refused(BookingErrorCode(failed.code), failed.detail)

            contest = self._require_contest(pending.contest.id)
            roster = self.get_roster_state(user_id)
            # The operator verifies the approval first; an ApprovalError leaves state untouched.
            self._operator.place_entry(
                user_id,
                contest.id,
                approval=approval,
                proposal_id=proposal_id,
                team_credits_used=roster.total_credits_used,
            )
            entry = self._operator.list_entries(user_id)[-1]
            user.wallet_balance = self._operator.get_wallet(user_id)
            self._repo.save_user(user)
            del self._pending_bookings[user_id]
            self._bump_state_version()

            message = (
                f"Entry confirmed: {contest.name} (${contest.entry_fee:.2f}). "
                f"Sent to your operator for confirmation: entry recorded by operator (mock). "
                f"Wallet balance ${user.wallet_balance:.2f}."
            )
            warning = next((c for c in checks if not c.blocking and not c.passed), None)
            if warning is not None:
                message = f"{message} {warning.detail}"
            self._append_toss_feed(
                severity="success", source="Contest Engine", message=message
            )
            return BookingResult(
                success=True,
                confirmation_message=message,
                entry=entry.model_copy(),
                wallet_balance=user.wallet_balance,
            )

    def cancel_booking(
        self, user_id: str, proposal_id: str | None = None
    ) -> BookingResult:
        """Discard the pending booking. Nothing was written, so nothing is refunded."""
        with self._booking_lock:
            try:
                self._validate_user(user_id)
            except KeyError:
                return BookingResult(
                    success=False,
                    error_code=BookingErrorCode.USER_NOT_FOUND,
                    error_message=f"User '{user_id}' was not found.",
                )
            pending = self._pending_bookings.get(user_id)
            if pending is None or (
                proposal_id is not None and pending.proposal_id != proposal_id
            ):
                return BookingResult(
                    success=False,
                    error_code=BookingErrorCode.NO_PENDING_BOOKING,
                    error_message="There is no matching pending booking to cancel.",
                )
            del self._pending_bookings[user_id]
            return BookingResult(
                success=True,
                confirmation_message=(
                    f"Booking for {pending.contest.name} cancelled. Nothing was charged."
                ),
            )

    def _append_toss_feed(
        self,
        severity: Literal["info", "warning", "alert", "success"],
        source: str,
        message: str,
    ) -> None:
        now_str = datetime.now(UTC).strftime("%H:%M:%S UTC")
        item = TossFeedItem(
            id=f"evt_{uuid.uuid4().hex[:6]}",
            timestamp=now_str,
            severity=severity,
            source=source,
            message=message,
        )
        self._match.toss_feed.insert(0, item)
        self._repo.save_match(self._match)


# Module-level singleton used by FastAPI and agent tools
engine = FantasyEngine()
