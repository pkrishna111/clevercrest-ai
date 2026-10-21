import { Fragment } from 'react'
import { Link } from 'react-router-dom'
import { RotateCcw } from 'lucide-react'
import { StatusChip } from '../../../components/ui/StatusChip'
import { routePaths } from '../../../app/router/routes'
import {
  processingStageLabel,
  type ProcessingJob,
  type ProcessingJobStatus,
} from '../processingJobsApi'
import { ProcessingTimeline } from './ProcessingTimeline'

export interface ProcessingJobsTableProps {
  jobs: readonly ProcessingJob[]
  onRetry?: (jobId: string) => Promise<void> | void
  retryingJobId?: string | null
}

type StatusChipVariant = 'pending' | 'processing' | 'approved' | 'failed'

const JOB_STATUS_CHIP: Record<ProcessingJobStatus, { variant: StatusChipVariant; label: string }> = {
  pending: { variant: 'pending', label: 'Pending' },
  retry: { variant: 'pending', label: 'Retry Queued' },
  processing: { variant: 'processing', label: 'Processing' },
  ocr: { variant: 'processing', label: 'Extracting' },
  chunking: { variant: 'processing', label: 'Chunking' },
  embedding: { variant: 'processing', label: 'Embedding' },
  completed: { variant: 'approved', label: 'Completed' },
  failed: { variant: 'failed', label: 'Failed' },
}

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

function describeCurrentStage(job: ProcessingJob): string {
  if (job.activeStage) return job.activeStage.label
  if (job.status === 'completed') return processingStageLabel('ready')
  if (job.status === 'pending' || job.status === 'retry') return 'Upload (Queued for Extract)'
  return 'Not started'
}

const COLUMN_COUNT = 5

export function ProcessingJobsTable({ jobs, onRetry, retryingJobId }: ProcessingJobsTableProps) {
  return (
    <table className="processing-jobs-table" aria-label="Document processing jobs">
      <thead>
        <tr>
          <th scope="col">Document</th>
          <th scope="col">Collection</th>
          <th scope="col">Current stage</th>
          <th scope="col">Status</th>
          <th scope="col">Updated</th>
        </tr>
      </thead>
      <tbody>
        {jobs.map((job) => {
          const chip = JOB_STATUS_CHIP[job.status] || { variant: 'pending', label: job.status }
          return (
            <Fragment key={job.id}>
              <tr>
                <td className="processing-jobs-cell-document" data-label="Document">
                  <Link
                    to={`${routePaths.documents}/${job.documentId}`}
                    className="processing-jobs-document-name"
                    style={{ textDecoration: 'none', color: 'var(--color-ink)' }}
                  >
                    {job.documentName}
                  </Link>
                  <span className="processing-jobs-document-meta">
                    {`${job.fileType} · ${job.version}`}
                    {job.retryCount > 0 && (
                      <span
                        style={{
                          marginLeft: '0.5rem',
                          padding: '0.1rem 0.4rem',
                          borderRadius: 'var(--radius-sm)',
                          fontSize: '0.75rem',
                          background: 'color-mix(in srgb, var(--color-warning) 15%, var(--color-surface))',
                          color: 'var(--color-warning)',
                          fontWeight: 600,
                        }}
                      >
                        {`Attempt ${job.retryCount + 1}`}
                      </span>
                    )}
                  </span>
                </td>
                <td data-label="Collection">
                  {job.collectionId ? (
                    <Link
                      to={`${routePaths.collections}/${job.collectionId}`}
                      className="documents-collection-link"
                    >
                      {job.collectionName}
                    </Link>
                  ) : (
                    job.collectionName
                  )}
                </td>
                <td data-label="Current stage">{describeCurrentStage(job)}</td>
                <td data-label="Status">
                  <StatusChip status={chip.variant} label={chip.label} />
                </td>
                <td data-label="Updated">{formatDateTime(job.updatedAt)}</td>
              </tr>
              <tr className="processing-jobs-timeline-row">
                <td className="processing-jobs-timeline-cell" colSpan={COLUMN_COUNT}>
                  <ProcessingTimeline stages={job.stages} />
                  {job.errorMessage && (
                    <div
                      className="processing-jobs-error"
                      style={{
                        display: 'flex',
                        alignItems: 'center',
                        justifyContent: 'space-between',
                        flexWrap: 'wrap',
                        gap: 'var(--space-3)',
                      }}
                    >
                      <span>{job.errorMessage}</span>
                      {onRetry && (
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
                      )}
                    </div>
                  )}
                </td>
              </tr>
            </Fragment>
          )
        })}
      </tbody>
    </table>
  )
}
