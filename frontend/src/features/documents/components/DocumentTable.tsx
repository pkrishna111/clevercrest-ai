import { Link, useNavigate } from 'react-router-dom'
import {
  FileText,
  FolderKanban,
  MoreVertical,
  ExternalLink,
  Download,
  Eye,
  User,
} from 'lucide-react'
import { routePaths } from '../../../app/router/routes'
import type { DocumentListEntry } from '../../../app/documents/documentsApi'
import { getDocumentContentUrl } from '../../../app/documents/documentsApi'
import { DataTable, type ColumnDef } from '../../../components/ui/DataTable'
import { StatusChip } from '../../../components/ui/StatusChip'
import { Badge } from '../../../components/ui/Badge'
import { DropdownMenu } from '../../../components/ui/DropdownMenu'
import { IconButton } from '../../../components/ui/IconButton'

export interface DocumentTableProps {
  documents: DocumentListEntry[]
  orgId?: string
  canDownload?: boolean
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

function getFileTypeColor(type: string): { bg: string; color: string } {
  const t = type.toLowerCase()
  if (t === 'pdf') {
    return {
      bg: 'color-mix(in srgb, var(--color-critical, #ef4444) 14%, var(--color-surface))',
      color: 'var(--color-critical, #ef4444)',
    }
  }
  if (t.includes('doc')) {
    return {
      bg: 'color-mix(in srgb, var(--color-brand, #2563eb) 14%, var(--color-surface))',
      color: 'var(--color-brand, #2563eb)',
    }
  }
  if (t.includes('xls') || t.includes('sheet') || t.includes('csv')) {
    return {
      bg: 'color-mix(in srgb, var(--color-success, #16a34a) 14%, var(--color-surface))',
      color: 'var(--color-success, #16a34a)',
    }
  }
  if (t.includes('ppt') || t.includes('presentation')) {
    return {
      bg: 'color-mix(in srgb, var(--color-warning, #d97706) 14%, var(--color-surface))',
      color: 'var(--color-warning, #d97706)',
    }
  }
  return {
    bg: 'var(--color-surface-muted)',
    color: 'var(--color-muted)',
  }
}

export function DocumentTable({ documents, orgId, canDownload = true }: DocumentTableProps) {
  const navigate = useNavigate()

  const columns: ColumnDef<DocumentListEntry>[] = [
    {
      key: 'fileType',
      header: 'Type',
      width: '5.5rem',
      cell: (entry) => {
        const theme = getFileTypeColor(entry.document.fileType)
        return (
          <span
            style={{
              display: 'inline-flex',
              alignItems: 'center',
              justifyContent: 'center',
              padding: '0.2rem 0.5rem',
              borderRadius: 'var(--radius-sm, 4px)',
              fontSize: '0.72rem',
              fontWeight: 700,
              letterSpacing: '0.05em',
              textTransform: 'uppercase',
              background: theme.bg,
              color: theme.color,
              border: `1px solid color-mix(in srgb, ${theme.color} 30%, transparent)`,
            }}
          >
            {entry.document.fileType}
          </span>
        )
      },
    },
    {
      key: 'name',
      header: 'Document',
      cell: (entry) => (
        <div style={{ display: 'grid', gap: '2px', minWidth: 0 }}>
          <Link
            to={`${routePaths.documents}/${entry.document.id}`}
            style={{
              fontWeight: 600,
              color: 'var(--color-ink)',
              textDecoration: 'none',
              fontSize: 'var(--font-size-body)',
              display: 'inline-flex',
              alignItems: 'center',
              gap: 'var(--space-1)',
            }}
            className="hover-underline"
          >
            <FileText size={15} style={{ color: 'var(--color-brand)', flexShrink: 0 }} />
            <span style={{ overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
              {entry.document.name}
            </span>
          </Link>
          {entry.raw?.description && (
            <p
              style={{
                margin: 0,
                fontSize: '0.78rem',
                color: 'var(--color-muted)',
                overflow: 'hidden',
                textOverflow: 'ellipsis',
                whiteSpace: 'nowrap',
                maxWidth: '24rem',
              }}
            >
              {entry.raw.description}
            </p>
          )}
        </div>
      ),
    },
    {
      key: 'collection',
      header: 'Collection',
      cell: (entry) => (
        <Link
          to={`${routePaths.collections}/${entry.collectionId}`}
          style={{
            display: 'inline-flex',
            alignItems: 'center',
            gap: 'var(--space-1)',
            color: 'var(--color-brand-strong)',
            fontSize: 'var(--font-size-metadata)',
            fontWeight: 500,
            textDecoration: 'none',
          }}
          className="hover-underline"
        >
          <FolderKanban size={14} style={{ color: 'var(--color-muted)', flexShrink: 0 }} />
          <span>{entry.collectionName}</span>
        </Link>
      ),
    },
    {
      key: 'uploader',
      header: 'Uploader',
      cell: (entry) => (
        <div style={{ display: 'inline-flex', alignItems: 'center', gap: 'var(--space-2)', fontSize: 'var(--font-size-metadata)' }}>
          <div
            style={{
              width: '1.5rem',
              height: '1.5rem',
              borderRadius: '50%',
              background: 'var(--color-surface-muted)',
              border: '1px solid var(--color-border)',
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'center',
              color: 'var(--color-muted)',
              flexShrink: 0,
            }}
          >
            <User size={12} />
          </div>
          <span style={{ color: 'var(--color-text)' }}>{entry.document.uploaderName}</span>
        </div>
      ),
    },
    {
      key: 'status',
      header: 'Status',
      cell: (entry) => (
        <div style={{ display: 'inline-flex', alignItems: 'center', gap: 'var(--space-2)', flexWrap: 'wrap' }}>
          <StatusChip status={entry.document.status} />
          {entry.raw?.approval_status && entry.raw.approval_status !== entry.document.status && (
            <StatusChip status={entry.raw.approval_status} />
          )}
        </div>
      ),
    },
    {
      key: 'version',
      header: 'Version',
      width: '5.5rem',
      cell: (entry) => (
        <Badge tone="neutral" size="sm">
          {entry.document.version.startsWith('v') ? entry.document.version : `v${entry.document.version}`}
        </Badge>
      ),
    },
    {
      key: 'updated',
      header: 'Updated',
      width: '7.5rem',
      cell: (entry) => (
        <span style={{ fontSize: 'var(--font-size-metadata)', color: 'var(--color-muted)', whiteSpace: 'nowrap' }}>
          {formatDate(entry.document.updatedAt)}
        </span>
      ),
    },
  ]

  return (
    <DataTable
      columns={columns}
      data={documents}
      keyExtractor={(entry) => entry.document.id}
      ariaLabel="Documents"
      rowActions={(entry) => (
        <DropdownMenu
          trigger={
            <IconButton
              icon={<MoreVertical size={16} />}
              ariaLabel={`Actions for ${entry.document.name}`}
              size="sm"
              variant="ghost"
            />
          }
          align="right"
          width="13rem"
          items={[
            {
              id: 'view',
              label: 'View details',
              icon: <Eye size={14} />,
              onClick: () => navigate(`${routePaths.documents}/${entry.document.id}`),
            },
            {
              id: 'open-shelf',
              label: 'Open collection',
              icon: <FolderKanban size={14} />,
              onClick: () => navigate(`${routePaths.collections}/${entry.collectionId}`),
            },
            ...(orgId && canDownload
              ? [
                  {
                    id: 'download',
                    label: 'Download file',
                    icon: <Download size={14} />,
                    onClick: () => {
                      const url = getDocumentContentUrl(orgId, entry.document.id, true)
                      window.open(url, '_blank')
                    },
                  },
                ]
              : []),
            {
              id: 'open-tab',
              label: 'Open in new tab',
              icon: <ExternalLink size={14} />,
              onClick: () => window.open(`${routePaths.documents}/${entry.document.id}`, '_blank'),
            },
          ]}
        />
      )}
    />
  )
}
