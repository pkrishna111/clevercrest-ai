import { Link } from 'react-router-dom'
import { UserCheck } from 'lucide-react'
import type { ListAccessRequestsResult } from '../../../access-requests/accessRequestsApi'
import { routePaths } from '../../../../app/router/routes'
import { Badge, StatusChip } from '../../../../components/ui'
import { DashboardWidgetShell } from '../DashboardWidgetShell'
import { formatRelativeTime, type WidgetSlice } from '../../types'

export interface AccessRequestsWidgetProps {
  slice: WidgetSlice<Extract<ListAccessRequestsResult, { kind: 'success' }>>
  canManageCollections: boolean
}

export function AccessRequestsWidget({
  slice,
  canManageCollections,
}: AccessRequestsWidgetProps) {
  const requests = slice.data?.requests ?? []
  const pendingCount = slice.data?.pendingCount ?? requests.filter((req) => req.status === 'pending').length

  return (
    <DashboardWidgetShell
      eyebrow={canManageCollections ? 'Access Governance' : 'Knowledge Access'}
      title={canManageCollections ? 'Collection Access Requests' : 'My Access Requests'}
      status={slice.status}
      badge={
        slice.status === 'success' ? (
          <Badge tone={pendingCount > 0 ? 'warning' : 'neutral'} variant="subtle" size="sm">
            {pendingCount} pending
          </Badge>
        ) : undefined
      }
      isEmpty={requests.length === 0}
      emptyTitle={
        canManageCollections ? 'No access requests pending' : 'No access requests submitted'
      }
      emptyDescription={
        canManageCollections
          ? 'Collection access requests submitted by members will appear here for review.'
          : 'Need access to another department shelf? Submit a collection access request.'
      }
      emptyIcon={<UserCheck size={24} />}
      emptyAction={
        !canManageCollections ? (
          <Link to={routePaths.accessRequests} className="cc-btn cc-btn-secondary cc-btn-sm">
            Request Collection Access
          </Link>
        ) : undefined
      }
      routePath={routePaths.accessRequests}
      routeLabel={canManageCollections ? 'Review Access Requests' : 'Manage Access Requests'}
      errorMessage={slice.errorMessage}
    >
      <ul className="cc-dash-list" aria-label="Collection access requests">
        {requests.slice(0, 5).map((req) => (
          <li key={req.id} className="cc-dash-list-item">
            <div className="cc-dash-list-main">
              <p className="cc-dash-list-title">{req.collectionName}</p>
              <p className="cc-dash-list-meta">
                {canManageCollections ? `${req.requesterName} · ` : ''}
                {req.departmentName || 'Organization-wide'} &middot;{' '}
                {formatRelativeTime(req.createdAt)}
              </p>
            </div>
            <div className="cc-dash-list-aside">
              <StatusChip status={req.status} />
            </div>
          </li>
        ))}
      </ul>
    </DashboardWidgetShell>
  )
}
