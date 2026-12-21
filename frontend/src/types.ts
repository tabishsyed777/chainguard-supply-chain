export interface Port {
  port_id: string
  name: string
  country_code: string
  country: string
  lat: number
  lon: number
  congestion_index: number
  disrupted: boolean
}

export interface Zone {
  port_id: string
  lat: number
  lon: number
  severity: number
  radius_km: number
}

export interface Plant {
  plant_id: string
  name: string
  city: string
  state: string
  lat: number
  lon: number
  daily_revenue: number
  product: string
}

export interface Signal {
  event_type: string
  severity: number
  credibility: number
  confidence: number
  ports: string[]
  countries: string[]
  conflicting: boolean
  stand_down: boolean
  headline: string
  rationale: string
  clusters: Array<{ cluster_id: string; severity: number; credibility: number; conflicting: boolean; resolved: boolean; event_ids: string[]; rationale: string }>
}

export interface AffectedOrder {
  po_id: string
  supplier_id: string
  part_id: string
  plant_id: string
  port_id: string
  qty: number
  value: number
  due_date: string
  eta_date: string
  projected_arrival: string
  delay_days: number
  priority: string
  reason: string
}

export interface Impact {
  affected_orders: AffectedOrder[]
  stockouts: Array<{ plant_id: string; part_id: string; stockout_date: string | null; days_at_risk: number; daily_revenue: number; revenue_at_risk: number; stale_record: boolean }>
  revenue_at_risk: number
  order_value_at_risk: number
  plants_at_risk: string[]
  data_quality: string[]
  assumptions: string[]
}

export interface RecoveryOption {
  option_id: string
  po_id: string
  kind: string
  label: string
  supplier_id?: string
  country_code?: string
  unit_price?: number
  qty?: number
  cost: number
  delay_days: number
  risk: number
  lateness_days: number
  on_time: boolean
  lead_time_days?: number
  details: Record<string, unknown>
}

export interface Portfolio {
  strategy: string
  option_ids: string[]
  total_cost: number
  total_delay: number
  avg_risk: number
  service_score: number
  pareto: boolean
}

export interface NegotiationTurn {
  round: number
  speaker: 'buyer' | 'supplier' | 'system'
  message: string
  unit_price?: number | null
  qty?: number | null
  delivery_date?: string | null
}

export interface Negotiation {
  po_id: string
  supplier_id: string
  personality: string
  rounds: number
  agreed: boolean
  final_price?: number | null
  opening_ask?: number | null
  opening_offer?: number | null
  reservation_price?: number | null
  savings_pct: number
  transcript: NegotiationTurn[]
  timeout: boolean
  rationale: string
}

export interface PolicyDecision {
  decision: string
  rule_id: string
  reasons: string[]
  amount: number
  role: string
  vendor_id?: string
  country?: string
}

export interface Action {
  action_id: string
  kind: string
  po_id?: string
  status: string
  amount: number
  policy_rule: string
  justification: string
  erp_ref?: string
  audit_id?: string
}

export interface Approval {
  approval_id: string
  task_id: string
  action_type: string
  po_id?: string
  amount: number
  vendor_id?: string
  country?: string
  policy_rule: string
  status: string
  requested_at: string
  decided_at?: string
  decided_by?: string
  justification: string
}

export interface AuditEntry {
  seq: number
  entry_id: string
  ts: string
  task_id: string
  actor: string
  action: string
  payload: Record<string, unknown>
  policy_decision?: { decision: string; rule_id: string } | null
  justification: string
  prev_hash: string
  entry_hash: string
}

export interface Dashboard {
  generated_at: string
  event: {
    mode: string
    source: string
    query?: string
    errors?: string[]
    fetched_at?: string
    event?: { title: string; url: string; source: string; published_at: string; summary?: string }
    scenario_id?: string
    name?: string
    false_alarm?: boolean
    provenance: string
    signal_preview?: Signal
    fallback_reason?: string
  }
  signal: Signal | null
  impact: Impact | null
  stand_down: boolean
  map: { ports: Port[]; zones: Zone[]; plants: Plant[] }
  graph: { nodes: Array<{ id: string; data: { label: string; kind: string; props: Record<string, unknown> }; position: { x: number; y: number }; style?: Record<string, string> }>; edges: Array<{ id: string; source: string; target: string; label: string }> }
  options: RecoveryOption[]
  portfolios: Portfolio[]
  selected_portfolio: Portfolio | null
  negotiations: Negotiation[]
  policy: PolicyDecision[]
  actions: Action[]
  approved_po: { created: boolean; po_id?: string; amount?: number; path?: string; reason?: string; approval_id?: string | null }
  pending_approval: string | null
  approvals: Approval[]
  audit: AuditEntry[]
  audit_verified: boolean
  benchmark: BenchmarkReport | Record<string, never>
  provenance: Record<string, unknown>
  faults: Record<string, unknown>
}

export interface BenchmarkSummary {
  scenarios: number
  false_alarm_accuracy: number
  impact_accuracy: number
  impact_jaccard: number
  stockout_mae_days: number
  agent_cost: number
  always_expedite_cost: number
  rule_based_cost: number
  cost_vs_always_pct: number
  cost_vs_rule_pct: number
  agent_service: number
  always_expedite_service: number
  rule_based_service: number
  policy_violations: number
  negotiation_savings_pct?: number | null
  negotiation_dollar_savings?: number
  negotiated_deals?: number
  created_pos?: number
}

export interface BenchmarkReport {
  seeds?: number[]
  per_seed?: BenchmarkSummary[]
  aggregate?: BenchmarkSummary
}
