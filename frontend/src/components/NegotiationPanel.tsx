import { useState } from 'react'
import type { Dashboard } from '../types'
import { Badge, Card, Empty, Money, Pct } from '../ui'

export default function NegotiationPanel({ data }: { data: Dashboard }) {
  const [idx, setIdx] = useState(0)
  const negotiations = data.negotiations
  if (!negotiations.length) {
    return <Empty>No negotiations ran for this event. Alternate-supplier shortlists drive the negotiator.</Empty>
  }
  const neg = negotiations[Math.min(idx, negotiations.length - 1)]
  return (
    <div className="stack">
      <div className="neg-tabs">
        {negotiations.map((n, i) => (
          <button key={`${n.po_id}-${i}`} className={i === idx ? 'active' : ''} onClick={() => setIdx(i)}>
            {n.supplier_id}<span>{n.personality}</span>
            {n.agreed ? <Badge tone="green">deal</Badge> : <Badge tone={n.timeout ? 'red' : 'slate'}>{n.timeout ? 'timeout' : 'no deal'}</Badge>}
          </button>
        ))}
      </div>

      <Card title={`Negotiation ${neg.po_id} · ${neg.supplier_id}`}
        subtitle={`${neg.rounds} rounds · ${neg.personality} personality`}
        right={neg.agreed ? <Badge tone="green">agreed at <Money value={neg.final_price} />/unit</Badge> : <Badge tone="red">no agreement</Badge>}>
        <div className="neg-stats">
          <div><span>Supplier opening ask</span><strong><Money value={neg.opening_ask} /></strong></div>
          <div><span>Buyer opening offer</span><strong><Money value={neg.opening_offer} /></strong></div>
          <div><span>Reservation price</span><strong><Money value={neg.reservation_price} /></strong></div>
          <div><span>Savings vs opening ask</span><strong className={neg.savings_pct >= 0 ? 'good' : 'bad'}><Pct value={neg.savings_pct} /></strong></div>
        </div>
        {neg.timeout && <p className="warn">Supplier stopped responding; negotiation aborted.</p>}
        <div className="transcript">
          {neg.transcript.map((t, i) => (
            <div key={i} className={`bubble ${t.speaker}`}>
              <header>
                <strong>{t.speaker}</strong>
                <span>round {t.round}</span>
                {t.unit_price != null && <code><Money value={t.unit_price} />/unit</code>}
                {t.delivery_date && <span className="muted">delivery {t.delivery_date}</span>}
              </header>
              <p>{t.message}</p>
            </div>
          ))}
        </div>
        <p className="muted">{neg.rationale}</p>
      </Card>
    </div>
  )
}
