import { useEffect, useState } from 'react'
import { getJson } from './api'
import type { Dashboard } from './types'
import ControlTower from './components/ControlTower'
import ImpactGraph from './components/ImpactGraph'
import OptionsPanel from './components/OptionsPanel'
import NegotiationPanel from './components/NegotiationPanel'
import ApprovalsPanel from './components/ApprovalsPanel'
import BenchmarkPanel from './components/BenchmarkPanel'
import AuditPanel from './components/AuditPanel'
import { Badge } from './ui'

const TABS = [
  { id: 'tower', label: 'Control tower' },
  { id: 'graph', label: 'Impact graph' },
  { id: 'options', label: 'Options' },
  { id: 'negotiation', label: 'Negotiation' },
  { id: 'approvals', label: 'Approvals' },
  { id: 'benchmark', label: 'Benchmark' },
  { id: 'audit', label: 'Audit log' },
]

export default function App() {
  const [data, setData] = useState<Dashboard | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [tab, setTab] = useState('tower')

  useEffect(() => {
    getJson<Dashboard>('/api/dashboard').then(setData).catch((e) => setError(String(e)))
  }, [])

  if (error) {
    return (
      <div className="boot">
        <h1>ChainGuard</h1>
        <p>Could not load the dashboard: {error}</p>
        <pre>make demo && make serve</pre>
      </div>
    )
  }
  if (!data) return <div className="boot"><div className="spinner" /> Loading control tower…</div>

  const signal = data.signal
  const pending = data.approvals.filter((a) => a.status === 'pending').length
  return (
    <div className="app">
      <header className="topbar">
        <div className="brand">
          <span className="brand-mark">CG</span>
          <div>
            <strong>ChainGuard</strong>
            <span className="brand-sub">supply-chain disruption response</span>
          </div>
        </div>
        <div className="event-strip">
          {data.stand_down
            ? <Badge tone="green">STAND DOWN</Badge>
            : <Badge tone="red">RESPONSE ACTIVE</Badge>}
          <Badge tone="slate">{data.event.mode === 'live' ? 'LIVE NEWS' : 'SCENARIO'}</Badge>
          {data.event.event && (
            <a className="event-link" href={data.event.event.url} target="_blank" rel="noreferrer">
              {data.event.event.title}
            </a>
          )}
          {!data.event.event && <span>{data.event.name ?? data.event.scenario_id}</span>}
        </div>
        <div className="severity">
          <span className="muted">severity</span>
          <div className="meter"><i style={{ width: `${Math.round((signal?.severity ?? 0) * 100)}%` }} /></div>
          <strong>{((signal?.severity ?? 0) * 100).toFixed(0)}</strong>
        </div>
      </header>

      <nav className="tabs">
        {TABS.map((t) => (
          <button key={t.id} className={tab === t.id ? 'active' : ''} onClick={() => setTab(t.id)}>
            {t.label}
            {t.id === 'approvals' && pending > 0 && <span className="pill">{pending}</span>}
          </button>
        ))}
      </nav>

      <main>
        {tab === 'tower' && <ControlTower data={data} />}
        {tab === 'graph' && <ImpactGraph data={data} />}
        {tab === 'options' && <OptionsPanel data={data} />}
        {tab === 'negotiation' && <NegotiationPanel data={data} />}
        {tab === 'approvals' && <ApprovalsPanel data={data} />}
        {tab === 'benchmark' && <BenchmarkPanel data={data} />}
        {tab === 'audit' && <AuditPanel data={data} />}
      </main>

      <footer className="footer">
        <span><i className="dot real" /> REAL public data</span>
        <span><i className="dot synthetic" /> SYNTHETIC generated layer</span>
        <span><i className="dot derived" /> DERIVED analysis</span>
        <span className="muted">Audit chain {data.audit_verified ? 'verified ✓' : 'INVALID ✗'}</span>
      </footer>
    </div>
  )
}
