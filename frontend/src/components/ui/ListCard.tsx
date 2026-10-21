import { Link } from 'react-router-dom'
import { StatusChip } from './StatusChip'

export interface ListCardItem {
  id: string | number
  title: string
  metadata?: string
  status?: string | null
}

export interface ListCardProps {
  eyebrow: string
  cardIndex: string
  title: string
  count: string
  items: ListCardItem[]
  routePath: string
  routeLabel: string
}

export function ListCard({
  eyebrow,
  cardIndex,
  title,
  count,
  items,
  routePath,
  routeLabel,
}: ListCardProps) {
  const headingId = `list-${eyebrow.toLowerCase()}-title`
  return (
    <section className="foundation-card list-card" aria-labelledby={headingId}>
      <div className="stat-card-top">
        <span className="card-index">{cardIndex}</span>
        <p className="eyebrow">{eyebrow}</p>
      </div>
      <div className="list-card-head">
        <h2 id={headingId} className="stat-card-title">{title}</h2>
        <p className="list-card-count">{count}</p>
      </div>
      <ul className="list-card-list" aria-label={title}>
        {items.map((item) => (
          <li key={item.id} className="list-card-item">
            <div>
              <p className="list-card-item-title">{item.title}</p>
              <p className="list-card-item-metadata">{item.metadata}</p>
            </div>
            {item.status ? <StatusChip status={item.status} /> : null}
          </li>
        ))}
      </ul>
      <div className="list-card-foot">
        <Link className="stat-card-link" to={routePath}>{routeLabel} →</Link>
      </div>
    </section>
  )
}
