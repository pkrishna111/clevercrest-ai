import { useCallback, useEffect, useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import {
  Clock,
  CheckCircle2,
  FileCheck2,
  AlertTriangle,
  RefreshCw,
  Files,
} from 'lucide-react'
import { routePaths } from '../../app/router/routes'
import { getApprovalQueue, type ApprovalQueueItem } from './approvalQueueApi'
import { ApprovalQueueTable } from './components/ApprovalQueueTable'
import { useActiveOrg } from '../../app/auth/ActiveOrgContext'
import {
  PageContainer,
  PageHeader,
  Button,
  SearchInput,
  Select,
  SegmentedControl,
  EmptyState,
  Alert,
  Pagination,
  Skeleton,
  KnowledgeFilterBar,
} from '../../components/ui'

type StatusFilter = 'all' | 'pending' | 'in_review' | 'approved' | 'needs_changes'

export function ApprovalQueuePage() {
  const { activeOrg, loading: orgLoading } = useActiveOrg()
  const [items, setItems] = useState<ApprovalQueueItem[]>([])
  const [loading, setLoading] = useState(true)
  const [hasLoadedOnce, setHasLoadedOnce] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [reloadKey, setReloadKey] = useState(0)

  const refreshQueue = useCallback(() => setReloadKey((k) => k + 1), [])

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

  // Pagination state
  const [currentPage, setCurrentPage] = useState(1)
  const [pageSize, setPageSize] = useState(10)

  // Fetch all items so we can derive exact KPI metrics and filter smoothly
  useEffect(() => {
    if (!activeOrg || orgLoading) return
    let cancelled = false

    void (async () => {
      setLoading(true)
      setError(null)

      const res = await getApprovalQueue('all', activeOrg.id)
      if (cancelled) return
      setLoading(false)
      setHasLoadedOnce(true)

      if (res.kind === 'success') {
        setItems(res.items)
      } else if (res.kind === 'forbidden') {
        setError(res.message || 'You do not have permission to access the approval queue.')
      } else {
        setError('Failed to load approval queue items.')
      }
    })()

    return () => {
      cancelled = true
    }
  }, [activeOrg, orgLoading, reloadKey])

  // Derive exact KPI counts
  const metrics = useMemo(() => {
    let pending = 0
    let inReview = 0
    let approved = 0
    let needsChanges = 0

    for (const item of items) {
      if (item.status === 'submitted') {
        pending++
      } else if (item.status === 'under_review') {
        inReview++
      } else if (item.status === 'approved' || item.status === 'published') {
        approved++
      } else if (item.status === 'rejected' || item.status === 'revision_requested') {
        needsChanges++
      }
    }

    return { total: items.length, pending, inReview, approved, needsChanges }
  }, [items])

  // Available collections for filter dropdown
  const availableCollections = useMemo(() => {
    const map = new Map<string, string>()
    items.forEach((item) => {
      if (item.collectionId && item.collectionName) {
        map.set(item.collectionId, item.collectionName)
      }
    })
    return Array.from(map.entries()).sort((a, b) => a[1].localeCompare(b[1]))
  }, [items])

  // Filtered dataset
  const filteredItems = useMemo(() => {
    let list = items

    // Status filter
    if (statusFilter === 'pending') {
      list = list.filter((i) => i.status === 'submitted')
    } else if (statusFilter === 'in_review') {
      list = list.filter((i) => i.status === 'under_review')
    } else if (statusFilter === 'approved') {
      list = list.filter((i) => i.status === 'approved' || i.status === 'published')
    } else if (statusFilter === 'needs_changes') {
      list = list.filter((i) => i.status === 'rejected' || i.status === 'revision_requested')
    }

    // Collection filter
    if (collectionFilter) {
      list = list.filter((i) => i.collectionId === collectionFilter)
    }

    // Search query
    if (debouncedSearch.trim()) {
      const q = debouncedSearch.toLowerCase().trim()
      list = list.filter(
        (i) =>
          i.documentName.toLowerCase().includes(q) ||
          i.collectionName.toLowerCase().includes(q) ||
          i.uploaderName.toLowerCase().includes(q) ||
          i.fileType.toLowerCase().includes(q) ||
          (i.reviewerName && i.reviewerName.toLowerCase().includes(q)),
      )
    }

    return list
  }, [items, statusFilter, collectionFilter, debouncedSearch])

  // Pagination calculations
  const totalItems = filteredItems.length
  const totalPages = Math.max(1, Math.ceil(totalItems / pageSize))

  const paginatedItems = useMemo(() => {
    const start = (currentPage - 1) * pageSize
    return filteredItems.slice(start, start + pageSize)
  }, [filteredItems, currentPage, pageSize])

  return (
    <PageContainer className="approval-queue-page">
      <PageHeader
        eyebrow="Operations & Governance"
        title="Approval Queue"
        description="Review submitted knowledge assets and manage document governance."
        showCrestDivider
        actions={
          <div style={{ display: 'flex', alignItems: 'center', gap: 'var(--space-2)' }}>
            <Button
              variant="secondary"
              size="md"
              onClick={refreshQueue}
              disabled={loading}
              iconLeft={<RefreshCw size={15} />}
            >
              Refresh Queue
            </Button>
            <Link to={routePaths.documents} style={{ textDecoration: 'none' }}>
              <Button variant="outline" size="md" iconLeft={<Files size={15} />}>
                View All Documents
              </Button>
            </Link>
          </div>
        }
      />

      {error && (
        <Alert tone="error" style={{ marginBottom: 'var(--space-4)' }}>
          {error}
        </Alert>
      )}

      {/* 4 KPI Summary Cards (Coordinated Skeleton on Initial Load) */}
      <div className="approval-kpi-grid">
        {loading && !hasLoadedOnce ? (
          <>
            {[1, 2, 3, 4].map((i) => (
              <div key={i} className="approval-kpi-card is-loading">
                <div className="approval-kpi-head">
                  <Skeleton height="0.875rem" width="5rem" />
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
              className={`approval-kpi-card ${statusFilter === 'pending' ? 'is-active' : ''}`}
              onClick={() => {
                setStatusFilter(statusFilter === 'pending' ? 'all' : 'pending')
                setCurrentPage(1)
              }}
              title="Filter by Pending Review"
            >
              <div className="approval-kpi-head">
                <span className="approval-kpi-label">Pending Review</span>
                <Clock size={16} style={{ color: 'var(--color-clay)' }} />
              </div>
              <span className="approval-kpi-val" style={{ color: 'var(--color-clay)' }}>
                {metrics.pending}
              </span>
              <span className="approval-kpi-sub">Awaiting reviewer action</span>
            </button>

            <button
              type="button"
              className={`approval-kpi-card ${statusFilter === 'in_review' ? 'is-active' : ''}`}
              onClick={() => {
                setStatusFilter(statusFilter === 'in_review' ? 'all' : 'in_review')
                setCurrentPage(1)
              }}
              title="Filter by In Review"
            >
              <div className="approval-kpi-head">
                <span className="approval-kpi-label">In Review</span>
                <FileCheck2 size={16} style={{ color: 'var(--color-brand)' }} />
              </div>
              <span className="approval-kpi-val" style={{ color: 'var(--color-brand)' }}>
                {metrics.inReview}
              </span>
              <span className="approval-kpi-sub">Claimed by reviewers</span>
            </button>

            <button
              type="button"
              className={`approval-kpi-card ${statusFilter === 'approved' ? 'is-active' : ''}`}
              onClick={() => {
                setStatusFilter(statusFilter === 'approved' ? 'all' : 'approved')
                setCurrentPage(1)
              }}
              title="Filter by Approved"
            >
              <div className="approval-kpi-head">
                <span className="approval-kpi-label">Approved</span>
                <CheckCircle2 size={16} style={{ color: 'var(--color-success)' }} />
              </div>
              <span className="approval-kpi-val" style={{ color: 'var(--color-success)' }}>
                {metrics.approved}
              </span>
              <span className="approval-kpi-sub">Ready for publication</span>
            </button>

            <button
              type="button"
              className={`approval-kpi-card ${statusFilter === 'needs_changes' ? 'is-active' : ''}`}
              onClick={() => {
                setStatusFilter(statusFilter === 'needs_changes' ? 'all' : 'needs_changes')
                setCurrentPage(1)
              }}
              title="Filter by Rejected or Revision Requested"
            >
              <div className="approval-kpi-head">
                <span className="approval-kpi-label">Needs Changes</span>
                <AlertTriangle size={16} style={{ color: 'var(--color-critical)' }} />
              </div>
              <span className="approval-kpi-val" style={{ color: 'var(--color-critical)' }}>
                {metrics.needsChanges}
              </span>
              <span className="approval-kpi-sub">Rejected or revision requested</span>
            </button>
          </>
        )}
      </div>

      {/* Filter Toolbar — Shared KnowledgeFilterBar */}
      <KnowledgeFilterBar
        search={
          <SearchInput
            placeholder="Search by document name, uploader, or collection…"
            value={searchQuery}
            onChange={(e) => {
              setSearchQuery(e.target.value)
              setCurrentPage(1)
            }}
            onClear={() => {
              setSearchQuery('')
              setCurrentPage(1)
            }}
          />
        }
        statusFilter={
          <SegmentedControl<StatusFilter>
            value={statusFilter}
            onChange={(val) => {
              setStatusFilter(val)
              setCurrentPage(1)
            }}
            options={[
              { value: 'all', label: 'All' },
              { value: 'pending', label: 'Pending' },
              { value: 'in_review', label: 'In Review' },
              { value: 'approved', label: 'Approved' },
              { value: 'needs_changes', label: 'Needs Changes' },
            ]}
          />
        }
        filter={
          availableCollections.length > 0 ? (
            <Select
              value={collectionFilter}
              onChange={(e) => {
                setCollectionFilter(e.target.value)
                setCurrentPage(1)
              }}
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
                setCurrentPage(1)
              }}
            >
              Clear filters
            </Button>
          ) : undefined
        }
        count={
          loading && !hasLoadedOnce ? (
            <Skeleton height="1.125rem" width="5.5rem" />
          ) : (
            <span className="approval-count">
              {filteredItems.length} {filteredItems.length === 1 ? 'document' : 'documents'}
            </span>
          )
        }
      />

      {/* Approval Queue Data Table */}
      <ApprovalQueueTable
        items={paginatedItems}
        isLoading={loading}
        emptyState={
          <EmptyState
            title={
              debouncedSearch || statusFilter !== 'all' || collectionFilter
                ? 'No matching documents'
                : 'No documents awaiting review'
            }
            description={
              debouncedSearch || statusFilter !== 'all' || collectionFilter
                ? 'Try adjusting your search query, status, or collection filter.'
                : 'Submitted documents will appear here when ready for governance evaluation.'
            }
            action={
              <Link to={routePaths.documents} style={{ textDecoration: 'none' }}>
                <Button variant="secondary" iconLeft={<Files size={15} />}>
                  Explore Documents
                </Button>
              </Link>
            }
          />
        }
      />

      {/* Pagination Controls */}
      {totalItems > 0 && (
        <div className="approval-pagination-wrap">
          <Pagination
            currentPage={currentPage}
            totalPages={totalPages}
            pageSize={pageSize}
            totalItems={totalItems}
            onPageChange={setCurrentPage}
            onPageSizeChange={(newSize) => {
              setPageSize(newSize)
              setCurrentPage(1)
            }}
            pageSizeOptions={[10, 20, 50]}
          />
        </div>
      )}
    </PageContainer>
  )
}

export default ApprovalQueuePage
