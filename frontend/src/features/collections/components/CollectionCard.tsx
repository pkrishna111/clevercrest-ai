import { Link, useNavigate } from 'react-router-dom'
import { Files, Building2, Eye, Calendar, MoreVertical, Edit2, Trash2, ArrowUpRight } from 'lucide-react'
import type { CollectionSummary } from '../../../app/collections/collectionsApi'
import { StatusChip } from '../../../components/ui/StatusChip'
import { Badge } from '../../../components/ui/Badge'
import { DropdownMenu, type DropdownMenuItem } from '../../../components/ui/DropdownMenu'
import { CollectionMark } from './CollectionMark'

export interface CollectionCardProps {
  collection: CollectionSummary
  cardIndex: string
  detailPath: string
  canManage?: boolean
  onEdit?: (collection: CollectionSummary) => void
  onDelete?: (collection: CollectionSummary) => void
}

function formatDate(iso: string): string {
  try {
    return new Date(iso).toLocaleDateString(undefined, {
      month: 'short',
      day: 'numeric',
      year: 'numeric',
    })
  } catch {
    return iso
  }
}

export function CollectionCard({
  collection,
  cardIndex,
  detailPath,
  canManage = false,
  onEdit,
  onDelete,
}: CollectionCardProps) {
  const navigate = useNavigate()
  const headingId = `collection-${collection.id}-name`
  const isEmpty = collection.knowledgeStatus === null || collection.documentCount === 0

  const handleCardClick = (e: React.MouseEvent) => {
    const target = e.target as HTMLElement
    if (target.closest('button, a, [role="button"], .cc-dropdown-container, .cc-dropdown-menu')) {
      return
    }
    navigate(detailPath)
  }

  const handleKeyDown = (e: React.KeyboardEvent) => {
    if (e.key === 'Enter' || e.key === ' ') {
      const target = e.target as HTMLElement
      if (target.closest('button, a, [role="button"]')) return
      e.preventDefault()
      navigate(detailPath)
    }
  }

  const actionItems: DropdownMenuItem[] = [
    {
      id: 'view',
      label: <Link to={detailPath} className="collection-action-menu-link">View Shelf Details</Link>,
      icon: <Eye size={15} />,
    },
  ]

  if (canManage && onEdit) {
    actionItems.push({
      id: 'edit',
      label: 'Edit Collection',
      icon: <Edit2 size={15} />,
      onClick: () => onEdit(collection),
    })
  }

  if (canManage && onDelete) {
    actionItems.push({
      id: 'delete',
      label: 'Delete Collection',
      icon: <Trash2 size={15} />,
      danger: true,
      onClick: () => onDelete(collection),
    })
  }

  return (
    <article
      className="cc-collection-card is-interactive"
      aria-labelledby={headingId}
      onClick={handleCardClick}
      onKeyDown={handleKeyDown}
      tabIndex={0}
      role="link"
    >
      {/* Top Banner Row */}
      <div className="cc-collection-card-header">
        <div className="cc-collection-card-badge-row">
          <CollectionMark size="md" />
          <span className="card-index-pill" aria-label={`Index ${cardIndex}`}>
            {cardIndex}
          </span>
        </div>

        <div className="cc-collection-card-top-actions">
          {collection.status === 'archived' ? (
            <StatusChip status="inactive" label="Archived" ariaLabel="Status: Archived" />
          ) : isEmpty ? (
            <Badge size="sm" tone="neutral" variant="subtle">Empty shelf</Badge>
          ) : (
            <StatusChip
              status={collection.knowledgeStatus ?? 'pending'}
              label={
                collection.knowledgeStatus === 'approved'
                  ? 'Approved'
                  : collection.knowledgeStatus === 'pending'
                    ? 'Pending'
                    : 'Processing'
              }
              ariaLabel={`Knowledge state: ${collection.knowledgeStatus}`}
            />
          )}

          {actionItems.length > 0 && (
            <DropdownMenu
              trigger={
                <button
                  type="button"
                  className="cc-collection-menu-trigger"
                  aria-label="Collection actions"
                >
                  <MoreVertical size={16} />
                </button>
              }
              items={actionItems}
              align="right"
            />
          )}
        </div>
      </div>

      {/* Title & Description */}
      <div className="cc-collection-card-content">
        <h3 className="cc-collection-card-title" id={headingId}>
          <Link to={detailPath} className="cc-collection-title-link">
            {collection.name}
          </Link>
        </h3>

        <p className="cc-collection-card-desc">
          {collection.description || 'No description provided for this collection shelf.'}
        </p>
      </div>

      {/* Tags */}
      {collection.tags && collection.tags.length > 0 && (
        <div className="cc-collection-tags" aria-label="Tags">
          {collection.tags.slice(0, 4).map((tag) => (
            <span key={tag} className="cc-collection-tag-pill">
              #{tag}
            </span>
          ))}
          {collection.tags.length > 4 && (
            <span className="cc-collection-tag-more">+{collection.tags.length - 4}</span>
          )}
        </div>
      )}

      {/* Metadata Bar */}
      <div className="cc-collection-card-meta">
        <div className="cc-collection-meta-item">
          <Files size={14} className="cc-meta-icon" />
          <span>{collection.documentCount} {collection.documentCount === 1 ? 'doc' : 'docs'}</span>
        </div>

        <div className="cc-collection-meta-item">
          <Building2 size={14} className="cc-meta-icon" />
          <span className="cc-meta-steward">{collection.stewardGroup}</span>
        </div>

        <div className="cc-collection-meta-item">
          <Calendar size={14} className="cc-meta-icon" />
          <span>{formatDate(collection.updatedAt)}</span>
        </div>
      </div>

      {/* Card Action Footer */}
      <div className="cc-collection-card-footer">
        <Badge
          size="sm"
          tone={collection.visibility === 'public' ? 'info' : collection.visibility === 'internal' ? 'brand' : 'neutral'}
          variant="subtle"
        >
          {collection.visibility}
        </Badge>

        <Link to={detailPath} className="cc-collection-explore-btn">
          <span>Explore shelf</span>
          <ArrowUpRight size={14} />
        </Link>
      </div>
    </article>
  )
}
