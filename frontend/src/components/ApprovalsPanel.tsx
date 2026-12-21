import { useEffect, useState } from 'react'
import { getJson, postJson } from '../api'
import type { Approval, Dashboard } from '../types'
import { Badge, Card, Money } from '../ui'

export default function ApprovalsPanel({ data }: { data: Dashboard }) {
  const [approvals, setApprovals] = useState<Approval[]>(data.approvals)
  const [busy, setBusy] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => { setApprovals(data.approvals) }, [data])

  async function decide(id: string, approve: boolean) {
    setBusy(id); setError(null)
    try {
      await postJson(`/api/approvals/${id}/decide`, { approve, decided_by: 'frontend_user' })
      setApprovals(await getJson<Approval[]>('/api/approvals'))
    } catch (e) {
      setError(String(e))
    } finally { setBusy(null) }
  }

  const pending = approvals.filter((a) => a.status === 'pending')
  const decided = approvals.filter((a) => a.status !== 'pending')
  return (
    <div className="stack">
      <div className="kpis">
        <div className="kpi"><span>Pending</span><strong>{pending.length}</strong></div>
        <div className="kpi"><span>Approved</span><strong>{approvals.filter((a) => a.status === 'approved').length}</strong></div>
        <div className="kpi"><span>Rejected</span><strong>{approvals.filter((a) => a.status === 'rejected').length}</strong></div>
        <div className="kpi"><span>New PO</span><strong>{data.approved_po.po_id ?? '—'}</strong></div>
      </div>

      {data.approved_po.created && (
        <Card title="Purchase order executed" subtitle={data.approved_po.path}>
          <div className="po-hero">
            <div><span>PO</span><strong>{data.approved_po.po_id}</strong></div>
            <div><span>Amount</span><strong><Money value={data.approved_po.amount ?? 0} /></strong></div>
            <div><span>Approval</span><strong>{data.approved_po.approval_id ?? 'auto (policy)'}</strong></div>
          </div>
        </Card>
      )}

      <Card title="Approval inbox" subtitle="Actions above the agent's spend limit require a human decision">
        {error && <p className="warn">{error}</p>}
        {pending.length === 0 && <p className="muted">No pending approvals.</p>}
        <div className="approval-list">
          {pending.map((a) => (
            <div key={a.approval_id} className="approval">
              <div className="approval-main">
                <header>
                  <Badge tone="amber">{a.policy_rule}</Badge>
                  <code>{a.approval_id}</code>
                  <span className="muted">{a.action_type} · {a.po_id}</span>
                </header>
                <h3><Money value={a.amount} /> to {a.vendor_id} <span className="muted">({a.country})</span></h3>
                <p>{a.justification}</p>
              </div>
              <div className="approval-actions">
                <button className="approve" disabled={busy === a.approval_id} onClick={() => decide(a.approval_id, true)}>Approve</button>
                <button className="reject" disabled={busy === a.approval_id} onClick={() => decide(a.approval_id, false)}>Reject</button>
              </div>
            </div>
          ))}
        </div>
      </Card>

      <Card title="Decision history">
        {decided.length === 0 ? <p className="muted">No decisions yet.</p> : (
          <table>
            <thead><tr><th>Approval</th><th>PO</th><th>Amount</th><th>Status</th><th>Decided by</th><th>Rule</th></tr></thead>
            <tbody>
              {decided.map((a) => (
                <tr key={a.approval_id}>
                  <td><code>{a.approval_id}</code></td><td>{a.po_id}</td>
                  <td><Money value={a.amount} /></td>
                  <td><Badge tone={a.status === 'approved' ? 'green' : 'red'}>{a.status}</Badge></td>
                  <td>{a.decided_by ?? '—'}</td><td>{a.policy_rule}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Card>
    </div>
  )
}
