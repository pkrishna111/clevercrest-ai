import type { ReactNode } from 'react'
import { Link } from 'react-router-dom'
import { ArrowRight } from 'lucide-react'
import { Alert, Card, EmptyState, Skeleton } from '../../../components/ui'
import type { WidgetLoadStatus } from '../types'

export interface DashboardWidgetShellProps {
  title: string
  eyebrow: string
  status: WidgetLoadStatus
  badge?: ReactNode
  routePath?: string
  routeLabel?: string
  isEmpty?: boolean
  emptyTitle?: string
  emptyDescription?: string
  emptyIcon?: ReactNode
  emptyAction?: ReactNode
  errorTitle?: string
  errorMessage?: string
  children: ReactNode
}

export function DashboardWidgetShell({
  title,
  eyebrow,
  status,
  badge,
  routePath,
  routeLabel,
  isEmpty = false,
  emptyTitle = 'No items yet',
  emptyDescription,
  emptyIcon,
  emptyAction,
  errorTitle = 'Unable to load widget',
  errorMessage = 'This section is temporarily unavailable. Other workspace sections remain active.',
  children,
}: DashboardWidgetShellProps) {
  if (status === 'idle' || status === 'forbidden') {
    return null
  }

  const header = (
    <div className="cc-dash-widget-head">
      <div>
        <p className="eyebrow cc-dash-widget-eyebrow">{eyebrow}</p>
        <h2 className="cc-dash-widget-title">{title}</h2>
      </div>
      {badge && <div className="cc-dash-widget-badge">{badge}</div>}
    </div>
  )

  const footer =
    routePath && routeLabel ? (
      <div className="cc-dash-widget-foot">
        <Link to={routePath} className="cc-dash-widget-link">
          <span>{routeLabel}</span>
          <ArrowRight size={14} />
        </Link>
      </div>
    ) : undefined

  return (
    <Card className="cc-dash-widget-card" header={header} footer={footer} padding="md">
      {status === 'loading' ? (
        <div className="cc-dash-widget-skeletons" aria-label={`Loading ${title}`}>
          <Skeleton width="100%" height="2.75rem" variant="rectangular" />
          <Skeleton width="100%" height="2.75rem" variant="rectangular" />
          <Skeleton width="85%" height="2.75rem" variant="rectangular" />
        </div>
      ) : status === 'error' ? (
        <Alert tone="error" title={errorTitle}>
          {errorMessage}
        </Alert>
      ) : isEmpty ? (
        <EmptyState
          className="cc-dash-widget-empty"
          title={emptyTitle}
          description={emptyDescription}
          icon={emptyIcon}
          action={emptyAction}
          showCrestMark={!emptyIcon}
        />
      ) : (
        children
      )}
    </Card>
  )
}
