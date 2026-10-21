import { Link } from 'react-router-dom'
import type { CollectionSummary } from '../../../app/collections/collectionsApi'
import { StatusChip } from '../../../components/ui/StatusChip'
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
  return new Date(iso).toLocaleDateString(undefined, {
    day: 'numeric',
    month: 'short',
    year: 'numeric',
  })
}

export function CollectionCard({
  collection,
  cardIndex,
  detailPath,
  canManage = false,
  onEdit,
  onDelete,
}: CollectionCardProps) {
  const headingId = `collection-${collection.id}-name`
  const isEmpty = collection.knowledgeStatus === null

  return (
    <article className="foundation-card collection-card" aria-labelledby={headingId}>
      <div className="collection-card-top">
        <span className="card-index">{cardIndex}</span>
        <CollectionMark variant={collection.mark} />
      </div>

      <h2 className="collection-card-name" id={headingId}>
        <Link className="collection-card-link" to={detailPath}>
          {collection.name}
        </Link>
      </h2>

      <p className="collection-card-description">{collection.description}</p>

      {collection.tags && collection.tags.length > 0 && (
        <div className="collection-tag-list" aria-label="Collection tags">
          {collection.tags.map((tag) => (
            <span key={tag} className="collection-tag-pill">
              #{tag}
            </span>
          ))}
        </div>
      )}

      <dl className="collection-card-metadata">
        <div className="collection-card-stat">
          <dt>Documents</dt>
          <dd>{collection.documentCount}</dd>
        </div>
        <div className="collection-card-stat">
          <dt>Visibility</dt>
          <dd style={{ textTransform: 'capitalize' }}>{collection.visibility}</dd>
        </div>
        <div className="collection-card-stat">
          <dt>Updated</dt>
          <dd>{formatDate(collection.updatedAt)}</dd>
        </div>
      </dl>

      <div className="collection-card-foot">
        {collection.status === 'archived' ? (
          <StatusChip
            status="inactive"
            label="Archived"
            ariaLabel="Status: Archived"
          />
        ) : isEmpty ? (
          <span className="collection-card-state collection-card-state-empty">Empty shelf</span>
        ) : (
          <StatusChip
            status={collection.knowledgeStatus}
            label={
              collection.knowledgeStatus === 'approved'
                ? 'Approved knowledge'
                : collection.knowledgeStatus === 'pending'
                  ? 'Awaiting approval'
                  : 'Processing'
            }
            ariaLabel={`Knowledge state: ${collection.knowledgeStatus}`}
          />
        )}
        <span className="collection-card-steward">{collection.stewardGroup}</span>
      </div>

      {canManage && (onEdit || onDelete) && (
        <div className="collection-card-actions">
          {onEdit && (
            <button
              type="button"
              className="collection-card-action"
              onClick={() => onEdit(collection)}
            >
              Edit
            </button>
          )}
          {onDelete && (
            <button
              type="button"
              className="collection-card-action collection-card-action-danger"
              onClick={() => onDelete(collection)}
            >
              Delete
            </button>
          )}
        </div>
      )}
    </article>
  )
}
