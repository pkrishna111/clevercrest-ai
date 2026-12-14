import { Link } from 'react-router-dom'
import { FolderKanban } from 'lucide-react'
import type { CollectionSummary } from '../../../../app/collections/collectionsApi'
import { routePaths } from '../../../../app/router/routes'
import { Badge } from '../../../../components/ui'
import { DashboardWidgetShell } from '../DashboardWidgetShell'
import type { WidgetSlice } from '../../types'

export interface KnowledgeShelvesWidgetProps {
  slice: WidgetSlice<CollectionSummary[]>
  canManageCollections: boolean
}

export function KnowledgeShelvesWidget({
  slice,
  canManageCollections,
}: KnowledgeShelvesWidgetProps) {
  const collections = (slice.data ?? []).filter((col) => col.status === 'active')

  return (
    <DashboardWidgetShell
      eyebrow="Knowledge Base"
      title={canManageCollections ? 'Knowledge Collections' : 'Accessible Knowledge Shelves'}
      status={slice.status}
      badge={
        slice.status === 'success' ? (
          <Badge tone="brand" variant="subtle" size="sm">
            {collections.length} {collections.length === 1 ? 'shelf' : 'shelves'}
          </Badge>
        ) : undefined
      }
      isEmpty={collections.length === 0}
      emptyTitle="No accessible collections"
      emptyDescription="You do not currently have access to any active collections."
      emptyIcon={<FolderKanban size={24} />}
      routePath={routePaths.collections}
      routeLabel="Browse All Collections"
      errorMessage={slice.errorMessage}
    >
      <div className="cc-dash-shelves-grid">
        {collections.slice(0, 6).map((col) => {
          const docCount = canManageCollections ? col.documentCount : col.approvedCount
          return (
            <Link
              key={col.id}
              to={`/app/collections/${col.id}`}
              className="cc-dash-shelf-tile"
            >
              <div className="cc-dash-shelf-top">
                <span className="cc-dash-shelf-name">{col.name}</span>
                <Badge tone="neutral" variant="subtle" size="sm">
                  {docCount} {docCount === 1 ? 'doc' : 'docs'}
                </Badge>
              </div>
              <p className="cc-dash-shelf-meta">
                {col.department?.name || 'Organization-wide'}
                {col.description ? ` · ${col.description}` : ''}
              </p>
            </Link>
          )
        })}
      </div>
    </DashboardWidgetShell>
  )
}
