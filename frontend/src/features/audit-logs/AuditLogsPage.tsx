import { useCallback, useEffect, useMemo, useState } from 'react'
import {
  ScrollText,
  Clock,
  Shield,
  Eye,
  RefreshCw,
  FolderKanban,
  FileText,
  Building2,
  Users,
  Settings,
} from 'lucide-react'
import {
  getAuditEvents,
  auditResourceTypeLabel,
  type AuditEvent,
} from './auditLogsApi'
import {
  PageContainer,
  PageHeader,
  KnowledgeFilterBar,
  StatCard,
  DataTable,
  type ColumnDef,
  Badge,
  Avatar,
  StatusChip,
  Button,
  SearchInput,
  Select,
  Drawer,
  Alert,
  Skeleton,
  Pagination,
} from '../../components/ui'

type AuditLogsRenderState =
  | { kind: 'loading' }
  | { kind: 'success'; events: AuditEvent[]; total: number }
  | { kind: 'error' }

function formatFullDateTime(iso: string): string {
  try {
    return new Date(iso).toLocaleString(undefined, {
      dateStyle: 'medium',
      timeStyle: 'medium',
    })
  } catch {
    return iso
  }
}

function getResourceIcon(type: string) {
  switch (type) {
    case 'document':
      return <FileText size={14} style={{ color: 'var(--color-brand)' }} />
    case 'collection':
      return <FolderKanban size={14} style={{ color: 'var(--color-sage)' }} />
    case 'department':
      return <Building2 size={14} style={{ color: 'var(--color-clay)' }} />
    case 'member':
    case 'invitation':
      return <Users size={14} style={{ color: 'var(--color-brand-strong)' }} />
    case 'organization':
      return <Settings size={14} style={{ color: 'var(--color-ink)' }} />
    default:
      return <Shield size={14} style={{ color: 'var(--color-muted)' }} />
  }
}

export function AuditLogsPage() {
  const [state, setState] = useState<AuditLogsRenderState>({ kind: 'loading' })
  const [isRefreshing, setIsRefreshing] = useState(false)

  // Server-side query state
  const [resourceTypeFilter, setResourceTypeFilter] = useState('all')
  const [actionFilter, setActionFilter] = useState('all')
  const [currentPage, setCurrentPage] = useState(1)
  const [pageSize, setPageSize] = useState(20)

  // Search filter over current page
  const [searchQuery, setSearchQuery] = useState('')

  // Detail drawer
  const [selectedEvent, setSelectedEvent] = useState<AuditEvent | null>(null)

  const fetchAuditLogs = useCallback(
    async (isRefresh = false) => {
      if (isRefresh) {
        setIsRefreshing(true)
      }

      try {
        const skip = (currentPage - 1) * pageSize
        const limit = pageSize

        const result = await getAuditEvents(undefined, {
          skip,
          limit,
          resource_type: resourceTypeFilter !== 'all' ? resourceTypeFilter : undefined,
          action: actionFilter !== 'all' ? actionFilter : undefined,
        })

        if (result.kind === 'success') {
          setState({
            kind: 'success',
            events: result.events,
            total: result.total,
          })
        } else {
          setState({ kind: 'error' })
        }
      } catch {
        setState({ kind: 'error' })
      } finally {
        if (isRefresh) {
          setIsRefreshing(false)
        }
      }
    },
    [currentPage, pageSize, resourceTypeFilter, actionFilter],
  )

  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect
    void fetchAuditLogs(false)
  }, [fetchAuditLogs])

  // Reset to page 1 on filter change
  const handleResourceTypeChange = (val: string) => {
    setResourceTypeFilter(val)
    setCurrentPage(1)
  }

  const handleActionChange = (val: string) => {
    setActionFilter(val)
    setCurrentPage(1)
  }

  const handlePageSizeChange = (newSize: number) => {
    setPageSize(newSize)
    setCurrentPage(1)
  }

  const clearFilters = () => {
    setResourceTypeFilter('all')
    setActionFilter('all')
    setSearchQuery('')
    setCurrentPage(1)
  }

  const hasActiveFilters =
    resourceTypeFilter !== 'all' || actionFilter !== 'all' || searchQuery.trim() !== ''

  // Filtered events on the loaded page
  const displayedEvents = useMemo(() => {
    if (state.kind !== 'success') return []
    const q = searchQuery.trim().toLowerCase()
    if (!q) return state.events
    return state.events.filter(
      (ev) =>
        ev.actorName.toLowerCase().includes(q) ||
        ev.action.toLowerCase().includes(q) ||
        ev.resourceName.toLowerCase().includes(q) ||
        ev.details.toLowerCase().includes(q) ||
        ev.resourceType.toLowerCase().includes(q),
    )
  }, [state, searchQuery])

  const totalEvents = state.kind === 'success' ? state.total : 0
  const totalPages = Math.max(1, Math.ceil(totalEvents / pageSize))

  // Table Columns
  const columns: ColumnDef<AuditEvent>[] = useMemo(
    () => [
      {
        key: 'timestamp',
        header: 'Recorded',
        width: '12rem',
        cell: (row) => (
          <span
            style={{
              display: 'inline-flex',
              alignItems: 'center',
              gap: '0.375rem',
              fontSize: 'var(--font-size-metadata)',
              color: 'var(--color-muted)',
              whiteSpace: 'nowrap',
            }}
          >
            <Clock size={13} />
            {formatFullDateTime(row.occurredAt)}
          </span>
        ),
      },
      {
        key: 'actor',
        header: 'Actor',
        width: '12rem',
        cell: (row) => (
          <div style={{ display: 'flex', alignItems: 'center', gap: 'var(--space-2)' }}>
            <Avatar name={row.actorName} size="sm" />
            <span style={{ fontWeight: 500, color: 'var(--color-ink)' }}>{row.actorName}</span>
          </div>
        ),
      },
      {
        key: 'action',
        header: 'Action',
        width: '14rem',
        cell: (row) => (
          <div style={{ display: 'flex', alignItems: 'center', gap: 'var(--space-2)', flexWrap: 'wrap' }}>
            <Badge variant="outline" size="sm">
              {row.action}
            </Badge>
            {row.outcome && <StatusChip status={row.outcome} />}
          </div>
        ),
      },
      {
        key: 'resource',
        header: 'Target Resource',
        width: '16rem',
        cell: (row) => (
          <div style={{ display: 'flex', flexDirection: 'column', gap: '0.125rem' }}>
            <span
              style={{
                fontWeight: 500,
                color: 'var(--color-ink)',
                overflow: 'hidden',
                textOverflow: 'ellipsis',
                whiteSpace: 'nowrap',
                maxWidth: '14rem',
              }}
              title={row.resourceName}
            >
              {row.resourceName}
            </span>
            <span
              style={{
                display: 'inline-flex',
                alignItems: 'center',
                gap: '0.25rem',
                fontSize: '0.6875rem',
                color: 'var(--color-muted)',
                textTransform: 'uppercase',
                letterSpacing: '0.04em',
              }}
            >
              {getResourceIcon(row.resourceType)}
              {auditResourceTypeLabel(row.resourceType)}
            </span>
          </div>
        ),
      },
      {
        key: 'details',
        header: 'Summary',
        cell: (row) => (
          <span
            style={{
              fontSize: 'var(--font-size-metadata)',
              color: 'var(--color-muted)',
              display: '-webkit-box',
              WebkitLineClamp: 2,
              WebkitBoxOrient: 'vertical',
              overflow: 'hidden',
              lineHeight: 1.4,
            }}
            title={row.details}
          >
            {row.details || '—'}
          </span>
        ),
      },
    ],
    [],
  )

  const renderRowActions = (row: AuditEvent) => (
    <Button
      variant="ghost"
      size="sm"
      iconLeft={<Eye size={14} />}
      onClick={() => setSelectedEvent(row)}
      aria-label={`Inspect event ${row.id}`}
    >
      Inspect
    </Button>
  )

  return (
    <PageContainer>
      <PageHeader
        eyebrow="Account & Governance"
        title="Audit Logs"
        description="Immutable record of administrative, knowledge, and operational activity across this organization for accountability and compliance."
        actions={
          <Button
            variant="outline"
            size="sm"
            iconLeft={<RefreshCw size={14} className={isRefreshing ? 'spin-icon' : ''} />}
            onClick={() => void fetchAuditLogs(true)}
            disabled={isRefreshing || state.kind === 'loading'}
          >
            {isRefreshing ? 'Refreshing…' : 'Refresh'}
          </Button>
        }
      />

      {/* Loading Skeleton */}
      {state.kind === 'loading' && (
        <div style={{ display: 'flex', flexDirection: 'column', gap: 'var(--space-4)' }}>
          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(220px, 1fr))', gap: 'var(--space-4)' }}>
            <Skeleton height="5rem" />
            <Skeleton height="5rem" />
          </div>
          <Skeleton height="3.5rem" />
          <Skeleton height="16rem" />
        </div>
      )}

      {/* Error Alert */}
      {state.kind === 'error' && (
        <Alert
          tone="error"
          title="Audit Events Unavailable"
          action={
            <Button variant="outline" size="sm" onClick={() => void fetchAuditLogs(false)}>
              Try Again
            </Button>
          }
        >
          Could not load the organization audit log. Please verify your permissions and network connection.
        </Alert>
      )}

      {/* Success View */}
      {state.kind === 'success' && (
        <>
          {/* Stat Summary Cards */}
          <div
            style={{
              display: 'grid',
              gridTemplateColumns: 'repeat(auto-fit, minmax(200px, 1fr))',
              gap: 'var(--space-4)',
              marginBottom: 'var(--space-6)',
            }}
          >
            <StatCard
              id="total-audit-events"
              eyebrow="Compliance"
              label="Total Audit Events"
              value={totalEvents}
              summary="Total historical records in organization"
              icon={<ScrollText size={18} style={{ color: 'var(--color-brand)' }} />}
            />
            <StatCard
              id="active-page-events"
              eyebrow="Pagination"
              label="Current Page Range"
              value={totalEvents > 0 ? `${(currentPage - 1) * pageSize + 1} - ${Math.min(currentPage * pageSize, totalEvents)}` : '0'}
              summary={`Showing page ${currentPage} of ${totalPages}`}
              icon={<Clock size={18} style={{ color: 'var(--color-sage)' }} />}
            />
          </div>

          {/* Server-Side Filtering Toolbar */}
          <KnowledgeFilterBar
            search={
              <SearchInput
                placeholder="Filter loaded events…"
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.target.value)}
                onClear={() => setSearchQuery('')}
              />
            }
            statusFilter={
              <Select
                value={resourceTypeFilter}
                onChange={(e) => handleResourceTypeChange(e.target.value)}
                options={[
                  { value: 'all', label: 'All Resources' },
                  { value: 'document', label: 'Documents' },
                  { value: 'collection', label: 'Collections' },
                  { value: 'department', label: 'Departments' },
                  { value: 'member', label: 'Members' },
                  { value: 'invitation', label: 'Invitations' },
                  { value: 'organization', label: 'Organization' },
                  { value: 'access_request', label: 'Access Requests' },
                ]}
              />
            }
            filter={
              <Select
                value={actionFilter}
                onChange={(e) => handleActionChange(e.target.value)}
                options={[
                  { value: 'all', label: 'All Actions' },
                  { value: 'document.upload', label: 'document.upload' },
                  { value: 'document.update', label: 'document.update' },
                  { value: 'document.approve', label: 'document.approve' },
                  { value: 'document.reject', label: 'document.reject' },
                  { value: 'document.delete', label: 'document.delete' },
                  { value: 'collection.create', label: 'collection.create' },
                  { value: 'collection.update', label: 'collection.update' },
                  { value: 'collection.delete', label: 'collection.delete' },
                  { value: 'department.create', label: 'department.create' },
                  { value: 'department.update', label: 'department.update' },
                  { value: 'department.member_added', label: 'department.member_added' },
                  { value: 'department.member_removed', label: 'department.member_removed' },
                  { value: 'member.role_updated', label: 'member.role_updated' },
                  { value: 'member.status_updated', label: 'member.status_updated' },
                  { value: 'invitation.create', label: 'invitation.create' },
                  { value: 'invitation.revoke', label: 'invitation.revoke' },
                  { value: 'organization.profile_updated', label: 'organization.profile_updated' },
                  { value: 'organization.settings_updated', label: 'organization.settings_updated' },
                ]}
              />
            }
            actions={
              hasActiveFilters ? (
                <Button variant="ghost" size="sm" onClick={clearFilters}>
                  Clear filters
                </Button>
              ) : undefined
            }
            count={
              <span style={{ fontSize: 'var(--font-size-metadata)', color: 'var(--color-muted)' }}>
                {totalEvents === 1 ? '1 event recorded' : `${totalEvents.toLocaleString()} events recorded`}
              </span>
            }
          />

          {/* Table */}
          <DataTable<AuditEvent>
            columns={columns}
            data={displayedEvents}
            keyExtractor={(ev) => ev.id}
            onRowClick={(row) => setSelectedEvent(row)}
            rowActions={renderRowActions}
            emptyTitle={hasActiveFilters ? 'No matching audit events' : 'No audit records found'}
            emptyDescription={
              hasActiveFilters
                ? 'Try adjusting your search criteria or clearing active filters.'
                : 'Administrative and operational activity will appear here as events occur.'
            }
          />

          {/* Server-Side Pagination */}
          {totalEvents > 0 && (
            <Pagination
              currentPage={currentPage}
              totalPages={totalPages}
              totalItems={totalEvents}
              pageSize={pageSize}
              pageSizeOptions={[10, 20, 50]}
              onPageChange={setCurrentPage}
              onPageSizeChange={handlePageSizeChange}
            />
          )}

          <p
            style={{
              marginTop: 'var(--space-6)',
              fontSize: 'var(--font-size-metadata)',
              color: 'var(--color-muted)',
              lineHeight: 1.5,
            }}
          >
            CleverCrest records organizational audit events for accountability and compliance. This record is immutable and retained according to organizational policy.
          </p>

          {/* Detail Inspection Drawer */}
          <Drawer
            isOpen={selectedEvent !== null}
            onClose={() => setSelectedEvent(null)}
            title="Audit Event Details"
            subtitle={selectedEvent ? `Event ID: ${selectedEvent.id}` : undefined}
            width="32rem"
            footer={
              <div style={{ display: 'flex', justifyContent: 'flex-end' }}>
                <Button variant="outline" size="sm" onClick={() => setSelectedEvent(null)}>
                  Close
                </Button>
              </div>
            }
          >
            {selectedEvent && (
              <div style={{ display: 'flex', flexDirection: 'column', gap: 'var(--space-5)' }}>
                {/* Event Summary Box */}
                <div
                  style={{
                    padding: 'var(--space-4)',
                    borderRadius: 'var(--radius-card)',
                    backgroundColor: 'var(--color-surface-secondary)',
                    border: '1px solid var(--color-border)',
                    display: 'flex',
                    flexDirection: 'column',
                    gap: 'var(--space-3)',
                  }}
                >
                  <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', flexWrap: 'wrap', gap: 'var(--space-2)' }}>
                    <Badge tone="brand" variant="outline" size="md">
                      {selectedEvent.action}
                    </Badge>
                    {selectedEvent.outcome && <StatusChip status={selectedEvent.outcome} />}
                  </div>

                  <div style={{ display: 'flex', alignItems: 'center', gap: '0.375rem', fontSize: 'var(--font-size-metadata)', color: 'var(--color-muted)' }}>
                    <Clock size={14} />
                    <span>{formatFullDateTime(selectedEvent.occurredAt)}</span>
                  </div>
                </div>

                {/* Actor Details */}
                <div style={{ display: 'flex', flexDirection: 'column', gap: 'var(--space-2)' }}>
                  <h4 style={{ margin: 0, fontSize: 'var(--font-size-metadata)', fontWeight: 600, color: 'var(--color-muted)', textTransform: 'uppercase', letterSpacing: '0.06em' }}>
                    Actor Information
                  </h4>
                  <div
                    style={{
                      padding: 'var(--space-3) var(--space-4)',
                      borderRadius: 'var(--radius-card)',
                      backgroundColor: 'var(--color-surface)',
                      border: '1px solid var(--color-border)',
                      display: 'flex',
                      flexDirection: 'column',
                      gap: 'var(--space-2)',
                    }}
                  >
                    <div style={{ display: 'flex', alignItems: 'center', gap: 'var(--space-3)' }}>
                      <Avatar name={selectedEvent.actorName} size="md" />
                      <div>
                        <div style={{ fontWeight: 600, color: 'var(--color-ink)' }}>{selectedEvent.actorName}</div>
                        {selectedEvent.actorUserId ? (
                          <div style={{ fontSize: '0.75rem', color: 'var(--color-muted)', fontFamily: 'monospace' }}>
                            User ID: {selectedEvent.actorUserId}
                          </div>
                        ) : (
                          <div style={{ fontSize: '0.75rem', color: 'var(--color-muted)' }}>System Performed</div>
                        )}
                      </div>
                    </div>
                  </div>
                </div>

                {/* Resource Details */}
                <div style={{ display: 'flex', flexDirection: 'column', gap: 'var(--space-2)' }}>
                  <h4 style={{ margin: 0, fontSize: 'var(--font-size-metadata)', fontWeight: 600, color: 'var(--color-muted)', textTransform: 'uppercase', letterSpacing: '0.06em' }}>
                    Affected Resource
                  </h4>
                  <div
                    style={{
                      padding: 'var(--space-3) var(--space-4)',
                      borderRadius: 'var(--radius-card)',
                      backgroundColor: 'var(--color-surface)',
                      border: '1px solid var(--color-border)',
                      display: 'flex',
                      flexDirection: 'column',
                      gap: 'var(--space-2)',
                    }}
                  >
                    <div style={{ display: 'flex', alignItems: 'center', gap: 'var(--space-2)' }}>
                      {getResourceIcon(selectedEvent.resourceType)}
                      <span style={{ fontWeight: 600, color: 'var(--color-ink)' }}>{selectedEvent.resourceName}</span>
                    </div>

                    <div style={{ display: 'flex', alignItems: 'center', gap: 'var(--space-2)', fontSize: '0.75rem', color: 'var(--color-muted)' }}>
                      <span>Type:</span>
                      <Badge variant="outline" size="sm">
                        {auditResourceTypeLabel(selectedEvent.resourceType)}
                      </Badge>
                    </div>

                    {selectedEvent.resourceId && (
                      <div style={{ fontSize: '0.75rem', color: 'var(--color-muted)', fontFamily: 'monospace', overflowWrap: 'anywhere' }}>
                        Resource ID: {selectedEvent.resourceId}
                      </div>
                    )}
                  </div>
                </div>

                {/* Details / Payload */}
                <div style={{ display: 'flex', flexDirection: 'column', gap: 'var(--space-2)' }}>
                  <h4 style={{ margin: 0, fontSize: 'var(--font-size-metadata)', fontWeight: 600, color: 'var(--color-muted)', textTransform: 'uppercase', letterSpacing: '0.06em' }}>
                    Activity Description
                  </h4>
                  <div
                    style={{
                      padding: 'var(--space-4)',
                      borderRadius: 'var(--radius-card)',
                      backgroundColor: 'var(--color-surface)',
                      border: '1px solid var(--color-border)',
                      fontSize: 'var(--font-size-body)',
                      color: 'var(--color-text)',
                      lineHeight: 1.6,
                      whiteSpace: 'pre-wrap',
                      overflowWrap: 'anywhere',
                    }}
                  >
                    {selectedEvent.details || 'No detailed message provided for this event.'}
                  </div>
                </div>

                {/* Compliance Statement */}
                <div
                  style={{
                    display: 'flex',
                    alignItems: 'center',
                    gap: 'var(--space-2)',
                    padding: 'var(--space-3)',
                    borderRadius: 'var(--radius-card)',
                    backgroundColor: 'color-mix(in srgb, var(--color-sage) 12%, transparent)',
                    color: 'var(--color-muted)',
                    fontSize: '0.75rem',
                    lineHeight: 1.4,
                  }}
                >
                  <Shield size={16} style={{ color: 'var(--color-sage)', flexShrink: 0 }} />
                  <span>
                    This audit event record is immutable, tamper-resistant, and cryptographically linked to your tenant session.
                  </span>
                </div>
              </div>
            )}
          </Drawer>
        </>
      )}
    </PageContainer>
  )
}

export default AuditLogsPage
