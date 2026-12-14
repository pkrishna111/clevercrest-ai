import { Link } from 'react-router-dom'
import { FileUp } from 'lucide-react'
import type { GetDocumentsResult } from '../../../../app/documents/documentsApi'
import { routePaths } from '../../../../app/router/routes'
import { Badge, StatusChip } from '../../../../components/ui'
import { DashboardWidgetShell } from '../DashboardWidgetShell'
import { formatRelativeTime, type WidgetSlice } from '../../types'

export interface MySubmissionsWidgetProps {
  slice: WidgetSlice<Extract<GetDocumentsResult, { kind: 'success' }>>
  canUpload: boolean
  canViewDocuments: boolean
}

export function MySubmissionsWidget({
  slice,
  canUpload,
  canViewDocuments,
}: MySubmissionsWidgetProps) {
  const entries = slice.data?.documents ?? []
  const total = slice.data?.total ?? entries.length

  if (!canUpload && slice.status === 'success' && entries.length === 0) {
    return null
  }

  return (
    <DashboardWidgetShell
      eyebrow="Contributions"
      title="My Document Submissions"
      status={slice.status}
      badge={
        slice.status === 'success' ? (
          <Badge tone="neutral" variant="subtle" size="sm">
            {total} total
          </Badge>
        ) : undefined
      }
      isEmpty={entries.length === 0}
      emptyTitle="No submissions yet"
      emptyDescription="Documents you upload will show their review and publishing status here."
      emptyIcon={<FileUp size={24} />}
      emptyAction={
        canUpload ? (
          <Link to={routePaths.documentUpload} className="cc-btn cc-btn-primary cc-btn-sm">
            Upload Document
          </Link>
        ) : undefined
      }
      routePath={canViewDocuments ? routePaths.documents : undefined}
      routeLabel={canViewDocuments ? 'View All Documents' : undefined}
      errorMessage={slice.errorMessage}
    >
      <ul className="cc-dash-list" aria-label="My submitted documents">
        {entries.slice(0, 5).map((entry) => (
          <li key={entry.document.id} className="cc-dash-list-item">
            <div className="cc-dash-list-main">
              {canViewDocuments ? (
                <Link
                  to={`/app/documents/${entry.document.id}`}
                  className="cc-dash-list-title cc-dash-list-link"
                >
                  {entry.document.name}
                </Link>
              ) : (
                <p className="cc-dash-list-title">{entry.document.name}</p>
              )}
              <p className="cc-dash-list-meta">
                {entry.collectionName} &middot; {entry.document.version} &middot;{' '}
                {formatRelativeTime(entry.raw?.updated_at ?? entry.document.updatedAt)}
              </p>
            </div>
            <div className="cc-dash-list-aside">
              <StatusChip status={entry.raw?.approval_status ?? entry.document.status} />
            </div>
          </li>
        ))}
      </ul>
    </DashboardWidgetShell>
  )
}
