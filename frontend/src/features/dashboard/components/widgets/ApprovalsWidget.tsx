import { Link } from 'react-router-dom'
import { CheckSquare } from 'lucide-react'
import type { GetApprovalQueueResult } from '../../../approval-queue/approvalQueueApi'
import { routePaths } from '../../../../app/router/routes'
import { Badge, StatusChip } from '../../../../components/ui'
import { DashboardWidgetShell } from '../DashboardWidgetShell'
import { formatRelativeTime, type WidgetSlice } from '../../types'

export interface ApprovalsWidgetProps {
  slice: WidgetSlice<Extract<GetApprovalQueueResult, { kind: 'success' }>>
}

export function ApprovalsWidget({ slice }: ApprovalsWidgetProps) {
  const items = slice.data?.items ?? []
  const total = slice.data?.total ?? 0

  return (
    <DashboardWidgetShell
      eyebrow="Governance Queue"
      title="Pending Approvals"
      status={slice.status}
      badge={
        slice.status === 'success' ? (
          <Badge tone={total > 0 ? 'warning' : 'success'} variant="subtle" size="sm">
            {total} pending
          </Badge>
        ) : undefined
      }
      isEmpty={items.length === 0}
      emptyTitle="Approval queue is clear"
      emptyDescription="All submitted document versions have been reviewed."
      emptyIcon={<CheckSquare size={24} />}
      routePath={routePaths.approvalQueue}
      routeLabel="Open Approval Queue"
      errorMessage={slice.errorMessage}
    >
      <ul className="cc-dash-list" aria-label="Pending document reviews">
        {items.slice(0, 5).map((item) => (
          <li key={item.documentId} className="cc-dash-list-item">
            <div className="cc-dash-list-main">
              <Link
                to={`/app/approval-queue/${item.documentId}`}
                className="cc-dash-list-title cc-dash-list-link"
              >
                {item.documentName}
              </Link>
              <p className="cc-dash-list-meta">
                {item.collectionName} &middot; Submitted by {item.uploaderName} &middot;{' '}
                {formatRelativeTime(item.submittedAt)}
              </p>
            </div>
            <div className="cc-dash-list-aside">
              <StatusChip status={item.status} />
            </div>
          </li>
        ))}
      </ul>
    </DashboardWidgetShell>
  )
}
