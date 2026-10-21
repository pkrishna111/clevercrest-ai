import { Link } from 'react-router-dom'

export interface StatCardDelta {
  sign: 'up' | 'down'
  value: number
  period: string
}

export interface StatCardLink {
  label: string
  routePath: string
}

export interface StatCardProps {
  id: string
  cardIndex: string
  eyebrow: string
  label: string
  value: number
  summary: string
  delta?: StatCardDelta
  link?: StatCardLink
}

export function StatCard({
  id,
  cardIndex,
  eyebrow,
  label,
  value,
  summary,
  delta,
  link,
}: StatCardProps) {
  return (
    <article className="foundation-card stat-card" aria-labelledby={`stat-${id}`}>
      <div className="stat-card-top">
        <span className="card-index">{cardIndex}</span>
        <p className="eyebrow">{eyebrow}</p>
      </div>
      <h2 className="stat-card-title" id={`stat-${id}`}>{label}</h2>
      <p className="stat-card-value" aria-label={`${label}: ${value.toLocaleString()}`}>{value.toLocaleString()}</p>
      <p className="stat-card-summary">{summary}</p>
      <div className="stat-card-foot">
        {delta && (
          <p className={`stat-delta stat-delta-${delta.sign}`}>
            {delta.sign === 'up' ? '+' : '−'}{delta.value}&nbsp;{delta.period}
          </p>
        )}
        {link && (
          <Link className="stat-card-link" to={link.routePath} aria-label={`${link.label} for ${label}`}>
            {link.label} →
          </Link>
        )}
      </div>
    </article>
  )
}
