import { Fragment, useState } from 'react'
import { Link } from 'react-router-dom'
import {
  ChevronDown,
  ChevronUp,
  Clock,
  RotateCcw,
} from 'lucide-react'
import { StatusChip } from '../../../components/ui/StatusChip'
import { routePaths } from '../../../app/router/routes'
import {
  processingStageLabel,
  type ProcessingJob,
  type ProcessingJobStatus,
  type ProcessingStageId,
} from '../processingJobsApi'
import { ProcessingTimeline } from './ProcessingTimeline'

export interface ProcessingJobsTableProps {
  jobs: readonly ProcessingJob[]
  onRetry?: (jobId: string) => Promise<void> | void
  retryingJobId?: string | null
}

type StatusChipVariant = 'pending' | 'processing' | 'approved' | 'failed'

const JOB_STATUS_CHIP: Record<ProcessingJobStatus, { variant: StatusChipVariant; label: string }> = {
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

  // 1. Completed jobs: only stage 6 is Knowledge Ready
  if (job.status === 'completed') {
    if (current === 'ready') {
      return { stageNumber: 6, totalStages, label: 'Knowledge Ready' }
    }
    // Completed at an earlier stage (e.g., legacy job before embedding/indexing existed)
    const stageNumber = idx >= 0 ? idx + 1 : 1
    const baseLabel = processingStageLabel(current as ProcessingStageId) || current
    return { stageNumber, totalStages, label: `${baseLabel} (Legacy)` }
  }

  // 2. Failed jobs: show where failure actually occurred
  if (job.status === 'failed') {
    const stageNumber = idx >= 0 ? idx + 1 : 1
    const baseLabel = job.activeStage?.label || processingStageLabel(current as ProcessingStageId) || current
    return { stageNumber, totalStages, label: `${baseLabel} (Failed)` }
  }

  // 3. Pending / retry queue states
  if (job.status === 'pending') {
    return { stageNumber: 1, totalStages, label: 'Queued' }
  }
  if (job.status === 'retry') {
    return { stageNumber: 1, totalStages, label: 'Retry Queued' }
  }

  // 4. In-progress states (processing, ocr, chunking, embedding)
  const stageNumber = idx >= 0 ? idx + 1 : 1
  const label = job.activeStage?.label || processingStageLabel(current as ProcessingStageId) || current
  return { stageNumber, totalStages, label }
}

const COLUMN_COUNT = 6

export function ProcessingJobsTable({
  jobs,
  onRetry,
  retryingJobId,
}: ProcessingJobsTableProps) {
  const [expandedJobIds, setExpandedJobIds] = useState<Set<string>>(new Set())

  const toggleExpand = (jobId: string) => {
    setExpandedJobIds((prev) => {
      const next = new Set(prev)
      if (next.has(jobId)) {
        next.delete(jobId)
      } else {
        next.add(jobId)
      }
      return next
    })
  }

  return (
    <table className="processing-jobs-table" aria-label="Document processing jobs">
      <thead>
        <tr>
          <th scope="col">Document</th>
          <th scope="col">Collection</th>
          <th scope="col">Stage & Progress</th>
          <th scope="col">Status</th>
          <th scope="col">Updated</th>
          <th scope="col" style={{ textAlign: 'right' }}>Actions</th>
        </tr>
      </thead>
      <tbody>
        {jobs.map((job) => {
          const chip = JOB_STATUS_CHIP[job.status] || { variant: 'pending', label: job.status }
          const isExpanded = expandedJobIds.has(job.id)
          const { stageNumber, totalStages, label: stageLabel } = getStageProgress(job)
          const duration = calculateDuration(job.startedAt, job.completedAt)

          return (
            <Fragment key={job.id}>
              <tr className={isExpanded ? 'processing-row-expanded' : ''}>
                {/* Document Column */}
                <td className="processing-jobs-cell-document" data-label="Document">
                  <Link
                    to={`${routePaths.documents}/${job.documentId}`}
                    className="processing-jobs-document-name"
                  >
                    {job.documentName}
                  </Link>
                  <span className="processing-jobs-document-meta">
                    {`${job.fileType} · ${job.version}`}
                    {job.retryCount > 0 && (
                      <span className="processing-job-retry-badge">
                        {`Attempt ${job.retryCount + 1}`}
                      </span>
                    )}
                  </span>
                </td>

                {/* Collection Column */}
                <td data-label="Collection">
                  {job.collectionId ? (
                    <Link
                      to={`${routePaths.collections}/${job.collectionId}`}
                      className="documents-collection-link"
                    >
                      {job.collectionName}
                    </Link>
                  ) : (
                    <span style={{ color: 'var(--color-muted)' }}>{job.collectionName}</span>
                  )}
                </td>

                {/* Stage & Compact Progress Column */}
                <td data-label="Stage & Progress">
                  <div className="processing-stage-cell">
                    <span className="processing-stage-pill" data-stage={stageNumber}>
                      {`Stage ${stageNumber}/${totalStages} · ${stageLabel}`}
                    </span>
                    <button
                      type="button"
                      className="processing-expand-btn"
                      onClick={() => toggleExpand(job.id)}
                      aria-expanded={isExpanded}
                      aria-label={`${isExpanded ? 'Hide' : 'View'} lifecycle stages for ${job.documentName}`}
                    >
                      <span>{isExpanded ? 'Hide lifecycle' : 'View lifecycle'}</span>
                      {isExpanded ? <ChevronUp size={13} /> : <ChevronDown size={13} />}
                    </button>
                  </div>
                </td>

                {/* Status Column */}
                <td data-label="Status">
                  <StatusChip status={chip.variant} label={chip.label} />
                </td>

                {/* Updated & Duration Column */}
                <td data-label="Updated">
                  <div className="processing-time-cell">
                    <span>{formatDateTime(job.updatedAt)}</span>
                    {duration && (
                      <span className="processing-duration-tag">
                        <Clock size={11} /> {duration}
                      </span>
                    )}
                  </div>
                </td>

                {/* Permission-Gated Actions Column */}
                <td data-label="Actions" style={{ textAlign: 'right' }}>
                  <div className="processing-actions-cell">
                    {/* Retry: only shown if job.canRetry is true */}
                    {job.canRetry && onRetry ? (
                      <button
                        type="button"
                        className="upload-button-secondary processing-action-btn"
                        onClick={() => onRetry(job.id)}
                        disabled={retryingJobId === job.id}
                        title="Retry failed processing job"
                      >
                        <RotateCcw size={13} />
                        <span>{retryingJobId === job.id ? 'Retrying…' : 'Retry'}</span>
                      </button>
                    ) : (
                      <span style={{ color: 'var(--color-muted)', fontSize: 'var(--font-size-metadata)' }}>
                        —
                      </span>
                    )}
                  </div>
                </td>
              </tr>

              {/* Expandable Lifecycle Inspection Row */}
              {isExpanded && (
                <tr className="processing-jobs-timeline-row">
                  <td className="processing-jobs-timeline-cell" colSpan={COLUMN_COUNT}>
                    <div className="processing-expanded-card">
                      <div className="processing-expanded-meta-bar">
                        <div style={{ display: 'flex', alignItems: 'center', gap: 'var(--space-2)' }}>
                          <span className="eyebrow" style={{ margin: 0 }}>Lifecycle Execution Audit</span>
                          {job.startedAt && (
                            <span style={{ fontSize: 'var(--font-size-metadata)', color: 'var(--color-muted)' }}>
                              Started {formatDateTime(job.startedAt)}
                            </span>
                          )}
                          {job.completedAt && (
                            <span style={{ fontSize: 'var(--font-size-metadata)', color: 'var(--color-muted)' }}>
                              · Completed {formatDateTime(job.completedAt)}
                            </span>
                          )}
                        </div>
                      </div>

                      <ProcessingTimeline stages={job.stages} />

                      {job.errorMessage && (
                        <div className="processing-jobs-error">
                          <p style={{ margin: 0, fontWeight: 600, color: 'var(--color-critical)' }}>
                            Execution Diagnostic
                          </p>
                          <p style={{ margin: 'var(--space-1) 0 0' }}>{job.errorMessage}</p>
                          {job.canRetry && onRetry && (
                            <div style={{ marginTop: 'var(--space-3)' }}>
                              <button
                                type="button"
                                className="upload-button-secondary"
                                onClick={() => onRetry(job.id)}
                                disabled={retryingJobId === job.id}
                                style={{
                                  display: 'inline-flex',
                                  alignItems: 'center',
                                  gap: '0.35rem',
                                  fontSize: 'var(--font-size-metadata)',
                                  padding: 'var(--space-1) var(--space-3)',
                                }}
                              >
                                <RotateCcw size={13} />
                                <span>{retryingJobId === job.id ? 'Retrying…' : 'Retry processing'}</span>
                              </button>
                            </div>
                          )}
                        </div>
                      )}
                    </div>
                  </td>
                </tr>
              )}
            </Fragment>
          )
        })}
      </tbody>
    </table>
  )
}
