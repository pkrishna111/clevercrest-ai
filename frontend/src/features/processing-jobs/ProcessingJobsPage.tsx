import { useEffect, useMemo, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import {
  Layers,
  Clock,
  Loader2,
  CheckCircle2,
  XCircle,
  RefreshCw,
  RotateCcw,
  AlertTriangle,
} from 'lucide-react'
import { routePaths } from '../../app/router/routes'
import { useActiveOrg } from '../../app/auth/ActiveOrgContext'
import {
  getProcessingJobs,
  retryProcessingJob,
  type ProcessingJob,
  type ProcessingStage,
} from './processingJobsApi'
import { ProcessingJobsTable } from './components/ProcessingJobsTable'
import {
  PageContainer,
  PageHeader,
  Button,
  SearchInput,
  Select,
  SegmentedControl,
  EmptyState,
  Alert,
  Drawer,
  StatusChip,
  Badge,
  ConfirmationDialog,
  StageStepper,
  Skeleton,
  KnowledgeFilterBar,
  type StageStep,
  type StageStepState,
} from '../../components/ui'
import { useToast } from '../../components/ui/useToast'

type StatusFilter = 'all' | 'pending' | 'running' | 'completed' | 'failed'

function formatDateTime(iso: string | null): string {
  if (!iso) return '—'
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

export function ProcessingJobsPage() {
  const toast = useToast()
  const { activeOrg, loading: orgLoading } = useActiveOrg()

  const [jobs, setJobs] = useState<ProcessingJob[]>([])
  const [loading, setLoading] = useState(true)
  const [hasLoadedOnce, setHasLoadedOnce] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [lastRefreshedAt, setLastRefreshedAt] = useState<string | null>(null)
  const [reloadKey, setReloadKey] = useState(0)

  // Filter toolbar state
  const [statusFilter, setStatusFilter] = useState<StatusFilter>('all')
  const [searchQuery, setSearchQuery] = useState('')
  const [debouncedSearch, setDebouncedSearch] = useState('')
  const [collectionFilter, setCollectionFilter] = useState('')

  // Debounce search 350ms
  useEffect(() => {
    const timer = setTimeout(() => {
      setDebouncedSearch(searchQuery)
    }, 350)
    return () => clearTimeout(timer)
  }, [searchQuery])

  // Drawer / Inspection state
  const [inspectedJob, setInspectedJob] = useState<ProcessingJob | null>(null)

  // Retry Confirmation State
  const [retryingJob, setRetryingJob] = useState<ProcessingJob | null>(null)
  const [submittingRetry, setSubmittingRetry] = useState(false)

  // Polling tracker
  const isFetchingRef = useRef(false)

  // Initial load and reload key trigger
  useEffect(() => {
    if (!activeOrg || orgLoading) return
    let cancelled = false

    void (async () => {
      setLoading(true)
      const res = await getProcessingJobs(undefined, activeOrg.id)
      if (cancelled) return
      setLoading(false)
      setHasLoadedOnce(true)

      if (res.kind === 'success') {
        setJobs(res.jobs)
        setLastRefreshedAt(new Date().toLocaleTimeString())
        setError(null)
      } else if (res.kind === 'forbidden') {
        setError(res.message || 'You do not have permission to view processing jobs.')
      } else {
        setError('Failed to load processing jobs.')
      }
    })()

    return () => {
      cancelled = true
    }
  }, [activeOrg, orgLoading, reloadKey])

  // Derive counts from actual jobs dataset
  const metrics = useMemo(() => {
    let queued = 0
    let running = 0
    let completed = 0
    let failed = 0

    for (const j of jobs) {
      if (j.status === 'pending' || j.status === 'retry') {
        queued++
      } else if (
        j.status === 'processing' ||
        j.status === 'ocr' ||
        j.status === 'chunking' ||
        j.status === 'embedding'
      ) {
        running++
      } else if (j.status === 'completed') {
        completed++
      } else if (j.status === 'failed') {
        failed++
      }
    }

    return { total: jobs.length, queued, running, completed, failed }
  }, [jobs])

  // Smart polling: poll silently every 10s while jobs are active, stop when all jobs reach terminal states
  useEffect(() => {
    const hasActiveJobs = metrics.queued > 0 || metrics.running > 0
    if (!hasActiveJobs || !activeOrg) return

    const timer = window.setInterval(async () => {
      if (isFetchingRef.current) return
      isFetchingRef.current = true
      const res = await getProcessingJobs(undefined, activeOrg.id)
      isFetchingRef.current = false
      if (res.kind === 'success') {
        setJobs(res.jobs)
        setLastRefreshedAt(new Date().toLocaleTimeString())
      }
    }, 10000)

    return () => {
      clearInterval(timer)
    }
  }, [metrics.queued, metrics.running, activeOrg])

  // Available collections for dropdown filter
  const availableCollections = useMemo(() => {
    const map = new Map<string, string>()
    jobs.forEach((j) => {
      if (j.collectionId && j.collectionName) {
        map.set(j.collectionId, j.collectionName)
      }
    })
    return Array.from(map.entries()).sort((a, b) => a[1].localeCompare(b[1]))
  }, [jobs])

  // Filtered dataset
  const filteredJobs = useMemo(() => {
    let list = jobs

    if (statusFilter === 'pending') {
      list = list.filter((j) => j.status === 'pending' || j.status === 'retry')
    } else if (statusFilter === 'running') {
      list = list.filter(
        (j) =>
          j.status === 'processing' ||
          j.status === 'ocr' ||
          j.status === 'chunking' ||
          j.status === 'embedding',
      )
    } else if (statusFilter === 'completed') {
      list = list.filter((j) => j.status === 'completed')
    } else if (statusFilter === 'failed') {
      list = list.filter((j) => j.status === 'failed')
    }

    if (collectionFilter) {
      list = list.filter((j) => j.collectionId === collectionFilter)
    }

    if (debouncedSearch.trim()) {
      const q = debouncedSearch.toLowerCase().trim()
      list = list.filter(
        (j) =>
          j.documentName.toLowerCase().includes(q) ||
          j.collectionName.toLowerCase().includes(q) ||
          j.fileType.toLowerCase().includes(q) ||
          j.version.toLowerCase().includes(q) ||
          j.currentStage.toLowerCase().includes(q),
      )
    }

    return list
  }, [jobs, statusFilter, collectionFilter, debouncedSearch])

  // Retry handler
  const handleConfirmRetry = async () => {
    if (!retryingJob || !activeOrg) return

    setSubmittingRetry(true)
    const res = await retryProcessingJob(retryingJob.id, activeOrg.id)
    setSubmittingRetry(false)

    if (res.kind === 'success') {
      toast.success('Processing job retry scheduled successfully.')
      setRetryingJob(null)
      // Update inspected job if open
      if (inspectedJob && inspectedJob.id === retryingJob.id) {
        setInspectedJob(res.job)
      }
      setReloadKey((k) => k + 1)
    } else {
      toast.error(res.message || 'Failed to retry processing job.')
    }
  }

  // Convert job stages to StageStepper steps
  const stepperSteps = useMemo<StageStep[]>(() => {
    if (!inspectedJob) return []

    const stageMap: Record<string, ProcessingStage> = {}
    ;(inspectedJob.stages || []).forEach((st) => {
      stageMap[st.id] = st
    })

    const standardStages: { id: string; label: string; desc: string }[] = [
      { id: 'upload', label: '1. Upload', desc: 'Document version binary verified & stored' },
      { id: 'extract', label: '2. Extract', desc: 'Text & metadata extraction (OCR parsing)' },
      { id: 'chunk', label: '3. Chunk', desc: 'Deterministic structure-aware chunking' },
      { id: 'embed', label: '4. Embed', desc: 'Dense vector embeddings generated' },
      { id: 'index', label: '5. Index', desc: 'Vectors & keyword inverted indexes synchronized' },
      { id: 'ready', label: '6. Knowledge Ready', desc: 'Fully queryable by AI Assistant' },
    ]

    return standardStages.map((st) => {
      const live = stageMap[st.id]
      let stepState: StageStepState = 'upcoming'

      if (live) {
        stepState = live.state as StageStepState
      } else if (inspectedJob.status === 'completed') {
        stepState = 'completed'
      }

      return {
        id: st.id,
        label: st.label,
        state: stepState,
        description: st.desc,
      }
    })
  }, [inspectedJob])

  return (
    <PageContainer className="processing-jobs-page">
      <PageHeader
        eyebrow="Operations & Ingestion Engine"
        title="Processing Jobs"
        description="Monitor multi-stage document extraction, chunking, embedding, and knowledge readiness."
        showCrestDivider
        actions={
          <div style={{ display: 'flex', alignItems: 'center', gap: 'var(--space-2)' }}>
            {lastRefreshedAt && (
              <span
                style={{
                  fontSize: 'var(--font-size-metadata)',
                  color: 'var(--color-muted)',
                  marginRight: 'var(--space-1)',
                }}
              >
                Updated {lastRefreshedAt}
              </span>
            )}
            <Button
              variant="secondary"
              size="md"
              onClick={() => setReloadKey((k) => k + 1)}
              disabled={loading}
              iconLeft={<RefreshCw size={15} />}
            >
              Refresh
            </Button>
          </div>
        }
      />

      {error && (
        <Alert tone="error" style={{ marginBottom: 'var(--space-4)' }}>
          {error}
        </Alert>
      )}

      {/* 5 KPI Summary Cards (Coordinated Skeleton on Initial Load) */}
      <div className="processing-metrics-grid">
        {loading && !hasLoadedOnce ? (
          <>
            {[1, 2, 3, 4, 5].map((i) => (
              <div key={i} className="processing-kpi-card is-loading">
                <div className="processing-kpi-head">
                  <Skeleton height="0.875rem" width="4.5rem" />
                  <Skeleton variant="circular" width="1.25rem" height="1.25rem" />
                </div>
                <Skeleton height="2rem" width="3rem" style={{ margin: 'var(--space-2) 0' }} />
                <Skeleton height="0.75rem" width="6.5rem" />
              </div>
            ))}
          </>
        ) : (
          <>
            <button
              type="button"
              className={`processing-kpi-card ${statusFilter === 'all' ? 'is-active' : ''}`}
              onClick={() => setStatusFilter('all')}
              title="Show All Jobs"
            >
              <div className="processing-kpi-head">
                <span className="processing-kpi-label">Total Jobs</span>
                <Layers size={16} style={{ color: 'var(--color-muted)' }} />
              </div>
              <span className="processing-kpi-val">{metrics.total}</span>
              <span className="processing-kpi-sub">Across all statuses</span>
            </button>

            <button
              type="button"
              className={`processing-kpi-card ${statusFilter === 'pending' ? 'is-active' : ''}`}
              onClick={() => setStatusFilter(statusFilter === 'pending' ? 'all' : 'pending')}
              title="Filter by Queued"
            >
              <div className="processing-kpi-head">
                <span className="processing-kpi-label">Queued</span>
                <Clock size={16} style={{ color: 'var(--color-clay)' }} />
              </div>
              <span className="processing-kpi-val" style={{ color: 'var(--color-clay)' }}>
                {metrics.queued}
              </span>
              <span className="processing-kpi-sub">Awaiting worker execution</span>
            </button>

            <button
              type="button"
              className={`processing-kpi-card ${statusFilter === 'running' ? 'is-active' : ''}`}
              onClick={() => setStatusFilter(statusFilter === 'running' ? 'all' : 'running')}
              title="Filter by In Progress"
            >
              <div className="processing-kpi-head">
                <span className="processing-kpi-label">In Progress</span>
                <Loader2 size={16} style={{ color: 'var(--color-brand)' }} />
              </div>
              <span className="processing-kpi-val" style={{ color: 'var(--color-brand)' }}>
                {metrics.running}
              </span>
              <span className="processing-kpi-sub">Extracting & indexing</span>
            </button>

            <button
              type="button"
              className={`processing-kpi-card ${statusFilter === 'completed' ? 'is-active' : ''}`}
              onClick={() => setStatusFilter(statusFilter === 'completed' ? 'all' : 'completed')}
              title="Filter by Completed"
            >
              <div className="processing-kpi-head">
                <span className="processing-kpi-label">Completed</span>
                <CheckCircle2 size={16} style={{ color: 'var(--color-success)' }} />
              </div>
              <span className="processing-kpi-val" style={{ color: 'var(--color-success)' }}>
                {metrics.completed}
              </span>
              <span className="processing-kpi-sub">Knowledge ready</span>
            </button>

            <button
              type="button"
              className={`processing-kpi-card ${statusFilter === 'failed' ? 'is-active' : ''}`}
              onClick={() => setStatusFilter(statusFilter === 'failed' ? 'all' : 'failed')}
              title="Filter by Failed"
            >
              <div className="processing-kpi-head">
                <span className="processing-kpi-label">Failed</span>
                <XCircle size={16} style={{ color: 'var(--color-critical)' }} />
              </div>
              <span className="processing-kpi-val" style={{ color: 'var(--color-critical)' }}>
                {metrics.failed}
              </span>
              <span className="processing-kpi-sub">Requires retry</span>
            </button>
          </>
        )}
      </div>

      {/* Filter Toolbar — Shared KnowledgeFilterBar */}
      <KnowledgeFilterBar
        search={
          <SearchInput
            placeholder="Search by document name, collection, or stage…"
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.target.value)}
            onClear={() => setSearchQuery('')}
          />
        }
        statusFilter={
          <SegmentedControl<StatusFilter>
            value={statusFilter}
            onChange={(val) => setStatusFilter(val)}
            options={[
              { value: 'all', label: 'All' },
              { value: 'pending', label: 'Queued' },
              { value: 'running', label: 'In Progress' },
              { value: 'completed', label: 'Completed' },
              { value: 'failed', label: 'Failed' },
            ]}
          />
        }
        filter={
          availableCollections.length > 0 ? (
            <Select
              value={collectionFilter}
              onChange={(e) => setCollectionFilter(e.target.value)}
              aria-label="Filter by collection"
            >
              <option value="">All Collections</option>
              {availableCollections.map(([colId, colName]) => (
                <option key={colId} value={colId}>
                  {colName}
                </option>
              ))}
            </Select>
          ) : undefined
        }
        actions={
          (statusFilter !== 'all' || collectionFilter || searchQuery) ? (
            <Button
              variant="ghost"
              size="sm"
              onClick={() => {
                setStatusFilter('all')
                setCollectionFilter('')
                setSearchQuery('')
              }}
            >
              Clear filters
            </Button>
          ) : undefined
        }
        count={
          loading && !hasLoadedOnce ? (
            <Skeleton height="1.125rem" width="4rem" />
          ) : (
            <span className="processing-count">
              {filteredJobs.length} {filteredJobs.length === 1 ? 'job' : 'jobs'}
            </span>
          )
        }
      />

      {/* Processing Jobs Data Table */}
      <ProcessingJobsTable
        jobs={filteredJobs}
        isLoading={loading}
        onSelectJob={(job) => {
          setInspectedJob(job)
        }}
        onRetry={(job) => setRetryingJob(job)}
        emptyState={
          <EmptyState
            title={
              debouncedSearch || statusFilter !== 'all' || collectionFilter
                ? 'No matching processing jobs'
                : 'No processing jobs on file'
            }
            description={
              debouncedSearch || statusFilter !== 'all' || collectionFilter
                ? 'Try adjusting your search query, status, or collection filter.'
                : 'Approved document versions will automatically initialize jobs here.'
            }
            action={
              <Link to={routePaths.approvalQueue} style={{ textDecoration: 'none' }}>
                <Button variant="secondary">Go to Approval Queue</Button>
              </Link>
            }
          />
        }
      />

      {/* RIGHT-SIDE DRAWER: Lifecycle Stepper & Diagnostics */}
      <Drawer
        isOpen={Boolean(inspectedJob)}
        onClose={() => {
          setInspectedJob(null)
        }}
        title={
          <div style={{ display: 'flex', alignItems: 'center', gap: 'var(--space-2)' }}>
            <span style={{ overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
              {inspectedJob?.documentName}
            </span>
            <Badge tone="brand" size="sm" variant="outline">
              {inspectedJob?.version}
            </Badge>
          </div>
        }
        subtitle={`Collection: ${inspectedJob?.collectionName}`}
        width={560}
      >
        {inspectedJob && (
          <div className="processing-drawer-body">
            {/* Metadata Summary */}
            <div className="processing-drawer-meta-grid">
              <div>
                <div className="processing-drawer-meta-label">Job ID</div>
                <div className="processing-drawer-meta-val">{inspectedJob.id.slice(0, 8)}…</div>
              </div>
              <div>
                <div className="processing-drawer-meta-label">Current Status</div>
                <StatusChip status={inspectedJob.status} />
              </div>
              <div>
                <div className="processing-drawer-meta-label">Started</div>
                <div className="processing-drawer-meta-val">
                  {formatDateTime(inspectedJob.startedAt)}
                </div>
              </div>
              <div>
                <div className="processing-drawer-meta-label">Execution Duration</div>
                <div className="processing-drawer-meta-val">
                  {calculateDuration(inspectedJob.startedAt, inspectedJob.completedAt) || '—'}
                </div>
              </div>
            </div>

            {/* Failure Diagnostics Box */}
            {inspectedJob.status === 'failed' && (
              <div className="processing-diagnostics-card">
                <div className="processing-diagnostics-head">
                  <AlertTriangle size={16} />
                  <span>Worker Execution Failure</span>
                </div>
                <p
                  style={{
                    fontSize: 'var(--font-size-metadata)',
                    color: 'var(--color-critical)',
                    margin: '0 0 var(--space-2)',
                  }}
                >
                  Stage:{' '}
                  <strong>{inspectedJob.currentStage.toUpperCase()}</strong>
                </p>
                {inspectedJob.errorMessage && (
                  <pre className="processing-diagnostics-text">
                    {inspectedJob.errorMessage}
                  </pre>
                )}
                {inspectedJob.canRetry && (
                  <Button
                    variant="danger"
                    size="sm"
                    onClick={() => setRetryingJob(inspectedJob)}
                    iconLeft={<RotateCcw size={13} />}
                    style={{ marginTop: 'var(--space-3)' }}
                  >
                    Retry Failed Job
                  </Button>
                )}
              </div>
            )}

            {/* 6-Stage Lifecycle Stepper */}
            <div>
              <h3
                style={{
                  fontSize: 'var(--font-size-body)',
                  fontWeight: 600,
                  margin: '0 0 var(--space-3) 0',
                  color: 'var(--color-ink)',
                }}
              >
                Deterministic Ingestion Pipeline
              </h3>
              <StageStepper steps={stepperSteps} orientation="vertical" />
            </div>
          </div>
        )}
      </Drawer>

      {/* CONFIRMATION DIALOG: Retry Job */}
      <ConfirmationDialog
        isOpen={Boolean(retryingJob)}
        onClose={() => setRetryingJob(null)}
        onConfirm={handleConfirmRetry}
        title="Retry Processing Job"
        message={
          <div>
            <p style={{ margin: '0 0 var(--space-2) 0' }}>
              Are you sure you want to retry the processing pipeline for{' '}
              <strong>{retryingJob?.documentName}</strong> ({retryingJob?.version})?
            </p>
            <p style={{ margin: 0, fontSize: 'var(--font-size-metadata)', color: 'var(--color-muted)' }}>
              This will reset the job status to queued and re-execute extraction, chunking, and embedding.
            </p>
          </div>
        }
        variant="warning"
        isLoading={submittingRetry}
        confirmLabel="Confirm Retry"
      />
    </PageContainer>
  )
}

export default ProcessingJobsPage
