import { useCallback, useEffect, useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import {
  AlertCircle,
  CheckCircle2,
  Clock,
  Layers,
  Loader2,
  RefreshCw,
  Search,
  ShieldAlert,
  X,
  XCircle,
} from 'lucide-react'
import { routePaths } from '../../app/router/routes'
import {
  getProcessingJobs,
  retryProcessingJob,
  type ProcessingJob,
} from './processingJobsApi'
import { ProcessingJobsTable } from './components/ProcessingJobsTable'

type StatusFilter = 'all' | 'pending' | 'running' | 'completed' | 'failed'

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
  const [searchQuery, setSearchQuery] = useState<string>('')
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

  // Filter jobs by real-time search query
  const filteredJobs = useMemo(() => {
    if (state.kind !== 'success') return []
    if (!searchQuery.trim()) return state.jobs
    const q = searchQuery.toLowerCase().trim()
    return state.jobs.filter((j) => {
      return (
        j.documentName.toLowerCase().includes(q) ||
        j.collectionName.toLowerCase().includes(q) ||
        j.fileType.toLowerCase().includes(q) ||
        j.version.toLowerCase().includes(q) ||
        j.currentStage.toLowerCase().includes(q)
      )
    })
  }, [state, searchQuery])

  return (
    <section className="processing-jobs-page" aria-labelledby="processing-jobs-title">
      <header className="processing-jobs-header">
        <div className="crest-divider" aria-hidden="true"><span /><span /></div>
        <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', flexWrap: 'wrap', gap: 'var(--space-3)' }}>
          <div>
            <p className="eyebrow">Document Intelligence Operations</p>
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
          Every approved document version moves through a multi-stage deterministic processing engine
          (Extract, Chunk, Embed, Index) before becoming accessible organizational knowledge.
        </p>
      </header>

      {/* Action Feedback Notices */}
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

      {/* Loading State */}
      {state.kind === 'loading' && (
        <div className="processing-jobs-state" role="status" aria-live="polite">
          <p>Loading processing queue and operational metrics…</p>
        </div>
      )}

      {/* Forbidden State */}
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

      {/* Error State */}
      {state.kind === 'error' && (
        <div className="processing-jobs-state processing-jobs-state-error" role="alert" aria-live="assertive">
          <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', marginBottom: 'var(--space-2)' }}>
            <AlertCircle size={18} />
            <p className="eyebrow" style={{ margin: 0 }}>Unavailable</p>
          </div>
          <p>{state.message || 'Processing jobs could not be loaded. Please verify your connection or sign out.'}</p>
        </div>
      )}

      {/* Success State */}
      {state.kind === 'success' && (
        <>
          {/* Operational KPI Metric Summary Cards */}
          <div className="processing-metrics-grid" role="region" aria-label="Operational job statistics">
            <button
              type="button"
              className={`processing-kpi-card ${statusFilter === 'all' ? 'is-active' : ''}`}
              onClick={() => setStatusFilter('all')}
              title="Show all jobs"
            >
              <div className="processing-kpi-head">
                <span className="processing-kpi-label">Total Jobs</span>
                <Layers size={16} className="processing-kpi-icon" />
              </div>
              <span className="processing-kpi-val">{state.total}</span>
              <span className="processing-kpi-sub">Across all statuses</span>
            </button>

            <button
              type="button"
              className={`processing-kpi-card ${statusFilter === 'pending' ? 'is-active' : ''}`}
              onClick={() => setStatusFilter('pending')}
              title="Filter by queued jobs"
            >
              <div className="processing-kpi-head">
                <span className="processing-kpi-label">Queued</span>
                <Clock size={16} className="processing-kpi-icon" style={{ color: 'var(--color-clay)' }} />
              </div>
              <span className="processing-kpi-val" style={{ color: 'var(--color-clay)' }}>
                {state.queuedCount}
              </span>
              <span className="processing-kpi-sub">Pending pipeline execution</span>
            </button>

            <button
              type="button"
              className={`processing-kpi-card ${statusFilter === 'running' ? 'is-active' : ''}`}
              onClick={() => setStatusFilter('running')}
              title="Filter by in-progress jobs"
            >
              <div className="processing-kpi-head">
                <span className="processing-kpi-label">In Progress</span>
                <Loader2 size={16} className="processing-kpi-icon" style={{ color: 'var(--color-sage)' }} />
              </div>
              <span className="processing-kpi-val" style={{ color: 'var(--color-sage)' }}>
                {state.runningCount}
              </span>
              <span className="processing-kpi-sub">Extracting, chunking & indexing</span>
            </button>

            <button
              type="button"
              className={`processing-kpi-card ${statusFilter === 'completed' ? 'is-active' : ''}`}
              onClick={() => setStatusFilter('completed')}
              title="Filter by completed jobs"
            >
              <div className="processing-kpi-head">
                <span className="processing-kpi-label">Completed</span>
                <CheckCircle2 size={16} className="processing-kpi-icon" style={{ color: 'var(--color-success)' }} />
              </div>
              <span className="processing-kpi-val" style={{ color: 'var(--color-success)' }}>
                {state.completedCount}
              </span>
              <span className="processing-kpi-sub">Knowledge ready</span>
            </button>

            <button
              type="button"
              className={`processing-kpi-card ${statusFilter === 'failed' ? 'is-active' : ''}`}
              onClick={() => setStatusFilter('failed')}
              title="Filter by failed jobs"
            >
              <div className="processing-kpi-head">
                <span className="processing-kpi-label">Failed</span>
                <XCircle size={16} className="processing-kpi-icon" style={{ color: 'var(--color-critical)' }} />
              </div>
              <span className="processing-kpi-val" style={{ color: 'var(--color-critical)' }}>
                {state.failedCount}
              </span>
              <span className="processing-kpi-sub">Require retry or remediation</span>
            </button>
          </div>

          {/* Search & Status Tab Toolbar */}
          <div className="processing-toolbar">
            <div className="processing-search-box">
              <Search size={15} className="processing-search-icon" />
              <input
                type="text"
                className="processing-search-input"
                placeholder="Search jobs by document name, collection, or stage…"
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.target.value)}
                aria-label="Search processing jobs"
              />
              {searchQuery && (
                <button
                  type="button"
                  className="processing-search-clear"
                  onClick={() => setSearchQuery('')}
                  aria-label="Clear search query"
                >
                  <X size={13} />
                </button>
              )}
            </div>

            <div className="documents-filters" role="group" aria-label="Filter jobs by status">
              {(
                [
                  ['all', 'All'],
                  ['pending', 'Queued'],
                  ['running', 'In Progress'],
                  ['completed', 'Completed'],
                  ['failed', 'Failed'],
                ] as const
              ).map(([filterKey, label]) => (
                <button
                  key={filterKey}
                  type="button"
                  className={`documents-filter-btn ${statusFilter === filterKey ? 'is-active' : ''}`}
                  onClick={() => setStatusFilter(filterKey as StatusFilter)}
                >
                  {label}
                </button>
              ))}
            </div>
          </div>

          {/* Jobs Table or Empty State */}
          {filteredJobs.length === 0 ? (
            <div className="processing-jobs-empty">
              <p className="eyebrow">No jobs found</p>
              <p>
                {searchQuery
                  ? `No processing jobs matched the search query "${searchQuery}".`
                  : 'No processing jobs found for the selected filter.'}
              </p>
              {searchQuery && (
                <button
                  type="button"
                  className="upload-button-secondary"
                  onClick={() => setSearchQuery('')}
                  style={{ marginTop: 'var(--space-2)' }}
                >
                  Clear search
                </button>
              )}
            </div>
          ) : (
            <ProcessingJobsTable
              jobs={filteredJobs}
              onRetry={handleRetry}
              retryingJobId={retryingJobId}
            />
          )}

          <p className="processing-jobs-footnote">
            CleverCrest Processing Engine — Document processing executes multi-stage extraction,
            normalization, and structure-aware chunking with deterministic provenance tracking.
          </p>
        </>
      )}
    </section>
  )
}

export default ProcessingJobsPage
