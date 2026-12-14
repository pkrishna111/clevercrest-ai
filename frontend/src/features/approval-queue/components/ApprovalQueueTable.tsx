import { Link } from 'react-router-dom'
import { FileText, ArrowRight } from 'lucide-react'
import { routePaths } from '../../../app/router/routes'
import type { ApprovalQueueItem } from '../approvalQueueApi'
import { StatusChip, Badge, Avatar, Button, DataTable, type ColumnDef } from '../../../components/ui'

export interface ApprovalQueueTableProps {
  items: readonly ApprovalQueueItem[]
  isLoading?: boolean
  emptyState?: React.ReactNode
}

function formatDate(iso: string): string {
  try {
    return new Date(iso).toLocaleDateString(undefined, {
      day: 'numeric',
      month: 'short',
      year: 'numeric',
    })
  } catch {
    return iso
  }
}

export function ApprovalQueueTable({ items, isLoading = false, emptyState }: ApprovalQueueTableProps) {
  const columns: ColumnDef<ApprovalQueueItem>[] = [
    {
      key: 'document',
      header: 'Document',
      cell: (row) => (
        <div style={{ display: 'flex', alignItems: 'center', gap: 'var(--space-2-5)' }}>
          <div
            style={{
              display: 'inline-flex',
              alignItems: 'center',
              justifyContent: 'center',
              width: '2rem',
              height: '2rem',
              borderRadius: 'var(--radius-sm)',
              background: 'var(--color-surface-secondary)',
              color: 'var(--color-brand)',
              flexShrink: 0,
            }}
            aria-hidden="true"
          >
            <FileText size={16} />
          </div>
          <div style={{ display: 'flex', flexDirection: 'column', minWidth: 0 }}>
            <Link
              to={`${routePaths.approvalQueue}/${row.documentId}${row.versionId ? `?version_id=${row.versionId}` : ''}`}
              style={{
                fontWeight: 600,
                color: 'var(--color-ink)',
                textDecoration: 'none',
                overflow: 'hidden',
                textOverflow: 'ellipsis',
                whiteSpace: 'nowrap',
                maxWidth: '18rem',
              }}
              className="cc-doc-link"
              title={row.documentName}
            >
              {row.documentName}
            </Link>
            <div style={{ display: 'flex', alignItems: 'center', gap: 'var(--space-1-5)', marginTop: '2px' }}>
              <Badge tone="neutral" size="sm" variant="subtle">
                {row.fileType}
              </Badge>
              <Badge tone="brand" size="sm" variant="outline">
                {row.version}
              </Badge>
            </div>
          </div>
        </div>
      ),
    },
    {
      key: 'collection',
      header: 'Collection',
      cell: (row) => (
        <Link
          to={`${routePaths.collections}/${row.collectionId}`}
          style={{
            color: 'var(--color-brand-strong)',
            textDecoration: 'none',
            fontWeight: 500,
          }}
          className="cc-doc-link"
        >
          {row.collectionName}
        </Link>
      ),
    },
    {
      key: 'uploader',
      header: 'Submitted By',
      cell: (row) => (
        <div style={{ display: 'flex', alignItems: 'center', gap: 'var(--space-2)' }}>
          <Avatar name={row.uploaderName} size="xs" />
          <span style={{ fontSize: 'var(--font-size-body)', color: 'var(--color-ink)', fontWeight: 500 }}>
            {row.uploaderName}
          </span>
        </div>
      ),
    },
    {
      key: 'submitted',
      header: 'Submitted Date',
      cell: (row) => (
        <span style={{ fontSize: 'var(--font-size-metadata)', color: 'var(--color-muted)' }}>
          {formatDate(row.submittedAt)}
        </span>
      ),
    },
    {
      key: 'status',
      header: 'Review Status',
      cell: (row) => <StatusChip status={row.status} />,
    },
    {
      key: 'reviewer',
      header: 'Reviewer',
      cell: (row) => (
        <span
          style={{
            fontSize: 'var(--font-size-metadata)',
            color: row.reviewerName ? 'var(--color-ink)' : 'var(--color-muted)',
            fontStyle: row.reviewerName ? 'normal' : 'italic',
          }}
        >
          {row.reviewerName || 'Unassigned'}
        </span>
      ),
    },
    {
      key: 'actions',
      header: 'Action',
      align: 'right',
      cell: (row) => {
        const actionLabel =
          row.status === 'submitted' || row.status === 'under_review'
            ? 'Review'
            : row.status === 'approved'
              ? 'Inspect & Publish'
              : row.status === 'revision_requested'
                ? 'View Revisions'
                : 'View Decision'

        return (
          <Link
            to={`${routePaths.approvalQueue}/${row.documentId}${row.versionId ? `?version_id=${row.versionId}` : ''}`}
            style={{ textDecoration: 'none' }}
          >
            <Button
              variant={row.status === 'submitted' || row.status === 'under_review' ? 'primary' : 'secondary'}
              size="sm"
              iconRight={<ArrowRight size={13} />}
            >
              {actionLabel}
            </Button>
          </Link>
        )
      },
    },
  ]

  return (
    <DataTable<ApprovalQueueItem>
      columns={columns}
      data={items as ApprovalQueueItem[]}
      keyExtractor={(item) => `${item.documentId}-${item.versionId || item.version}`}
      isLoading={isLoading}
      emptyState={emptyState}
      ariaLabel="Documents in governance approval queue"
    />
  )
}
