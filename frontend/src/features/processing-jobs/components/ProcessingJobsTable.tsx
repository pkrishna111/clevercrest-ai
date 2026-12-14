import type { ReactNode } from 'react'
import { Link } from 'react-router-dom'
import {
  FileText,
  Clock,
  RotateCcw,
  SlidersHorizontal,
} from 'lucide-react'
import { StatusChip, Badge, Button, DataTable, type ColumnDef } from '../../../components/ui'
import { routePaths } from '../../../app/router/routes'
import {
  processingStageLabel,
  type ProcessingJob,
  type ProcessingJobStatus,
  type ProcessingStageId,
} from '../processingJobsApi'

export interface ProcessingJobsTableProps {
  jobs: readonly ProcessingJob[]
  isLoading?: boolean
  emptyState?: ReactNode
  onSelectJob: (job: ProcessingJob) => void
  onRetry?: (job: ProcessingJob) => void
  retryingJobId?: string | null
}

const JOB_STATUS_CHIP: Record<ProcessingJobStatus, { variant: string; label: string }> = {
  pending: { variant: 'pending', label: 'Queued' },
  retry: { variant: 'pending', label: 'Retry Queued' },
  processing: { variant: 'processing', label: 'Processing' },
  ocr: { variant: 'processing', label: 'Extracting (OCR)' },
  chunking: { variant: 'processing', label: 'Chunking' },
  embedding: { variant: 'processing', label: 'Embedding' },
  completed: { variant: 'approved', label: 'Completed' },
  failed: { variant: 'failed', label: 'Failed' },
}

const STAGE_ORDER = ['upload', 'extract', 'chunk', 'embed', 'index', 'ready']

function formatDateTime(iso: string): string {
  try {
    return new Date(iso).toLocaleString(undefined, {
      day: 'numeric',
      month: 'short',
      year: 'numeric',
      hour: '2-digit',
      minute: '2-digit',
    })
  } catch {
    return iso
  }
}

function calculateDuration(startedAt: string | null, completedAt: string | null): string | null {
  if (!startedAt) return null
  const start = new Date(startedAt).getTime()
  const end = completedAt ? new Date(completedAt).getTime() : Date.now()
  const diffSec = Math.max(0, Math.round((end - start) / 1000))
  if (diffSec < 60) return `${diffSec}s`
  const min = Math.floor(diffSec / 60)
  const sec = diffSec % 60
  return `${min}m ${sec}s`
}

function getStageProgress(job: ProcessingJob): { stageNumber: number; totalStages: number; label: string } {
  const current = job.currentStage
  const idx = STAGE_ORDER.indexOf(current)
  const totalStages = 6

  if (job.status === 'completed') {
    if (current === 'ready') {
      return { stageNumber: 6, totalStages, label: 'Knowledge Ready' }
    }
    const stageNumber = idx >= 0 ? idx + 1 : 1
    const baseLabel = processingStageLabel(current as ProcessingStageId) || current
    return { stageNumber, totalStages, label: `${baseLabel} (Legacy)` }
  }

  if (job.status === 'failed') {
    const stageNumber = idx >= 0 ? idx + 1 : 1
    const baseLabel = job.activeStage?.label || processingStageLabel(current as ProcessingStageId) || current
    return { stageNumber, totalStages, label: `${baseLabel} (Failed)` }
  }

  if (job.status === 'pending' || job.status === 'retry') {
    return { stageNumber: 1, totalStages, label: job.status === 'retry' ? 'Retry Queued' : 'Queued' }
  }

  const stageNumber = idx >= 0 ? idx + 1 : 1
  const label = job.activeStage?.label || processingStageLabel(current as ProcessingStageId) || current
  return { stageNumber, totalStages, label }
}

export function ProcessingJobsTable({
  jobs,
  isLoading = false,
  emptyState,
  onSelectJob,
  onRetry,
  retryingJobId,
}: ProcessingJobsTableProps) {
  const columns: ColumnDef<ProcessingJob>[] = [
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
              to={`${routePaths.documents}/${row.documentId}`}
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
              onClick={(e) => e.stopPropagation()}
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
              {row.retryCount > 0 && (
                <Badge tone="warning" size="sm" variant="subtle">
                  Attempt {row.retryCount + 1}
                </Badge>
              )}
            </div>
          </div>
        </div>
      ),
    },
    {
      key: 'collection',
      header: 'Collection',
      cell: (row) => (
        row.collectionId ? (
          <Link
            to={`${routePaths.collections}/${row.collectionId}`}
            style={{
              color: 'var(--color-brand-strong)',
              textDecoration: 'none',
              fontWeight: 500,
            }}
            className="cc-doc-link"
            onClick={(e) => e.stopPropagation()}
          >
            {row.collectionName}
          </Link>
        ) : (
          <span style={{ color: 'var(--color-muted)' }}>{row.collectionName}</span>
        )
      ),
    },
    {
      key: 'stage',
      header: 'Stage & Progress',
      cell: (row) => {
        const { stageNumber, totalStages, label } = getStageProgress(row)
        return (
          <div style={{ display: 'flex', flexDirection: 'column', gap: '0.2rem' }}>
            <span style={{ fontSize: 'var(--font-size-metadata)', fontWeight: 600, color: 'var(--color-ink)' }}>
              Stage {stageNumber}/{totalStages} · {label}
            </span>
            <div
              style={{
                height: '4px',
                width: '6rem',
                borderRadius: '999px',
                background: 'var(--color-border)',
                overflow: 'hidden',
              }}
              role="progressbar"
              aria-valuenow={stageNumber}
              aria-valuemin={1}
              aria-valuemax={totalStages}
              aria-label={`Progress: stage ${stageNumber} of ${totalStages}`}
            >
              <div
                style={{
                  height: '100%',
                  width: `${(stageNumber / totalStages) * 100}%`,
                  background:
                    row.status === 'failed'
                      ? 'var(--color-critical)'
                      : row.status === 'completed'
                        ? 'var(--color-success)'
                        : 'var(--color-brand)',
                  borderRadius: '999px',
                }}
              />
            </div>
          </div>
        )
      },
    },
    {
      key: 'status',
      header: 'Processing Status',
      cell: (row) => {
        const chip = JOB_STATUS_CHIP[row.status] || { variant: 'pending', label: row.status }
        return <StatusChip status={chip.variant} label={chip.label} />
      },
    },
    {
      key: 'updated',
      header: 'Updated',
      cell: (row) => {
        const duration = calculateDuration(row.startedAt, row.completedAt)
        return (
          <div style={{ display: 'flex', flexDirection: 'column', gap: '0.125rem' }}>
            <span style={{ fontSize: 'var(--font-size-metadata)', color: 'var(--color-muted)' }}>
              {formatDateTime(row.updatedAt)}
            </span>
            {duration && (
              <span
                style={{
                  fontSize: '0.72rem',
                  color: 'var(--color-muted)',
                  display: 'inline-flex',
                  alignItems: 'center',
                  gap: '3px',
                }}
              >
                <Clock size={11} /> {duration}
              </span>
            )}
          </div>
        )
      },
    },
    {
      key: 'actions',
      header: 'Action',
      align: 'right',
      cell: (row) => (
        <div style={{ display: 'inline-flex', alignItems: 'center', gap: 'var(--space-2)' }}>
          {row.canRetry && onRetry && (
            <Button
              variant="outline"
              size="sm"
              onClick={(e) => {
                e.stopPropagation()
                onRetry(row)
              }}
              disabled={retryingJobId === row.id}
              iconLeft={<RotateCcw size={13} />}
            >
              {retryingJobId === row.id ? 'Retrying…' : 'Retry'}
            </Button>
          )}
          <Button
            variant="secondary"
            size="sm"
            onClick={(e) => {
              e.stopPropagation()
              onSelectJob(row)
            }}
            iconLeft={<SlidersHorizontal size={13} />}
          >
            Inspect
          </Button>
        </div>
      ),
    },
  ]

  return (
    <DataTable<ProcessingJob>
      columns={columns}
      data={jobs as ProcessingJob[]}
      keyExtractor={(item) => item.id}
      isLoading={isLoading}
      emptyState={emptyState}
      onRowClick={(item) => onSelectJob(item)}
      ariaLabel="Document intelligence processing jobs"
    />
  )
}
