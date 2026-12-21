import { Circle, CircleMarker, MapContainer, TileLayer, Tooltip } from 'react-leaflet'
import type { Dashboard } from '../types'
import { Badge, Card, Money, Pct, shortDate } from '../ui'

export default function ControlTower({ data }: { data: Dashboard }) {
  const signal = data.signal
  const impact = data.impact
  const approved = data.approved_po
  return (
    <div className="stack">
      <div className="kpis">
        <div className="kpi"><span>Affected orders</span><strong>{impact?.affected_orders.length ?? 0}</strong></div>
        <div className="kpi"><span>Revenue at risk</span><strong><Money value={impact?.revenue_at_risk ?? 0} compact /></strong></div>
        <div className="kpi"><span>Actions taken</span><strong>{data.actions.length}</strong></div>
        <div className="kpi"><span>Approved PO</span><strong>{approved.po_id ?? '—'}</strong></div>
        <div className="kpi"><span>Pending approvals</span><strong>{data.approvals.filter((a) => a.status === 'pending').length}</strong></div>
      </div>

      <div className="split">
        <Card title="Global exposure" subtitle="Ports (real UN/LOCODE) and disruption zones" className="map-card">
          <div className="map-wrap">
            <MapContainer center={[22, 8]} zoom={2} minZoom={2} scrollWheelZoom style={{ height: '100%' }}>
              <TileLayer
                attribution='&copy; OpenStreetMap &copy; CARTO'
                url="https://{s}.basemaps.cartocdn.com/dark_all/{z}/{x}/{y}{r}.png"
              />
              {data.map.zones.map((z) => (
                <Circle key={z.port_id} center={[z.lat, z.lon]} radius={z.radius_km * 1000}
                  pathOptions={{ color: '#ef4444', fillColor: '#ef4444', fillOpacity: 0.14, weight: 1.5 }}>
                  <Tooltip>{z.port_id} · severity {(z.severity * 100).toFixed(0)}</Tooltip>
                </Circle>
              ))}
              {data.map.ports.map((p) => (
                <CircleMarker key={p.port_id} center={[p.lat, p.lon]} radius={p.disrupted ? 8 : 5}
                  pathOptions={{ color: p.disrupted ? '#f87171' : '#22d3ee', fillColor: p.disrupted ? '#ef4444' : '#0e7490', fillOpacity: 0.9 }}>
                  <Tooltip>{p.name} ({p.port_id}) · {p.country}
                    {p.disrupted ? ' · DISRUPTED' : ''} · congestion {p.congestion_index}</Tooltip>
                </CircleMarker>
              ))}
              {data.map.plants.map((pl) => (
                <CircleMarker key={pl.plant_id} center={[pl.lat, pl.lon]} radius={6}
                  pathOptions={{ color: '#fda4af', fillColor: '#be123c', fillOpacity: 0.95 }}>
                  <Tooltip>{pl.name} · {pl.city}, {pl.state}</Tooltip>
                </CircleMarker>
              ))}
            </MapContainer>
          </div>
          <div className="legend-row">
            <span><i className="dot port" /> port</span>
            <span><i className="dot hit" /> disrupted</span>
            <span><i className="dot plant" /> plant</span>
          </div>
        </Card>

        <div className="stack">
          <Card title="Event assessment" subtitle={data.event.provenance}
            right={<Badge tone={signal?.stand_down ? 'green' : 'red'}>{signal?.event_type ?? 'n/a'}</Badge>}>
            {signal ? (
              <div className="signal">
                <p>{signal.rationale}</p>
                <dl className="facts">
                  <div><dt>Ports</dt><dd>{signal.ports.join(', ') || '—'}</dd></div>
                  <div><dt>Countries</dt><dd>{signal.countries.join(', ') || '—'}</dd></div>
                  <div><dt>Credibility</dt><dd>{signal.credibility.toFixed(2)}</dd></div>
                  <div><dt>Confidence</dt><dd>{signal.confidence.toFixed(2)}</dd></div>
                  <div><dt>Conflicting reports</dt><dd>{signal.conflicting ? 'yes' : 'no'}</dd></div>
                  <div><dt>Clusters</dt><dd>{signal.clusters.length}</dd></div>
                </dl>
                {signal.clusters.map((c) => (
                  <div className="cluster" key={c.cluster_id}>
                    <Badge tone={c.conflicting ? 'amber' : c.resolved ? 'green' : 'slate'}>{c.cluster_id}</Badge>
                    <span>severity {(c.severity * 100).toFixed(0)} · credibility {(c.credibility * 100).toFixed(0)}</span>
                    <p>{c.rationale}</p>
                  </div>
                ))}
                {data.event.errors && data.event.errors.length > 0 && (
                  <p className="warn">Feed fallbacks: {data.event.errors.join('; ')}</p>
                )}
              </div>
            ) : <p className="muted">No signal.</p>}
          </Card>

          <Card title="Recovery outcome" subtitle="Policy-checked actions against the mock ERP/TMS">
            <dl className="facts">
              <div><dt>Plan</dt><dd>{data.selected_portfolio?.strategy ?? 'stand down'}</dd></div>
              <div><dt>Plan cost</dt><dd><Money value={data.selected_portfolio?.total_cost ?? 0} /></dd></div>
              <div><dt>Service score</dt><dd><Pct value={data.selected_portfolio?.service_score ?? 0} /></dd></div>
              <div><dt>Approved PO</dt><dd>{approved.po_id ?? '—'} {approved.path ? <span className="muted">({approved.path})</span> : null}</dd></div>
              <div><dt>Pending approval</dt><dd>{data.pending_approval ?? '—'}</dd></div>
            </dl>
            <div className="actions-mini">
              {data.actions.slice(0, 6).map((a) => (
                <div key={a.action_id} className="action-row">
                  <Badge tone={a.status === 'executed' ? 'green' : a.status === 'escalated' ? 'amber' : 'red'}>{a.status}</Badge>
                  <span>{a.kind}</span>
                  <code>{a.po_id}</code>
                  <strong><Money value={a.amount} compact /></strong>
                </div>
              ))}
              {data.actions.length > 6 && <p className="muted">+{data.actions.length - 6} more actions</p>}
            </div>
          </Card>
        </div>
      </div>

      <Card title="Orders at risk" subtitle="Graph-derived, sorted by due date">
        {impact && impact.affected_orders.length > 0 ? (
          <table>
            <thead><tr><th>PO</th><th>Supplier</th><th>Part</th><th>Plant</th><th>Port</th><th>Qty</th><th>Value</th><th>Due</th><th>Projected</th><th>Delay</th></tr></thead>
            <tbody>
              {impact.affected_orders.slice(0, 14).map((o) => (
                <tr key={o.po_id}>
                  <td><code>{o.po_id}</code></td><td>{o.supplier_id}</td><td>{o.part_id}</td>
                  <td>{o.plant_id}</td><td>{o.port_id}</td><td>{o.qty}</td>
                  <td><Money value={o.value} compact /></td><td>{shortDate(o.due_date)}</td>
                  <td>{shortDate(o.projected_arrival)}</td><td>{o.delay_days}d</td>
                </tr>
              ))}
            </tbody>
          </table>
        ) : <p className="muted">No orders affected.</p>}
      </Card>
    </div>
  )
}
