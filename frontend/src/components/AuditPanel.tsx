import type { Dashboard } from '../types'
import { Badge, Card, Empty } from '../ui'

export default function AuditPanel({ data }: { data: Dashboard }) {
  const entries = [...data.audit].reverse()
  return (
    <div className="stack">
      <Card title="Append-only audit log" subtitle="Hash-chained; every ERP mutation, policy denial and escalation"
        right={<Badge tone={data.audit_verified ? 'green' : 'red'}>{data.audit_verified ? 'chain verified' : 'CHAIN INVALID'}</Badge>}>
        {entries.length === 0 ? <Empty>No audit entries.</Empty> : (
          <table className="audit-table">
            <thead><tr><th>Seq</th><th>Action</th><th>Actor</th><th>Policy</th><th>Justification</th><th>Hash</th></tr></thead>
            <tbody>
              {entries.map((e) => (
                <tr key={e.entry_id}>
                  <td>{e.seq}</td>
                  <td><code>{e.action}</code></td>
                  <td>{e.actor}</td>
                  <td>{e.policy_decision ? <Badge tone={e.policy_decision.decision === 'ALLOW' ? 'green' : e.policy_decision.decision === 'ESCALATE' ? 'amber' : 'red'}>{e.policy_decision.decision}</Badge> : <span className="muted">—</span>}</td>
                  <td>{e.justification}</td>
                  <td><code className="hash" title={e.entry_hash}>{e.entry_hash.slice(0, 10)}…</code></td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Card>
    </div>
  )
}
