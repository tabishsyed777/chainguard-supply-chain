import { useEffect, useState } from 'react'
import { getJson } from '../api'
import type { BenchmarkReport, Dashboard } from '../types'
import { Card, Empty, Money, Pct } from '../ui'

export default function BenchmarkPanel({ data }: { data: Dashboard }) {
  const initial = data.benchmark as BenchmarkReport
  const [report, setReport] = useState<BenchmarkReport | null>(
    initial && initial.aggregate ? initial : null)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    if (report) return
    getJson<BenchmarkReport>('/api/benchmarks').then(setReport).catch((e) => setError(String(e)))
  }, [report])

  if (error) return <Empty>No benchmark report yet. Run <code>make eval</code> and refresh.</Empty>
  if (!report || !report.aggregate) return <Empty>Loading benchmark…</Empty>
  const a = report.aggregate
  return (
    <div className="stack">
      <div className="kpis">
        <div className="kpi"><span>Agent cost</span><strong><Money value={a.agent_cost} compact /></strong></div>
        <div className="kpi"><span>vs always expedite</span><strong className={a.cost_vs_always_pct <= 0 ? 'good' : 'bad'}>{a.cost_vs_always_pct >= 0 ? '+' : ''}{a.cost_vs_always_pct.toFixed(1)}%</strong></div>
        <div className="kpi"><span>vs rule-based</span><strong className={a.cost_vs_rule_pct <= 0 ? 'good' : 'bad'}>{a.cost_vs_rule_pct >= 0 ? '+' : ''}{a.cost_vs_rule_pct.toFixed(1)}%</strong></div>
        <div className="kpi"><span>Service level</span><strong><Pct value={a.agent_service} /></strong></div>
        <div className="kpi"><span>Impact accuracy</span><strong><Pct value={a.impact_accuracy} /></strong></div>
        <div className="kpi"><span>Policy violations</span><strong>{a.policy_violations}</strong></div>
      </div>

      <Card title="Agent vs baselines" subtitle={`Seeds ${(report.seeds ?? []).join(', ')} · ${a.scenarios} scenarios per seed`}>
        <table>
          <thead><tr><th>Metric</th><th>ChainGuard agent</th><th>Always expedite</th><th>Rule-based</th></tr></thead>
          <tbody>
            <tr><td>Total cost</td><td><Money value={a.agent_cost} /></td><td><Money value={a.always_expedite_cost} /></td><td><Money value={a.rule_based_cost} /></td></tr>
            <tr><td>Service level</td><td><Pct value={a.agent_service} /></td><td><Pct value={a.always_expedite_service} /></td><td><Pct value={a.rule_based_service} /></td></tr>
            <tr><td>Policy violations</td><td>{a.policy_violations}</td><td>—</td><td>—</td></tr>
            <tr><td>False-alarm handling</td><td><Pct value={a.false_alarm_accuracy} /></td><td>n/a</td><td>n/a</td></tr>
            <tr><td>Impact accuracy</td><td><Pct value={a.impact_accuracy} /></td><td>n/a</td><td>n/a</td></tr>
            <tr><td>Negotiation savings</td><td><Pct value={a.negotiation_savings_pct ?? null} /></td><td>n/a</td><td>n/a</td></tr>
            <tr><td>POs created</td><td>{a.created_pos ?? 0}</td><td>n/a</td><td>n/a</td></tr>
          </tbody>
        </table>
      </Card>

      {report.per_seed && (
        <Card title="Per-seed results">
          <table>
            <thead><tr><th>Seed</th><th>Agent</th><th>Always</th><th>Rule</th><th>Service</th><th>Impact acc.</th><th>False alarms</th><th>Negotiation</th></tr></thead>
            <tbody>
              {report.per_seed.map((s, i) => (
                <tr key={i}>
                  <td>{(report.seeds ?? [])[i] ?? i}</td>
                  <td><Money value={s.agent_cost} compact /></td>
                  <td><Money value={s.always_expedite_cost} compact /></td>
                  <td><Money value={s.rule_based_cost} compact /></td>
                  <td><Pct value={s.agent_service} /></td>
                  <td><Pct value={s.impact_accuracy} /></td>
                  <td><Pct value={s.false_alarm_accuracy} /></td>
                  <td><Pct value={s.negotiation_savings_pct ?? null} /></td>
                </tr>
              ))}
            </tbody>
          </table>
        </Card>
      )}
    </div>
  )
}
