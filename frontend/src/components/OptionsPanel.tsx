import type { Dashboard } from '../types'
import { Badge, Card, Money, Pct } from '../ui'

const KIND_TONE: Record<string, string> = {
  expedite: 'amber', reroute: 'cyan', alt_supplier: 'violet', reallocate: 'green', do_nothing: 'slate',
}

export default function OptionsPanel({ data }: { data: Dashboard }) {
  const selectedIds = new Set(data.selected_portfolio?.option_ids ?? [])
  const selected = data.options.filter((o) => selectedIds.has(o.option_id))
  const shortlist = data.options.filter((o) => !selectedIds.has(o.option_id))
  return (
    <div className="stack">
      <Card title="Pareto portfolio comparison" subtitle="Cost, delay and risk trade-offs from the MILP + heuristic pool"
        right={<Badge tone="green">selected: {data.selected_portfolio?.strategy ?? 'none'}</Badge>}>
        {data.portfolios.length ? (
          <table>
            <thead><tr><th>Strategy</th><th>Cost</th><th>Lateness</th><th>Risk</th><th>Service</th><th>Pareto</th><th>Selected</th></tr></thead>
            <tbody>
              {data.portfolios.map((p) => (
                <tr key={p.strategy} className={p.strategy === data.selected_portfolio?.strategy ? 'selected-row' : ''}>
                  <td>{p.strategy}</td>
                  <td><Money value={p.total_cost} /></td>
                  <td>{p.total_delay.toFixed(0)}d</td>
                  <td>{p.avg_risk.toFixed(3)}</td>
                  <td><Pct value={p.service_score} /></td>
                  <td>{p.pareto ? <Badge tone="green">Pareto</Badge> : <span className="muted">dominated</span>}</td>
                  <td>{p.strategy === data.selected_portfolio?.strategy ? <Badge tone="amber">✓</Badge> : ''}</td>
                </tr>
              ))}
            </tbody>
          </table>
        ) : <p className="muted">No portfolios (stand-down).</p>}
      </Card>

      <Card title="Executing plan" subtitle={`${selected.length} option(s) in the selected portfolio`}>
        <div className="option-grid">
          {selected.map((o) => (
            <div key={o.option_id} className="option-card">
              <header><Badge tone={KIND_TONE[o.kind] ?? 'slate'}>{o.kind}</Badge><code>{o.po_id}</code></header>
              <h3>{o.label}</h3>
              <div className="option-metrics">
                <span>cost <strong><Money value={o.cost} compact /></strong></span>
                <span>delay <strong>{o.delay_days.toFixed(0)}d</strong></span>
                <span>risk <strong>{o.risk.toFixed(2)}</strong></span>
                <span>lateness <strong>{o.lateness_days.toFixed(0)}d</strong></span>
              </div>
              <footer>
                {o.on_time ? <Badge tone="green">on time</Badge> : <Badge tone="red">late</Badge>}
                {o.supplier_id && <span className="muted">{o.supplier_id} · {o.country_code}</span>}
              </footer>
            </div>
          ))}
          {!selected.length && <p className="muted">No options selected.</p>}
        </div>
      </Card>

      {shortlist.length > 0 && (
        <Card title="Alternate shortlist" subtitle="Negotiated alternates not in the executing plan">
          <div className="option-grid">
            {shortlist.slice(0, 8).map((o) => (
              <div key={o.option_id} className="option-card dim">
                <header><Badge tone={KIND_TONE[o.kind] ?? 'slate'}>{o.kind}</Badge><code>{o.po_id}</code></header>
                <h3>{o.label}</h3>
                <div className="option-metrics">
                  <span>cost <strong><Money value={o.cost} compact /></strong></span>
                  <span>delay <strong>{o.delay_days.toFixed(0)}d</strong></span>
                  <span>risk <strong>{o.risk.toFixed(2)}</strong></span>
                </div>
              </div>
            ))}
          </div>
        </Card>
      )}

      <Card title="Policy decisions" subtitle="Spend limits, approved vendors, sanctions, escalation">
        {data.policy.length ? (
          <table>
            <thead><tr><th>Decision</th><th>Rule</th><th>Amount</th><th>Vendor</th><th>Country</th><th>Reasons</th></tr></thead>
            <tbody>
              {data.policy.map((p, i) => (
                <tr key={i}>
                  <td><Badge tone={p.decision === 'ALLOW' ? 'green' : p.decision === 'ESCALATE' ? 'amber' : 'red'}>{p.decision}</Badge></td>
                  <td><code>{p.rule_id}</code></td><td><Money value={p.amount} /></td>
                  <td>{p.vendor_id ?? '—'}</td><td>{p.country ?? '—'}</td>
                  <td>{p.reasons.join(' ')}</td>
                </tr>
              ))}
            </tbody>
          </table>
        ) : <p className="muted">No policy decisions.</p>}
      </Card>
    </div>
  )
}
