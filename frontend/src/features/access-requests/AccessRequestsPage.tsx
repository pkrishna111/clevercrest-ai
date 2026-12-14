import { useCallback, useEffect, useMemo, useState, type FormEvent } from 'react'
import {
  Clock,
  CheckCircle2,
  XCircle,
  Ban,
  Plus,
  RefreshCw,
  FolderLock,
  UserCheck,
  ShieldAlert,
} from 'lucide-react'
import {
  createAccessRequest,
  getRequestableCollections,
  getRequestableDepartments,
  listAccessRequests,
  reviewAccessRequest,
  revokeAccessRequest,
  type AccessRequestItem,
  type AccessRequestStatus,
  type RequestableCollection,
  type RequestableDepartment,
} from './accessRequestsApi'
import { useActiveOrg } from '../../app/auth/ActiveOrgContext'
import { useAuth } from '../../app/auth/useAuth'
import {
  PageContainer,
  PageHeader,
  DataTable,
  Modal,
  ConfirmationDialog,
  EmptyState,
  StatusChip,
  Badge,
  Avatar,
  SearchInput,
  Select,
  Textarea,
  Button,
  FormField,
  Alert,
  SegmentedControl,
  Tabs,
  Pagination,
  Skeleton,
  KnowledgeFilterBar,
  type ColumnDef,
} from '../../components/ui'
import { useToast } from '../../components/ui/useToast'

type ActiveTab = 'incoming' | 'my_requests'
type StatusFilter = 'all' | AccessRequestStatus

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

export function AccessRequestsPage() {
  const toast = useToast()
  const { activeOrg, loading: orgLoading } = useActiveOrg()
  const { currentUser } = useAuth()

  // Permissions check
  const canManage = useMemo(() => {
    if (!activeOrg) return false
    const role = (activeOrg.role_name || '').toLowerCase()
    if (activeOrg.role_is_system && (role === 'owner' || role === 'admin')) {
      return true
    }
    const perms = activeOrg.permissions || []
    return perms.includes('collections.manage') || perms.includes('organization.manage')
  }, [activeOrg])

  // Primary Workspace Tab (Managers see Incoming vs My Requests; standard members see only My Requests)
  const [selectedTab, setSelectedTab] = useState<ActiveTab>('incoming')
  const activeTab: ActiveTab = canManage ? selectedTab : 'my_requests'
  const setActiveTab = setSelectedTab

  // Data Loading
  const [requests, setRequests] = useState<AccessRequestItem[]>([])
  const [loading, setLoading] = useState(true)
  const [hasLoadedOnce, setHasLoadedOnce] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [reloadKey, setReloadKey] = useState(0)
  const refreshData = useCallback(() => setReloadKey((k) => k + 1), [])

  // Filter Toolbar State
  const [statusFilter, setStatusFilter] = useState<StatusFilter>('all')
  const [searchQuery, setSearchQuery] = useState('')
  const [debouncedSearch, setDebouncedSearch] = useState('')
  const [departmentFilter, setDepartmentFilter] = useState('')

  // Debounce search query 350ms
  useEffect(() => {
    const timer = setTimeout(() => {
      setDebouncedSearch(searchQuery)
    }, 350)
    return () => clearTimeout(timer)
  }, [searchQuery])

  // Pagination state
  const [currentPage, setCurrentPage] = useState(1)
  const [pageSize, setPageSize] = useState(10)

  // Create Request Modal State
  const [showCreateModal, setShowCreateModal] = useState(false)
  const [requestableDepartments, setRequestableDepartments] = useState<RequestableDepartment[]>([])
  const [selectedDeptKey, setSelectedDeptKey] = useState('')
  const [loadingDepartments, setLoadingDepartments] = useState(false)
  const [requestableCollections, setRequestableCollections] = useState<RequestableCollection[]>([])
  const [selectedCollectionId, setSelectedCollectionId] = useState('')
  const [loadingCollections, setLoadingCollections] = useState(false)
  const [requestReason, setRequestReason] = useState('')
  const [createSubmitting, setCreateSubmitting] = useState(false)
  const [createError, setCreateError] = useState<string | null>(null)

  // Inspection / Review Modal State
  const [selectedRequest, setSelectedRequest] = useState<AccessRequestItem | null>(null)
  const [reviewDecision, setReviewDecision] = useState<'approved' | 'rejected'>('approved')
  const [reviewComment, setReviewComment] = useState('')
  const [reviewSubmitting, setReviewSubmitting] = useState(false)
  const [reviewError, setReviewError] = useState<string | null>(null)

  // Revocation Confirmation State
  const [revokeTarget, setRevokeTarget] = useState<AccessRequestItem | null>(null)
  const [revokeComment, setRevokeComment] = useState('')
  const [revokeSubmitting, setRevokeSubmitting] = useState(false)

  // Load access requests
  useEffect(() => {
    if (!activeOrg || orgLoading) return
    let cancelled = false

    void (async () => {
      setLoading(true)
      setError(null)

      const res = await listAccessRequests(undefined, activeOrg.id)
      if (cancelled) return
      setLoading(false)
      setHasLoadedOnce(true)

      if (res.kind === 'success') {
        setRequests(res.requests)
      } else if (res.kind === 'forbidden') {
        setError('You do not have permission to access collection requests.')
      } else {
        setError('Failed to load collection access requests.')
      }
    })()

    return () => {
      cancelled = true
    }
  }, [activeOrg, orgLoading, reloadKey])

  // Partition requests into Incoming (to review) and My Requests (submitted by caller)
  const currentUserId = currentUser?.id

  const incomingRequests = useMemo(() => {
    if (!canManage) return []
    // Incoming requests: all requests in organization
    return requests
  }, [requests, canManage])

  const myRequests = useMemo(() => {
    if (!currentUserId) return requests
    return requests.filter((r) => r.requesterUserId === currentUserId)
  }, [requests, currentUserId])

  // Active dataset depending on activeTab
  const activeDataset = activeTab === 'incoming' && canManage ? incomingRequests : myRequests

  // Derived KPI metrics for the active tab dataset
  const metrics = useMemo(() => {
    let pending = 0
    let approved = 0
    let rejected = 0
    let revoked = 0

    for (const r of activeDataset) {
      if (r.status === 'pending') pending++
      else if (r.status === 'approved') approved++
      else if (r.status === 'rejected') rejected++
      else if (r.status === 'revoked') revoked++
    }

    return { total: activeDataset.length, pending, approved, rejected, revoked }
  }, [activeDataset])

  // Departments available in active dataset for filter dropdown
  const availableDepartments = useMemo(() => {
    const set = new Set<string>()
    activeDataset.forEach((r) => {
      if (r.departmentName) set.add(r.departmentName)
    })
    return Array.from(set).sort()
  }, [activeDataset])

  // Filtered requests according to toolbar
  const filteredRequests = useMemo(() => {
    let list = activeDataset

    if (statusFilter !== 'all') {
      list = list.filter((r) => r.status === statusFilter)
    }

    if (departmentFilter) {
      if (departmentFilter === '__org_wide__') {
        list = list.filter((r) => !r.departmentId || !r.departmentName)
      } else {
        list = list.filter((r) => r.departmentName === departmentFilter)
      }
    }

    if (debouncedSearch.trim()) {
      const q = debouncedSearch.toLowerCase().trim()
      list = list.filter(
        (r) =>
          r.collectionName.toLowerCase().includes(q) ||
          r.requesterName.toLowerCase().includes(q) ||
          r.requesterEmail.toLowerCase().includes(q) ||
          (r.departmentName && r.departmentName.toLowerCase().includes(q)) ||
          r.reason.toLowerCase().includes(q),
      )
    }

    return list
  }, [activeDataset, statusFilter, departmentFilter, debouncedSearch])

  // Pagination calculations
  const totalItems = filteredRequests.length
  const totalPages = Math.max(1, Math.ceil(totalItems / pageSize))

  const paginatedRequests = useMemo(() => {
    const start = (currentPage - 1) * pageSize
    return filteredRequests.slice(start, start + pageSize)
  }, [filteredRequests, currentPage, pageSize])

  // Handlers for Request Creation Modal
  const openCreateModal = async () => {
    setShowCreateModal(true)
    setCreateError(null)
    setSelectedDeptKey('')
    setSelectedCollectionId('')
    setRequestableCollections([])
    setRequestReason('')
    setLoadingDepartments(true)

    const res = await getRequestableDepartments(activeOrg?.id)
    setLoadingDepartments(false)
    if (res.kind === 'success') {
      setRequestableDepartments(res.departments)
    } else {
      setRequestableDepartments([])
    }
  }

  const handleDepartmentChange = async (deptKey: string) => {
    setSelectedDeptKey(deptKey)
    setSelectedCollectionId('')
    setRequestableCollections([])
    setCreateError(null)

    if (!deptKey) return

    setLoadingCollections(true)
    const options = deptKey === 'org-wide' ? { isOrgWide: true } : { departmentId: deptKey }

    const res = await getRequestableCollections(options, activeOrg?.id)
    setLoadingCollections(false)
    if (res.kind === 'success') {
      setRequestableCollections(res.collections)
    } else {
      setRequestableCollections([])
    }
  }

  const handleCreateSubmit = async (e: FormEvent) => {
    e.preventDefault()
    if (!selectedDeptKey) {
      setCreateError('Please select a department or Organization-wide.')
      return
    }
    if (!selectedCollectionId) {
      setCreateError('Please select an eligible collection.')
      return
    }
    if (requestReason.trim().length < 3) {
      setCreateError('Please provide a substantive justification (minimum 3 characters).')
      return
    }

    setCreateSubmitting(true)
    setCreateError(null)

    const deptId = selectedDeptKey === 'org-wide' ? null : selectedDeptKey

    const res = await createAccessRequest(
      {
        collection_id: selectedCollectionId,
        department_id: deptId,
        reason: requestReason.trim(),
      },
      activeOrg?.id,
    )

    setCreateSubmitting(false)

    if (res.kind === 'success') {
      setShowCreateModal(false)
      toast.success('Access request submitted successfully.')
      refreshData()
    } else {
      const err =
        'message' in res && res.message
          ? res.message
          : 'Failed to submit request. You may already have an active grant or pending request.'
      setCreateError(err)
      toast.error(err)
    }
  }

  // Review Decision Handler (Approve / Reject)
  const handleReviewSubmit = async (e: FormEvent) => {
    e.preventDefault()
    if (!selectedRequest) return

    if (reviewDecision === 'rejected' && reviewComment.trim().length < 3) {
      setReviewError('Please provide a brief reason for rejecting this request.')
      return
    }

    setReviewSubmitting(true)
    setReviewError(null)

    const res = await reviewAccessRequest(
      selectedRequest.id,
      {
        decision: reviewDecision,
        review_comment: reviewComment.trim() || null,
      },
      activeOrg?.id,
    )

    setReviewSubmitting(false)

    if (res.kind === 'success') {
      setSelectedRequest(null)
      toast.success(
        `Access request ${reviewDecision === 'approved' ? 'approved' : 'rejected'} successfully.`,
      )
      refreshData()
    } else {
      const err = 'message' in res && res.message ? res.message : 'Failed to record decision.'
      setReviewError(err)
      toast.error(err)
    }
  }

  // Revoke Handler
  const handleRevokeConfirm = async () => {
    if (!revokeTarget) return

    setRevokeSubmitting(true)
    const res = await revokeAccessRequest(
      revokeTarget.id,
      revokeComment.trim() || null,
      activeOrg?.id,
    )
    setRevokeSubmitting(false)

    if (res.kind === 'success') {
      setRevokeTarget(null)
      setRevokeComment('')
      toast.success(`Access grant for '${revokeTarget.collectionName}' has been revoked.`)
      refreshData()
    } else {
      const err = 'message' in res && res.message ? res.message : 'Failed to revoke access grant.'
      toast.error(err)
    }
  }

  // DataTable Columns for Incoming Requests
  const incomingColumns: ColumnDef<AccessRequestItem>[] = [
    {
      key: 'requester',
      header: 'Requester',
      cell: (row) => (
        <div className="access-requests-user-cell">
          <Avatar name={row.requesterName} size="sm" />
          <div className="access-requests-user-info">
            <span className="access-requests-user-name">{row.requesterName}</span>
            <span className="access-requests-user-email">{row.requesterEmail}</span>
          </div>
        </div>
      ),
    },
    {
      key: 'collection',
      header: 'Requested Collection',
      cell: (row) => (
        <div className="access-requests-col-cell">
          <span className="access-requests-col-name">{row.collectionName}</span>
          <span className="access-requests-col-desc">
            {row.departmentName || 'Organization-wide'}
          </span>
        </div>
      ),
    },
    {
      key: 'reason',
      header: 'Business Reason',
      cell: (row) => (
        <span className="access-requests-reason-preview" title={row.reason}>
          {row.reason}
        </span>
      ),
    },
    {
      key: 'submitted',
      header: 'Submitted',
      cell: (row) => (
        <span style={{ fontSize: 'var(--font-size-metadata)', color: 'var(--color-muted)' }}>
          {formatDateTime(row.createdAt)}
        </span>
      ),
    },
    {
      key: 'status',
      header: 'Status',
      cell: (row) => (
        <StatusChip
          status={row.status}
          label={row.status.charAt(0).toUpperCase() + row.status.slice(1)}
        />
      ),
    },
    {
      key: 'actions',
      header: 'Action',
      align: 'right',
      cell: (row) => {
        const isSelf = row.requesterUserId === currentUserId
        return (
          <div style={{ display: 'inline-flex', alignItems: 'center', gap: 'var(--space-2)' }}>
            {row.status === 'pending' ? (
              <Button
                variant={isSelf ? 'secondary' : 'primary'}
                size="sm"
                onClick={(e) => {
                  e.stopPropagation()
                  setSelectedRequest(row)
                  setReviewDecision('approved')
                  setReviewComment('')
                  setReviewError(null)
                }}
              >
                {isSelf ? 'View Request' : 'Review Request'}
              </Button>
            ) : row.status === 'approved' && canManage ? (
              <Button
                variant="outline"
                size="sm"
                onClick={(e) => {
                  e.stopPropagation()
                  setRevokeTarget(row)
                  setRevokeComment('')
                }}
              >
                Revoke Grant
              </Button>
            ) : (
              <Button
                variant="ghost"
                size="sm"
                onClick={(e) => {
                  e.stopPropagation()
                  setSelectedRequest(row)
                }}
              >
                View Details
              </Button>
            )}
          </div>
        )
      },
    },
  ]

  // DataTable Columns for My Requests
  const myRequestsColumns: ColumnDef<AccessRequestItem>[] = [
    {
      key: 'collection',
      header: 'Collection',
      cell: (row) => (
        <div className="access-requests-col-cell">
          <span className="access-requests-col-name">{row.collectionName}</span>
          <span className="access-requests-col-desc">
            {row.departmentName || 'Organization-wide'}
          </span>
        </div>
      ),
    },
    {
      key: 'reason',
      header: 'My Justification',
      cell: (row) => (
        <span className="access-requests-reason-preview" title={row.reason}>
          {row.reason}
        </span>
      ),
    },
    {
      key: 'submitted',
      header: 'Date Requested',
      cell: (row) => (
        <span style={{ fontSize: 'var(--font-size-metadata)', color: 'var(--color-muted)' }}>
          {formatDateTime(row.createdAt)}
        </span>
      ),
    },
    {
      key: 'status',
      header: 'Status',
      cell: (row) => (
        <StatusChip
          status={row.status}
          label={row.status.charAt(0).toUpperCase() + row.status.slice(1)}
        />
      ),
    },
    {
      key: 'decision',
      header: 'Decision & Notes',
      cell: (row) => (
        <div style={{ fontSize: 'var(--font-size-metadata)', maxWidth: '16rem' }}>
          {row.reviewedByName ? (
            <div>
              <span style={{ fontWeight: 600, color: 'var(--color-ink)' }}>
                {row.reviewedByName}
              </span>
              {row.reviewedAt && (
                <span style={{ color: 'var(--color-muted)', marginLeft: '4px' }}>
                  ({formatDateTime(row.reviewedAt)})
                </span>
              )}
              {row.reviewComment && (
                <p
                  style={{
                    margin: '2px 0 0',
                    fontStyle: 'italic',
                    color: 'var(--color-text-secondary)',
                  }}
                >
                  "{row.reviewComment}"
                </p>
              )}
            </div>
          ) : (
            <span style={{ color: 'var(--color-muted)' }}>Awaiting manager review</span>
          )}
        </div>
      ),
    },
    {
      key: 'actions',
      header: 'Action',
      align: 'right',
      cell: (row) => (
        <Button
          variant="secondary"
          size="sm"
          onClick={(e) => {
            e.stopPropagation()
            setSelectedRequest(row)
          }}
        >
          View Details
        </Button>
      ),
    },
  ]

  const isSelectedSelfRequest = Boolean(
    selectedRequest && currentUserId && selectedRequest.requesterUserId === currentUserId,
  )

  return (
    <PageContainer className="access-requests-page">
      <PageHeader
        eyebrow="Governance & Access"
        title="Access Requests"
        description="Manage collection access requests across your organization."
        showCrestDivider
        actions={
          <div style={{ display: 'flex', alignItems: 'center', gap: 'var(--space-2)' }}>
            <Button
              variant="secondary"
              size="md"
              onClick={refreshData}
              disabled={loading}
              iconLeft={<RefreshCw size={15} />}
            >
              Refresh
            </Button>
            <Button
              variant="primary"
              size="md"
              onClick={() => void openCreateModal()}
              iconLeft={<Plus size={16} />}
            >
              Request Collection Access
            </Button>
          </div>
        }
      />

      {error && (
        <Alert tone="error" style={{ marginBottom: 'var(--space-4)' }}>
          {error}
        </Alert>
      )}

      {/* Role-Aware Navigation Tabs (Full Width, Balanced, Shared Tabs Component) */}
      {canManage && (
        <div className="access-requests-tabs-wrap">
          <Tabs
            tabs={[
              {
                id: 'incoming',
                label: (
                  <span style={{ display: 'inline-flex', alignItems: 'center', gap: '6px' }}>
                    <UserCheck size={15} />
                    <span>Incoming Requests</span>
                    {metrics.pending > 0 && (
                      <Badge tone="warning" size="sm" variant="solid">
                        {metrics.pending}
                      </Badge>
                    )}
                  </span>
                ),
              },
              {
                id: 'my_requests',
                label: (
                  <span style={{ display: 'inline-flex', alignItems: 'center', gap: '6px' }}>
                    <FolderLock size={15} />
                    <span>My Requests</span>
                  </span>
                ),
              },
            ]}
            activeTab={activeTab}
            onChange={(tabId) => {
              setActiveTab(tabId as ActiveTab)
              setStatusFilter('all')
              setSearchQuery('')
              setDepartmentFilter('')
              setCurrentPage(1)
            }}
            variant="pill"
            fullWidth
          />
        </div>
      )}

      {/* KPI Metric Summary Cards (Coordinated Skeleton on Initial Load) */}
      <div className="access-requests-kpi-grid">
        {loading && !hasLoadedOnce ? (
          <>
            {[1, 2, 3, 4].map((i) => (
              <div key={i} className="access-requests-kpi-card is-loading">
                <div className="access-requests-kpi-head">
                  <Skeleton height="0.875rem" width="4.5rem" />
                  <Skeleton variant="circular" width="1.25rem" height="1.25rem" />
                </div>
                <Skeleton height="2rem" width="3rem" style={{ margin: 'var(--space-2) 0' }} />
                <Skeleton height="0.75rem" width="6rem" />
              </div>
            ))}
          </>
        ) : (
          <>
            <button
              type="button"
              className={`access-requests-kpi-card ${statusFilter === 'pending' ? 'is-active' : ''}`}
              onClick={() => {
                setStatusFilter(statusFilter === 'pending' ? 'all' : 'pending')
                setCurrentPage(1)
              }}
              title="Filter by Pending"
            >
              <div className="access-requests-kpi-head">
                <span className="access-requests-kpi-label">Pending</span>
                <Clock size={16} style={{ color: 'var(--color-clay)' }} />
              </div>
              <span className="access-requests-kpi-val" style={{ color: 'var(--color-clay)' }}>
                {metrics.pending}
              </span>
              <span className="access-requests-kpi-sub">Awaiting decision</span>
            </button>

            <button
              type="button"
              className={`access-requests-kpi-card ${statusFilter === 'approved' ? 'is-active' : ''}`}
              onClick={() => {
                setStatusFilter(statusFilter === 'approved' ? 'all' : 'approved')
                setCurrentPage(1)
              }}
              title="Filter by Approved"
            >
              <div className="access-requests-kpi-head">
                <span className="access-requests-kpi-label">Approved</span>
                <CheckCircle2 size={16} style={{ color: 'var(--color-success)' }} />
              </div>
              <span className="access-requests-kpi-val" style={{ color: 'var(--color-success)' }}>
                {metrics.approved}
              </span>
              <span className="access-requests-kpi-sub">Active access grants</span>
            </button>

            <button
              type="button"
              className={`access-requests-kpi-card ${statusFilter === 'rejected' ? 'is-active' : ''}`}
              onClick={() => {
                setStatusFilter(statusFilter === 'rejected' ? 'all' : 'rejected')
                setCurrentPage(1)
              }}
              title="Filter by Rejected"
            >
              <div className="access-requests-kpi-head">
                <span className="access-requests-kpi-label">Rejected</span>
                <XCircle size={16} style={{ color: 'var(--color-critical)' }} />
              </div>
              <span className="access-requests-kpi-val" style={{ color: 'var(--color-critical)' }}>
                {metrics.rejected}
              </span>
              <span className="access-requests-kpi-sub">Declined requests</span>
            </button>

            <button
              type="button"
              className={`access-requests-kpi-card ${statusFilter === 'revoked' ? 'is-active' : ''}`}
              onClick={() => {
                setStatusFilter(statusFilter === 'revoked' ? 'all' : 'revoked')
                setCurrentPage(1)
              }}
              title="Filter by Revoked"
            >
              <div className="access-requests-kpi-head">
                <span className="access-requests-kpi-label">Revoked</span>
                <Ban size={16} style={{ color: 'var(--color-muted)' }} />
              </div>
              <span className="access-requests-kpi-val" style={{ color: 'var(--color-muted)' }}>
                {metrics.revoked}
              </span>
              <span className="access-requests-kpi-sub">Grants terminated</span>
            </button>
          </>
        )}
      </div>

      {/* Filter & Search Toolbar — Shared KnowledgeFilterBar */}
      <KnowledgeFilterBar
        search={
          <SearchInput
            placeholder="Search by requester, collection, or reason…"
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
              { value: 'approved', label: 'Approved' },
              { value: 'rejected', label: 'Rejected' },
              { value: 'revoked', label: 'Revoked' },
            ]}
          />
        }
        filter={
          availableDepartments.length > 0 ? (
            <Select
              value={departmentFilter}
              onChange={(e) => {
                setDepartmentFilter(e.target.value)
                setCurrentPage(1)
              }}
              aria-label="Filter by department"
            >
              <option value="">All Departments</option>
              <option value="__org_wide__">Organization-wide</option>
              {availableDepartments.map((dept) => (
                <option key={dept} value={dept}>
                  {dept}
                </option>
              ))}
            </Select>
          ) : undefined
        }
        actions={
          (statusFilter !== 'all' || departmentFilter || searchQuery) ? (
            <Button
              variant="ghost"
              size="sm"
              onClick={() => {
                setStatusFilter('all')
                setDepartmentFilter('')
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
            <span className="access-requests-count">
              {filteredRequests.length} {filteredRequests.length === 1 ? 'request' : 'requests'}
            </span>
          )
        }
      />

      {/* Main Requests Table */}
      <DataTable<AccessRequestItem>
        columns={activeTab === 'incoming' && canManage ? incomingColumns : myRequestsColumns}
        data={paginatedRequests}
        keyExtractor={(item) => item.id}
        isLoading={loading}
        onRowClick={(item) => setSelectedRequest(item)}
        emptyState={
          <EmptyState
            title={
              debouncedSearch || statusFilter !== 'all' || departmentFilter
                ? 'No matching requests'
                : activeTab === 'incoming'
                  ? 'No incoming access requests'
                  : 'No personal access requests'
            }
            description={
              debouncedSearch || statusFilter !== 'all' || departmentFilter
                ? 'Try adjusting your search query, status, or department filters.'
                : activeTab === 'incoming'
                  ? 'There are currently no access requests requiring manager review.'
                  : 'You have not submitted any collection access requests yet.'
            }
            action={
              <Button
                variant="primary"
                onClick={() => void openCreateModal()}
                iconLeft={<Plus size={16} />}
              >
                Request Collection Access
              </Button>
            }
          />
        }
      />

      {/* Pagination Controls */}
      {totalItems > 0 && (
        <div className="access-requests-pagination-wrap">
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

      {/* MODAL 1: Request Collection Access (Department-First Discovery) */}
      <Modal
        isOpen={showCreateModal}
        onClose={() => setShowCreateModal(false)}
        title="Request Collection Access"
        subtitle="Select a department to discover eligible collections, then provide your business justification."
        size="md"
      >
        <form onSubmit={(e) => void handleCreateSubmit(e)}>
          {createError && (
            <Alert tone="error" style={{ marginBottom: 'var(--space-3)' }}>
              {createError}
            </Alert>
          )}

          <FormField
            label="1. Department"
            required
            hint="Choose an owning department or Organization-wide to discover requestable collections."
          >
            <Select
              id="request-department"
              value={selectedDeptKey}
              onChange={(e) => void handleDepartmentChange(e.target.value)}
              disabled={loadingDepartments || createSubmitting}
              required
            >
              <option value="">Select a department…</option>
              {requestableDepartments.map((dept) => {
                const key = dept.isOrgWide ? 'org-wide' : String(dept.id)
                return (
                  <option key={key} value={key}>
                    {dept.name} ({dept.collectionCount}{' '}
                    {dept.collectionCount === 1 ? 'collection' : 'collections'})
                  </option>
                )
              })}
            </Select>
          </FormField>

          <FormField
            label="2. Collection"
            required
            hint="Only active collections that you do not currently have access to are shown."
            style={{ marginTop: 'var(--space-3)' }}
          >
            {!selectedDeptKey ? (
              <p
                style={{
                  fontSize: 'var(--font-size-metadata)',
                  color: 'var(--color-muted)',
                  margin: 0,
                }}
              >
                Select a department above to see eligible collections.
              </p>
            ) : loadingCollections ? (
              <p
                style={{
                  fontSize: 'var(--font-size-metadata)',
                  color: 'var(--color-muted)',
                  margin: 0,
                }}
              >
                Loading eligible collections…
              </p>
            ) : requestableCollections.length === 0 ? (
              <p
                style={{
                  fontSize: 'var(--font-size-metadata)',
                  color: 'var(--color-muted)',
                  margin: 0,
                }}
              >
                No requestable collections found in this department. All collections may already be
                accessible or have pending requests.
              </p>
            ) : (
              <Select
                id="request-collection"
                value={selectedCollectionId}
                onChange={(e) => setSelectedCollectionId(e.target.value)}
                disabled={createSubmitting}
                required
              >
                <option value="">Select a collection…</option>
                {requestableCollections.map((col) => (
                  <option key={col.id} value={col.id}>
                    {col.name} {col.description ? `— ${col.description}` : ''}
                  </option>
                ))}
              </Select>
            )}
          </FormField>

          <FormField
            label="3. Business Justification"
            required
            hint="Explain why you require access to this collection for your work (minimum 3 characters)."
            style={{ marginTop: 'var(--space-3)' }}
          >
            <Textarea
              id="request-reason"
              rows={4}
              value={requestReason}
              onChange={(e) => setRequestReason(e.target.value)}
              placeholder="e.g. Need access to Q3 Finance reports for cross-functional quarterly audit…"
              disabled={createSubmitting}
              required
            />
          </FormField>

          <div
            style={{
              display: 'flex',
              justifyContent: 'flex-end',
              gap: 'var(--space-2)',
              marginTop: 'var(--space-5)',
            }}
          >
            <Button
              type="button"
              variant="secondary"
              onClick={() => setShowCreateModal(false)}
              disabled={createSubmitting}
            >
              Cancel
            </Button>
            <Button
              type="submit"
              variant="primary"
              disabled={
                createSubmitting || !selectedCollectionId || requestReason.trim().length < 3
              }
              isLoading={createSubmitting}
            >
              Submit Request
            </Button>
          </div>
        </form>
      </Modal>

      {/* MODAL 2: Request Detail & Manager Review Console */}
      {selectedRequest && (
        <Modal
          isOpen={Boolean(selectedRequest)}
          onClose={() => setSelectedRequest(null)}
          title={
            selectedRequest.status === 'pending' && canManage && !isSelectedSelfRequest
              ? 'Review Access Request'
              : 'Access Request Details'
          }
          subtitle={`Collection: ${selectedRequest.collectionName}`}
          size="md"
        >
          <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
            <div className="access-requests-user-cell">
              <Avatar name={selectedRequest.requesterName} size="md" />
              <div className="access-requests-user-info">
                <span className="access-requests-user-name">{selectedRequest.requesterName}</span>
                <span className="access-requests-user-email">
                  {selectedRequest.requesterEmail}
                </span>
              </div>
            </div>
            <StatusChip
              status={selectedRequest.status}
              label={
                selectedRequest.status.charAt(0).toUpperCase() + selectedRequest.status.slice(1)
              }
            />
          </div>

          <div className="access-requests-detail-box">
            <div className="access-requests-detail-label">Requester Justification</div>
            <div className="access-requests-detail-text">{selectedRequest.reason}</div>
          </div>

          <div
            style={{
              display: 'grid',
              gridTemplateColumns: '1fr 1fr',
              gap: 'var(--space-2)',
              fontSize: 'var(--font-size-metadata)',
              color: 'var(--color-muted)',
              marginBottom: 'var(--space-4)',
            }}
          >
            <div>
              <span style={{ fontWeight: 600 }}>Department: </span>
              <span>{selectedRequest.departmentName || 'Organization-wide'}</span>
            </div>
            <div>
              <span style={{ fontWeight: 600 }}>Requested: </span>
              <span>{formatDateTime(selectedRequest.createdAt)}</span>
            </div>
            {selectedRequest.reviewedByName && (
              <>
                <div>
                  <span style={{ fontWeight: 600 }}>Reviewer: </span>
                  <span>{selectedRequest.reviewedByName}</span>
                </div>
                <div>
                  <span style={{ fontWeight: 600 }}>Decided: </span>
                  <span>{formatDateTime(selectedRequest.reviewedAt || '')}</span>
                </div>
              </>
            )}
          </div>

          {selectedRequest.reviewComment && (
            <div
              style={{
                marginBottom: 'var(--space-4)',
                padding: 'var(--space-3)',
                background: 'var(--color-surface)',
                borderRadius: 'var(--radius-card)',
                border: '1px solid var(--color-border)',
              }}
            >
              <div
                style={{
                  fontSize: 'var(--font-size-metadata)',
                  fontWeight: 600,
                  color: 'var(--color-muted)',
                  marginBottom: '2px',
                }}
              >
                Reviewer Feedback:
              </div>
              <div style={{ fontStyle: 'italic', color: 'var(--color-ink)' }}>
                "{selectedRequest.reviewComment}"
              </div>
            </div>
          )}

          {/* Manager Action Form for Pending Request */}
          {selectedRequest.status === 'pending' && canManage && (
            <>
              {isSelectedSelfRequest ? (
                <Alert tone="warning" icon={<ShieldAlert size={16} />}>
                  Separation of duties enforced. You submitted this request; another authorized
                  manager must review it.
                </Alert>
              ) : (
                <form
                  onSubmit={(e) => void handleReviewSubmit(e)}
                  style={{ marginTop: 'var(--space-3)' }}
                >
                  {reviewError && (
                    <Alert tone="error" style={{ marginBottom: 'var(--space-3)' }}>
                      {reviewError}
                    </Alert>
                  )}

                  <FormField label="Review Decision" required>
                    <SegmentedControl<'approved' | 'rejected'>
                      value={reviewDecision}
                      onChange={(dec) => setReviewDecision(dec)}
                      options={[
                        {
                          value: 'approved',
                          label: 'Approve (Grant Individual Access)',
                        },
                        {
                          value: 'rejected',
                          label: 'Reject Request',
                        },
                      ]}
                    />
                  </FormField>

                  <FormField
                    label="Decision Notes (Optional for approval, required for rejection)"
                    style={{ marginTop: 'var(--space-3)' }}
                  >
                    <Textarea
                      rows={3}
                      value={reviewComment}
                      onChange={(e) => setReviewComment(e.target.value)}
                      placeholder="Add reviewer notes or instructions…"
                      disabled={reviewSubmitting}
                    />
                  </FormField>

                  <div
                    style={{
                      display: 'flex',
                      justifyContent: 'flex-end',
                      gap: 'var(--space-2)',
                      marginTop: 'var(--space-4)',
                    }}
                  >
                    <Button
                      type="button"
                      variant="secondary"
                      onClick={() => setSelectedRequest(null)}
                      disabled={reviewSubmitting}
                    >
                      Cancel
                    </Button>
                    <Button
                      type="submit"
                      variant={reviewDecision === 'approved' ? 'primary' : 'danger'}
                      isLoading={reviewSubmitting}
                      disabled={
                        reviewSubmitting ||
                        (reviewDecision === 'rejected' && reviewComment.trim().length < 3)
                      }
                    >
                      Confirm {reviewDecision === 'approved' ? 'Approval' : 'Rejection'}
                    </Button>
                  </div>
                </form>
              )}
            </>
          )}

          {/* Revoke Action for Approved Grant */}
          {selectedRequest.status === 'approved' && canManage && (
            <div
              style={{
                marginTop: 'var(--space-4)',
                paddingTop: 'var(--space-3)',
                borderTop: '1px solid var(--color-border)',
                display: 'flex',
                justifyContent: 'space-between',
                alignItems: 'center',
              }}
            >
              <span
                style={{ fontSize: 'var(--font-size-metadata)', color: 'var(--color-muted)' }}
              >
                Access grant active.
              </span>
              <Button
                variant="danger"
                size="sm"
                onClick={() => {
                  setRevokeTarget(selectedRequest)
                  setSelectedRequest(null)
                }}
              >
                Revoke Access Grant
              </Button>
            </div>
          )}
        </Modal>
      )}

      {/* CONFIRMATION DIALOG: Revoke Access Grant */}
      <ConfirmationDialog
        isOpen={Boolean(revokeTarget)}
        onClose={() => setRevokeTarget(null)}
        onConfirm={handleRevokeConfirm}
        title="Revoke Collection Access Grant"
        variant="danger"
        isLoading={revokeSubmitting}
        confirmLabel="Confirm Revocation"
        message={
          <div>
            <p style={{ margin: '0 0 var(--space-3) 0' }}>
              Are you sure you want to revoke access to{' '}
              <strong>{revokeTarget?.collectionName}</strong> for{' '}
              <strong>{revokeTarget?.requesterName}</strong>? The user will immediately lose access
              to all documents in this collection.
            </p>
            <FormField label="Revocation Note (Optional)">
              <Textarea
                rows={2}
                value={revokeComment}
                onChange={(e) => setRevokeComment(e.target.value)}
                placeholder="Reason for revoking access grant…"
              />
            </FormField>
          </div>
        }
      />
    </PageContainer>
  )
}

export default AccessRequestsPage
