import type { components } from './api.generated'

// Generated from docs/openapi.json (`make openapi && make types`). Hand-written types below are
// SSE event payloads and UI-only shapes.
type Schemas = components['schemas']

export type PlayerRole = Schemas['PlayerRole']
export type PlayingXIStatus = Schemas['PlayingXIStatus']
export type IntentMode = Schemas['IntentMode']
export type IntentSubtype = Schemas['IntentSubtype']
export type UserProfile = Schemas['UserProfile']
export type PitchReport = Schemas['PitchReport']
export type TossFeedItem = Schemas['TossFeedItem']
export type MatchInfo = Schemas['MatchInfo']
export type RosterState = Schemas['RosterState']
export type ConstraintCheckSummary = Schemas['ConstraintCheckSummary']
export type EvidenceItem = Schemas['EvidenceItem']
export type CaptainCandidate = Schemas['CaptainCandidate']
export type CaptainPickResult = Schemas['CaptainPickResult']
export type BreakerState = Schemas['BreakerState']
export type SwapProposal = Schemas['SwapProposal']
export type ContestType = Schemas['ContestType']
export type Contest = Schemas['Contest']
export type ContestEntry = Schemas['ContestEntry']
export type EligibilityCheck = Schemas['EligibilityCheck']
export type BookingProposal = Schemas['BookingProposal']
export type ContestListResponse = Schemas['ContestListResponse']
export type BookingActionResponse = Schemas['BookingActionResponse']
export type FallbackAttempt = Schemas['FallbackAttempt']
export type CitationItem = Schemas['CitationItem']
export type RagTrace = Schemas['RagTrace']
export type MetricsResponse = Schemas['MetricsResponse']
export type AppStateResponse = Schemas['AppStateResponse']
export type ChatResponse = Schemas['ChatResponse']
export type TossEventResponse = Schemas['TossEventResponse']
export type ApproveSwapResponse = Schemas['ApproveSwapResponse']
export type ProviderHealthItem = Schemas['ProviderHealthItem']
export type LlmHealthResponse = Schemas['LlmHealthResponse']
export type RegionRule = Schemas['RegionRule']
export type HelpLink = Schemas['HelpLink']
export type ResponsibleGamingInfo = Schemas['ResponsibleGamingInfo']
export type ComplianceConfigResponse = Schemas['ComplianceConfigResponse']
export type Player = Schemas['RosterPlayerView']
export type TokenResponse = Schemas['TokenResponse']
export type ModeBadge = Schemas['RosterState']['mode_badge']

export interface SwapRationale {
  summary: string
  key_factors?: string[]
  cited_chunk_ids?: string[]
}

export interface CaptainPick {
  captain_id: string
  vice_captain_id: string
  rationale?: string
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

export interface ChatMessage {
  id: string
  role: 'user' | 'assistant' | 'system'
  text: string
  timestamp: string
  mode?: IntentMode
  mode_badge?: ModeBadge
  rag_trace?: RagTrace | null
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
