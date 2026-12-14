import type { ReactNode } from 'react'
import { Link } from 'react-router-dom'
import { TrendingUp, TrendingDown } from 'lucide-react'

export interface StatCardDelta {
  sign: 'up' | 'down'
  value: number | string
  period: string
}

export interface StatCardLink {
  label: string
  routePath: string
}

export interface StatCardProps {
  id: string
  cardIndex?: string
  eyebrow: string
  label: string
  value: number | string
  summary: string
  delta?: StatCardDelta
  link?: StatCardLink
  icon?: ReactNode
  className?: string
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
  icon,
  className = '',
}: StatCardProps) {
  const formattedValue = typeof value === 'number' ? value.toLocaleString() : value

  return (
    <article className={`foundation-card stat-card cc-stat-card ${className}`.trim()} aria-labelledby={`stat-${id}`}>
      <div className="stat-card-top cc-stat-card-head">
        <div style={{ display: 'flex', alignItems: 'center', gap: 'var(--space-2)' }}>
          {cardIndex && <span className="card-index cc-stat-card-index">{cardIndex}</span>}
          <p className="eyebrow cc-stat-card-eyebrow">{eyebrow}</p>
        </div>
        {icon && <span className="cc-stat-card-icon" aria-hidden="true">{icon}</span>}
      </div>

      <h2 className="stat-card-title cc-stat-card-title" id={`stat-${id}`}>
        {label}
      </h2>

      <p className="stat-card-value cc-stat-card-value" aria-label={`${label}: ${formattedValue}`}>
        {formattedValue}
      </p>

      <p className="stat-card-summary cc-stat-card-summary">{summary}</p>

      {(delta || link) && (
        <div className="stat-card-foot cc-stat-card-foot">
          {delta && (
            <p className={`stat-delta stat-delta-${delta.sign} cc-stat-delta cc-stat-delta-${delta.sign}`}>
              {delta.sign === 'up' ? <TrendingUp size={13} aria-hidden="true" /> : <TrendingDown size={13} aria-hidden="true" />}
              <span>{delta.sign === 'up' ? '+' : '−'}{delta.value}&nbsp;{delta.period}</span>
            </p>
          )}

          {link && (
            <Link className="stat-card-link cc-stat-card-link" to={link.routePath} aria-label={`${link.label} for ${label}`}>
              {link.label} →
            </Link>
          )}
        </div>
      )}
    </article>
  )
}
