export type PlayerRole = 'WK' | 'BAT' | 'AR' | 'BOWL'

export type PlayingXIStatus =
  | 'CONFIRMED'
  | 'BENCHED'
  | 'INJURED'
  | 'NOT IN PLAYING XI'

export type IntentMode = 'READ_ONLY_QA' | 'ACTION_PROPOSAL'
export type IntentSubtype =
  | 'POLICY_RAG'
  | 'PLAYER_ADVISORY'
  | 'ROSTER_SWAP'
  | 'CONTEST_BOOKING'
  | 'CAPTAIN_PICK'
export type ModeBadge = 'Read-Only Q&A Mode' | 'Human-in-the-Loop Action Mode'

export interface Player {
  id: string
  name: string
  team: 'IND' | 'AUS'
  role: PlayerRole
  credits: number
  playing_xi_status: PlayingXIStatus
  recent_form_avg: number
  venue_avg: number
  batting_style: string
  bowling_style: string
  injury_note: string | null
  is_captain: boolean
  is_vice_captain: boolean
  composite_score: number
  is_flagged: boolean
}

export interface UserProfile {
  id: string
  name: string
  state: string
  state_name: string
  kyc_verified: boolean
  wallet_balance: number
  active_contest: string
  contest_entry_fee: number
  date_of_birth?: string | null
  age?: number | null
}

export interface PitchReport {
  venue: string
  city: string
  surface: string
  avg_first_innings_score: number
  pace_wicket_share_pct: number
  spin_wicket_share_pct: number
  dew_factor: string
  summary: string
}

export interface TossFeedItem {
  id: string
  timestamp: string
  severity: 'info' | 'warning' | 'alert' | 'success'
  source: string
  message: string
}

export interface MatchInfo {
  match_id: string
  title: string
  series: string
  format: string
  home_team: string
  away_team: string
  lock_countdown_seconds: number
  toss_status: string
  pitch_report: PitchReport
  toss_feed: TossFeedItem[]
}

export interface RosterState {
  user_id: string
  players: Player[]
  total_credits_used: number
  remaining_credits: number
  credit_cap: number
  role_counts: Record<PlayerRole, number>
  team_counts: Record<string, number>
  flagged_players: Player[]
  mode_badge: ModeBadge
  has_unconfirmed_player: boolean
}

export interface ConstraintCheckSummary {
  credit_cap_ok: boolean
  resulting_credits_used: number
  resulting_credits_left: number
  role_balance_ok: boolean
  resulting_role_counts: Record<string, number>
  max_per_team_ok: boolean
  resulting_team_counts: Record<string, number>
  playing_xi_confirmed: boolean
}

export interface EvidenceItem {
  kind: 'policy' | 'stats'
  chunk_id?: string | null
  section_title: string
  excerpt?: string
  source_file?: string | null
}

export interface SwapRationale {
  summary: string
  key_factors?: string[]
  cited_chunk_ids?: string[]
}

export interface CaptainCandidate {
  player_id: string
  name: string
  team: string
  role: PlayerRole
  score: number
  reason?: string
}

export interface CaptainPick {
  captain_id: string
  vice_captain_id: string
  rationale?: string
}

export interface CaptainPickResult {
  captain: CaptainCandidate
  vice_captain: CaptainCandidate
  candidates: CaptainCandidate[]
  rationale: string
  provider_used?: string
}

export type StreamStep =
  | 'ROUTING'
  | 'CACHE_LOOKUP'
  | 'RETRIEVING'
  | 'RERANKING'
  | 'GENERATING'
  | 'RANKING_PLAYERS'
  | 'STAGING_PROPOSAL'
  | 'PICKING_CAPTAIN'

export interface StreamStepEvent {
  step: StreamStep
  label: string
}

export interface StreamErrorEvent {
  message: string
}

export type BreakerState = 'CLOSED' | 'OPEN' | 'HALF_OPEN'

export interface SwapProposal {
  proposal_id: string
  user_id: string
  trigger: 'TOSS_WEBHOOK' | 'USER_CHAT'
  status: 'PENDING' | 'APPROVED' | 'DISMISSED'
  out_player: Player
  in_player: Player
  credit_impact: number
  remaining_credits_after: number
  venue_avg_delta: number
  form_avg_delta: number
  composite_score_delta: number
  constraints: ConstraintCheckSummary
  explanation: string
  provider_used: string
  alternatives: Player[]
  evidence?: EvidenceItem[]
  key_factors?: string[]
}

export type ContestType = 'HEAD_TO_HEAD' | 'MEGA' | 'SMALL_LEAGUE' | 'FREE'

export interface Contest {
  id: string
  name: string
  type: ContestType
  entry_fee: number
  prize_pool: number
  spots_total: number
  spots_filled: number
  max_entries_per_user: number
  spots_left: number
}

export interface ContestEntry {
  entry_id: string
  contest_id: string
  contest_name: string
  entry_fee: number
  team_credits_used: number
  status: 'CONFIRMED'
}

export interface EligibilityCheck {
  code: string
  label: string
  passed: boolean
  detail: string
  blocking: boolean
}

export interface BookingProposal {
  proposal_id: string
  user_id: string
  status: 'PENDING' | 'CONFIRMED' | 'CANCELLED'
  contest: Contest
  entry_fee: number
  wallet_before: number
  wallet_after: number
  team_size: number
  team_credits_used: number
  checks: EligibilityCheck[]
  explanation: string
  provider_used: string
}

export interface ContestListResponse {
  contests: Contest[]
  entries: ContestEntry[]
  wallet_balance: number
}

export interface BookingActionResponse {
  success: boolean
  confirmation_message: string
  state: AppStateResponse
}

export interface FallbackAttempt {
  provider: string
  model: string
  error: string
}

export interface CitationItem {
  chunk_id: string
  section_title: string
  doc_type: string
  jurisdiction: string
  source_file: string
  rrf_score: number
  rerank_score: number | null
  excerpt: string
}

export interface RagTrace {
  intent_mode: IntentMode
  intent_subtype: IntentSubtype
  router_rationale: string
  router_provider: string
  sub_queries: string[]
  citations: CitationItem[]
  provider_used: string
  model_used: string
  fallbacks_tried: FallbackAttempt[]
  // Cost & latency telemetry (optional: absent on older responses)
  cache_hit?: boolean
  cache_similarity?: number | null
  complexity?: string | null
  generation_tier?: string | null
  latency_ms?: number | null
  llm_calls?: number
  input_tokens?: number
  output_tokens?: number
  cost_usd?: number
}

export type QueryComplexityLevel = 'SIMPLE' | 'COMPLEX' | 'UNSURE'

export interface LLMCallRecord {
  provider: string
  model: string
  tier: string
  latency_ms: number
  input_tokens: number
  output_tokens: number
  cost_usd: number
  success: boolean
  error: string | null
}

export interface MetricsResponse {
  window_size: number
  requests: number
  cache_hits: number
  cache_hit_rate: number
  latency_p50_ms: number
  latency_p95_ms: number
  avg_cost_per_query_usd: number
  total_cost_usd: number
  total_input_tokens: number
  total_output_tokens: number
  llm_calls: number
  failover_hops: number
  model_mix: Record<string, number>
  complexity_mix: Record<string, number>
  pricing_note: string
}

export interface AppStateResponse {
  project_name: string
  demo_notice: string
  user: UserProfile
  match: MatchInfo
  roster: RosterState
  pending_proposal: SwapProposal | null
  available_pool_count: number
  contests: Contest[]
  entries: ContestEntry[]
  pending_booking: BookingProposal | null
}

export interface ChatResponse {
  answer: string
  mode: IntentMode
  mode_badge: ModeBadge
  proposal: SwapProposal | null
  booking_proposal: BookingProposal | null
  captain_pick?: CaptainPickResult | null
  rag_trace: RagTrace
  roster_mutated: boolean
}

export interface TossEventResponse {
  event_id: string
  affected_saved_roster: boolean
  player_id: string
  player_name: string
  new_status: PlayingXIStatus
  mode: IntentMode
  mode_badge: ModeBadge
  answer: string
  proposal: SwapProposal | null
  rag_trace: RagTrace | null
  state: AppStateResponse
}

export interface ApproveSwapResponse {
  success: boolean
  confirmation_message: string
  state: AppStateResponse
}

export interface ProviderHealthItem {
  order: number
  provider: string
  model: string
  fast_model: string
  active: boolean
  env_var: string
  supported_models: string[]
  breaker_state?: BreakerState
  consecutive_failures?: number
}

export interface LlmHealthResponse {
  status: 'ready' | 'degraded_no_llm'
  active_count: number
  primary_order: string[]
  fast_order: string[]
  providers: ProviderHealthItem[]
}

export interface ChatMessage {
  id: string
  role: 'user' | 'assistant' | 'system'
  text: string
  timestamp: string
  mode?: IntentMode
  mode_badge?: ModeBadge
  rag_trace?: RagTrace | null
}

export interface RegionRule {
  code: string
  name: string
  min_age: number
  paid_contests_allowed: boolean
  notes: string
}

export interface HelpLink {
  label: string
  url: string
}

export interface ResponsibleGamingInfo {
  helpline_label: string
  helpline_url: string
  links: HelpLink[]
  age_notice: string
}

export interface ComplianceConfigResponse {
  mode: 'denylist' | 'allowlist'
  default_min_age: number
  regions: RegionRule[]
  responsible_gaming: ResponsibleGamingInfo
  disclaimer: string
  synthetic: boolean
}

export interface OperatorReceipt {
  receipt_id: string
  operator: string
  action: 'swap' | 'booking' | 'captain'
  user_id: string
  status: 'accepted' | 'rejected'
  message: string
  created_at: string
}

// TODO(5.4): replace with the type generated into api.generated.ts.
export interface TokenResponse {
  access_token: string
  token_type: 'bearer'
  /** ISO UTC timestamp. */
  expires_at: string
  user_id: string
  role: string
}
