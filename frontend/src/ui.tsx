import type { ReactNode } from 'react'

export function Money({ value, compact = false }: { value?: number | null; compact?: boolean }) {
  if (value === null || value === undefined) return <span className="muted">—</span>
  if (compact && Math.abs(value) >= 1_000_000) return <>${(value / 1_000_000).toFixed(2)}M</>
  if (compact && Math.abs(value) >= 1_000) return <>${(value / 1_000).toFixed(0)}k</>
  return <>${value.toLocaleString(undefined, { maximumFractionDigits: 0 })}</>
}

export function Pct({ value, digits = 1 }: { value?: number | null; digits?: number }) {
  if (value === null || value === undefined) return <span className="muted">—</span>
  return <>{(value * 100).toFixed(digits)}%</>
}

export function Badge({ children, tone = 'slate' }: { children: ReactNode; tone?: string }) {
  return <span className={`badge badge-${tone}`}>{children}</span>
}

export function Card({ title, subtitle, right, children, className = '' }: {
  title?: ReactNode; subtitle?: ReactNode; right?: ReactNode; children: ReactNode; className?: string
}) {
  return (
    <section className={`card ${className}`}>
      {(title || right) && (
        <header className="card-head">
          <div>
            {title && <h2>{title}</h2>}
            {subtitle && <p className="sub">{subtitle}</p>}
          </div>
          {right && <div>{right}</div>}
        </header>
      )}
      <div className="card-body">{children}</div>
    </section>
  )
}

export function Empty({ children }: { children: ReactNode }) {
  return <div className="empty">{children}</div>
}

export function shortDate(value?: string | null) {
  if (!value) return '—'
  return new Date(value).toLocaleDateString(undefined, { month: 'short', day: 'numeric' })
}
