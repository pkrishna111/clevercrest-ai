import { ScrollText } from 'lucide-react'
import type { GetAuditEventsResult } from '../../../audit-logs/auditLogsApi'
import { auditResourceTypeLabel } from '../../../audit-logs/auditLogsApi'
import { routePaths } from '../../../../app/router/routes'
import { Badge } from '../../../../components/ui'
import { DashboardWidgetShell } from '../DashboardWidgetShell'
import { formatRelativeTime, type WidgetSlice } from '../../types'

export interface AuditActivityWidgetProps {
  slice: WidgetSlice<Extract<GetAuditEventsResult, { kind: 'success' }>>
}

export function AuditActivityWidget({ slice }: AuditActivityWidgetProps) {
  const events = slice.data?.events ?? []
  const total = slice.data?.total ?? 0

  return (
    <DashboardWidgetShell
      eyebrow="Compliance Trail"
      title="Recent Audit Activity"
      status={slice.status}
      badge={
        slice.status === 'success' ? (
          <Badge tone="neutral" variant="subtle" size="sm">
            {total.toLocaleString()} recorded
          </Badge>
        ) : undefined
      }
      isEmpty={events.length === 0}
      emptyTitle="No audit events yet"
      emptyDescription="Security, governance, and administrative events will appear here."
      emptyIcon={<ScrollText size={24} />}
      routePath={routePaths.auditLogs}
      routeLabel="View Full Audit Log"
      errorMessage={slice.errorMessage}
    >
      <ul className="cc-dash-list" aria-label="Recent audit log events">
        {events.slice(0, 5).map((ev) => (
          <li key={ev.id} className="cc-dash-list-item">
            <div className="cc-dash-list-main">
              <p className="cc-dash-list-title">
                <strong>{ev.actorName}</strong> &middot; {ev.action}
              </p>
              <p className="cc-dash-list-meta">
                {auditResourceTypeLabel(ev.resourceType)}: {ev.resourceName} &middot;{' '}
                {formatRelativeTime(ev.occurredAt)}
              </p>
            </div>
            <div className="cc-dash-list-aside">
              <Badge tone="neutral" variant="outline" size="sm">
                {auditResourceTypeLabel(ev.resourceType)}
              </Badge>
            </div>
          </li>
        ))}
      </ul>
    </DashboardWidgetShell>
  )
}
