import { useCallback, useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { AlertCircle, RefreshCw, ShieldAlert } from 'lucide-react'
import { routePaths } from '../../app/router/routes'
import {
  getProcessingJobs,
  retryProcessingJob,
  type ProcessingJob,
} from './processingJobsApi'
import { ProcessingJobsTable } from './components/ProcessingJobsTable'

type StatusFilter = 'all' | 'pending' | 'running' | 'failed' | 'completed'

type ProcessingJobsRenderState =
  | { kind: 'loading' }
  | {
      kind: 'success'
      jobs: ProcessingJob[]
      total: number
      queuedCount: number
      runningCount: number
      completedCount: number
      failedCount: number
    }
  | { kind: 'forbidden'; message: string }
  | { kind: 'error'; message: string }

export function ProcessingJobsPage() {
  const [state, setState] = useState<ProcessingJobsRenderState>({ kind: 'loading' })
  const [statusFilter, setStatusFilter] = useState<StatusFilter>('all')
  const [retryingJobId, setRetryingJobId] = useState<string | null>(null)
  const [actionSuccess, setActionSuccess] = useState<string | null>(null)
  const [actionError, setActionError] = useState<string | null>(null)

  const [reloadIndex, setReloadIndex] = useState(0)

  const handleRefresh = useCallback(() => {
    setState({ kind: 'loading' })
    setReloadIndex((prev) => prev + 1)
  }, [])

  useEffect(() => {
    let cancelled = false
    void (async () => {
      const result = await getProcessingJobs(statusFilter === 'all' ? undefined : statusFilter)
      if (cancelled) return
      if (result.kind === 'success') {
        setState({
          kind: 'success',
          jobs: result.jobs,
          total: result.total,
          queuedCount: result.queuedCount,
          runningCount: result.runningCount,
          completedCount: result.completedCount,
          failedCount: result.failedCount,
        })
      } else if (result.kind === 'forbidden') {
        setState({ kind: 'forbidden', message: result.message })
      } else {
        setState({
          kind: 'error',
          message: 'message' in result ? result.message : 'Could not load processing jobs.',
        })
      }
    })()
    return () => {
      cancelled = true
    }
  }, [statusFilter, reloadIndex])

  const handleRetry = async (jobId: string) => {
    setRetryingJobId(jobId)
    setActionError(null)
    setActionSuccess(null)

    const res = await retryProcessingJob(jobId)
    setRetryingJobId(null)

    if (res.kind === 'success') {
      setActionSuccess('Processing job retry scheduled successfully.')
      handleRefresh()
    } else {
      setActionError(res.message || 'Failed to schedule job retry.')
    }
  }

  return (
    <section className="processing-jobs-page" aria-labelledby="processing-jobs-title">
      <header className="processing-jobs-header">
        <div className="crest-divider" aria-hidden="true"><span /><span /></div>
        <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', flexWrap: 'wrap', gap: 'var(--space-3)' }}>
          <div>
            <p className="eyebrow">Operations</p>
            <h1 id="processing-jobs-title" className="processing-jobs-title">Processing Jobs</h1>
          </div>
          <button
            type="button"
            className="upload-button-secondary"
            onClick={handleRefresh}
            disabled={state.kind === 'loading'}
            style={{ display: 'inline-flex', alignItems: 'center', gap: '0.4rem', alignSelf: 'flex-start' }}
          >
            <RefreshCw size={15} />
            <span>Refresh</span>
          </button>
        </div>
        <p className="processing-jobs-subheading">
          Every approved document version moves through a multi-stage processing pipeline
          (Extract, Chunk, Embed, Index) before becoming retrievable organizational knowledge.
        </p>
      </header>

      {actionSuccess && (
        <div className="collections-notice collections-notice-success" role="status" style={{ margin: 'var(--space-3) 0 var(--space-4)' }}>
          <p className="eyebrow">Success</p>
          <p>{actionSuccess}</p>
        </div>
      )}

      {actionError && (
        <div className="collections-notice collections-notice-error" role="alert" style={{ margin: 'var(--space-3) 0 var(--space-4)' }}>
          <p className="eyebrow">Error</p>
          <p>{actionError}</p>
        </div>
      )}

      {state.kind === 'loading' && (
        <p className="processing-jobs-state" role="status" aria-live="polite">
          Loading processing jobs…
        </p>
      )}

      {state.kind === 'forbidden' && (
        <div
          className="foundation-card"
          role="alert"
          style={{
            maxWidth: '38rem',
            padding: 'var(--space-6)',
            borderLeft: '4px solid var(--color-critical)',
          }}
        >
          <div style={{ display: 'flex', alignItems: 'center', gap: '0.6rem', color: 'var(--color-critical)', marginBottom: 'var(--space-3)' }}>
            <ShieldAlert size={22} />
            <h2 style={{ margin: 0, fontSize: '1.25rem', fontWeight: 600 }}>Restricted Access</h2>
          </div>
          <p style={{ color: 'var(--color-muted)', lineHeight: 1.6, marginBottom: 'var(--space-4)' }}>
            {state.message || 'You do not have permission to view processing jobs in this organization.'}
          </p>
          <Link to={routePaths.documents} className="upload-button-secondary">
            ← Back to documents
          </Link>
        </div>
      )}

      {state.kind === 'error' && (
        <div className="processing-jobs-state processing-jobs-state-error" role="alert" aria-live="assertive">
          <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', marginBottom: 'var(--space-2)' }}>
            <AlertCircle size={18} />
            <p className="eyebrow" style={{ margin: 0 }}>Unavailable</p>
          </div>
          <p>{state.message || 'Processing jobs could not be loaded. Please verify your connection or sign out.'}</p>
        </div>
      )}

      {state.kind === 'success' && (
        <>
          <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', flexWrap: 'wrap', gap: 'var(--space-3)', marginBottom: 'var(--space-4)' }}>
            <p className="eyebrow processing-jobs-summary" style={{ margin: 0 }}>
              {`${state.total} ${state.total === 1 ? 'job' : 'jobs'} · ${state.queuedCount} queued · ${state.runningCount} in progress · ${state.failedCount} failed · ${state.completedCount} completed`}
            </p>

            <div className="documents-filters" role="group" aria-label="Filter jobs by status">
              {(['all', 'pending', 'running', 'failed', 'completed'] as StatusFilter[]).map((f) => (
                <button
                  key={f}
                  type="button"
                  className={`documents-filter-btn ${statusFilter === f ? 'is-active' : ''}`}
                  onClick={() => setStatusFilter(f)}
                >
                  {f.charAt(0).toUpperCase() + f.slice(1)}
                </button>
              ))}
            </div>
          </div>

          {state.jobs.length === 0 ? (
            <div className="processing-jobs-empty">
              <p className="eyebrow">Nothing in the queue</p>
              <p>
                No processing jobs found. Documents enter processing once submitted and approved
                through governance review.
              </p>
            </div>
          ) : (
            <ProcessingJobsTable
              jobs={state.jobs}
              onRetry={handleRetry}
              retryingJobId={retryingJobId}
            />
          )}

          <p className="processing-jobs-footnote">
            CleverCrest Processing Engine — Document processing runs asynchronously upon governance approval.
            Sequential operational stages: Upload → Extract → Chunk → Embed → Index → Knowledge Ready.
          </p>
        </>
      )}
    </section>
  )
}

export default ProcessingJobsPage
