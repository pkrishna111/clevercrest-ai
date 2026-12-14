import { useCallback, useEffect, useMemo, useState } from 'react'
import { Bell, CheckCheck, RefreshCw, Sparkles } from 'lucide-react'
import {
  getNotifications,
  markAllNotificationsAsRead,
  markNotificationAsRead,
  type AppNotification,
} from './notificationsApi'
import { NotificationList } from './components/NotificationList'
import { useToast } from '../../components/ui/useToast'
import {
  PageContainer,
  PageHeader,
  KnowledgeFilterBar,
  StatCard,
  Button,
  SearchInput,
  Select,
  SegmentedControl,
  EmptyState,
  Alert,
  Skeleton,
} from '../../components/ui'

type NotificationsRenderState =
  | { kind: 'loading' }
  | { kind: 'success'; notifications: AppNotification[]; unreadCount: number }
  | { kind: 'error' }

export function NotificationsPage() {
  const toast = useToast()
  const [state, setState] = useState<NotificationsRenderState>({
    kind: 'loading',
  })
  const [markingAll, setMarkingAll] = useState(false)
  const [markingId, setMarkingId] = useState<string | null>(null)
  const [isRefreshing, setIsRefreshing] = useState(false)

  // Filters
  const [searchQuery, setSearchQuery] = useState('')
  const [statusFilter, setStatusFilter] = useState<'all' | 'unread' | 'read'>('all')
  const [typeFilter, setTypeFilter] = useState<string>('all')

  const fetchNotifications = useCallback(async (isRefresh = false) => {
    if (isRefresh) {
      setIsRefreshing(true)
    }

    try {
      const result = await getNotifications()
      if (result.kind === 'success') {
        setState({
          kind: 'success',
          notifications: result.notifications,
          unreadCount: result.unreadCount,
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
  }, [])

  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect
    void fetchNotifications(false)
  }, [fetchNotifications])

  const handleMarkRead = async (id: string) => {
    setMarkingId(id)
    try {
      const ok = await markNotificationAsRead(id)
      if (ok) {
        setState((prev) => {
          if (prev.kind !== 'success') return prev
          const next = prev.notifications.map((n) =>
            n.id === id ? { ...n, isRead: true } : n,
          )
          const newUnread = Math.max(0, prev.unreadCount - 1)
          return {
            kind: 'success',
            notifications: next,
            unreadCount: newUnread,
          }
        })
        toast.success('Notification marked as read.')
      } else {
        toast.error('Could not mark notification as read.')
      }
    } catch {
      toast.error('Network error while updating notification.')
    } finally {
      setMarkingId(null)
    }
  }

  const handleMarkAllRead = async () => {
    setMarkingAll(true)
    try {
      const ok = await markAllNotificationsAsRead()
      if (ok) {
        setState((prev) => {
          if (prev.kind !== 'success') return prev
          return {
            kind: 'success',
            notifications: prev.notifications.map((n) => ({ ...n, isRead: true })),
            unreadCount: 0,
          }
        })
        toast.success('All notifications marked as read.')
      } else {
        toast.error('Could not mark all notifications as read.')
      }
    } catch {
      toast.error('Network error while updating notifications.')
    } finally {
      setMarkingAll(false)
    }
  }

  // Filtered list
  const filteredNotifications = useMemo(() => {
    if (state.kind !== 'success') return []

    let list = state.notifications

    // Read status filter
    if (statusFilter === 'unread') {
      list = list.filter((n) => !n.isRead)
    } else if (statusFilter === 'read') {
      list = list.filter((n) => n.isRead)
    }

    // Category / Type filter
    if (typeFilter !== 'all') {
      list = list.filter((n) => n.type === typeFilter)
    }

    // Search query
    const q = searchQuery.trim().toLowerCase()
    if (q) {
      list = list.filter(
        (n) =>
          n.title.toLowerCase().includes(q) ||
          n.message.toLowerCase().includes(q) ||
          (n.resourceName && n.resourceName.toLowerCase().includes(q)),
      )
    }

    return list
  }, [state, statusFilter, typeFilter, searchQuery])

  const hasActiveFilters = searchQuery.trim() !== '' || statusFilter !== 'all' || typeFilter !== 'all'

  const clearFilters = () => {
    setSearchQuery('')
    setStatusFilter('all')
    setTypeFilter('all')
  }

  const unreadCount = state.kind === 'success' ? state.unreadCount : 0
  const totalCount = state.kind === 'success' ? state.notifications.length : 0

  return (
    <PageContainer>
      <PageHeader
        eyebrow="Account & Activity"
        title="Notifications"
        description="Recent updates and activity concerning your documents, department assignments, and platform events."
        actions={
          <div style={{ display: 'flex', alignItems: 'center', gap: 'var(--space-2)' }}>
            <Button
              variant="outline"
              size="sm"
              iconLeft={<RefreshCw size={14} className={isRefreshing ? 'spin-icon' : ''} />}
              onClick={() => void fetchNotifications(true)}
              disabled={isRefreshing || state.kind === 'loading'}
            >
              {isRefreshing ? 'Refreshing…' : 'Refresh'}
            </Button>

            {unreadCount > 0 && (
              <Button
                variant="primary"
                size="sm"
                iconLeft={<CheckCheck size={14} />}
                disabled={markingAll || state.kind !== 'success'}
                onClick={() => void handleMarkAllRead()}
              >
                {markingAll ? 'Marking all…' : 'Mark all as read'}
              </Button>
            )}
          </div>
        }
      />

      {/* Loading state */}
      {state.kind === 'loading' && (
        <div style={{ display: 'flex', flexDirection: 'column', gap: 'var(--space-4)' }}>
          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(220px, 1fr))', gap: 'var(--space-4)' }}>
            <Skeleton height="5rem" />
            <Skeleton height="5rem" />
          </div>
          <Skeleton height="3.5rem" />
          <Skeleton height="5rem" />
          <Skeleton height="5rem" />
        </div>
      )}

      {/* Error state */}
      {state.kind === 'error' && (
        <Alert
          tone="error"
          title="Notifications Unavailable"
          action={
            <Button variant="outline" size="sm" onClick={() => void fetchNotifications(false)}>
              Try Again
            </Button>
          }
        >
          Could not load your notifications. Please check your connection or refresh the page.
        </Alert>
      )}

      {/* Success state */}
      {state.kind === 'success' && (
        <>
          {/* Stat summary cards */}
          <div
            style={{
              display: 'grid',
              gridTemplateColumns: 'repeat(auto-fit, minmax(200px, 1fr))',
              gap: 'var(--space-4)',
              marginBottom: 'var(--space-6)',
            }}
          >
            <StatCard
              id="recent-notifications"
              eyebrow="Activity"
              label="Recent Notifications"
              value={totalCount}
              summary="Latest activity for your account"
              icon={<Bell size={18} style={{ color: 'var(--color-brand)' }} />}
            />
            <StatCard
              id="unread-notifications"
              eyebrow="Pending"
              label="Unread"
              value={unreadCount}
              summary={unreadCount === 1 ? '1 update awaiting review' : `${unreadCount} updates awaiting review`}
              icon={<Sparkles size={18} style={{ color: unreadCount > 0 ? 'var(--color-brand)' : 'var(--color-muted)' }} />}
            />
          </div>

          {/* Filtering Toolbar */}
          <KnowledgeFilterBar
            search={
              <SearchInput
                placeholder="Search recent notifications…"
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.target.value)}
                onClear={() => setSearchQuery('')}
              />
            }
            statusFilter={
              <SegmentedControl
                options={[
                  { value: 'all', label: 'All' },
                  { value: 'unread', label: `Unread (${unreadCount})` },
                  { value: 'read', label: 'Read' },
                ]}
                value={statusFilter}
                onChange={(val) => setStatusFilter(val as 'all' | 'unread' | 'read')}
                size="sm"
              />
            }
            filter={
              <Select
                value={typeFilter}
                onChange={(e) => setTypeFilter(e.target.value)}
                options={[
                  { value: 'all', label: 'All Categories' },
                  { value: 'approval', label: 'Approvals' },
                  { value: 'department', label: 'Departments' },
                  { value: 'system', label: 'System' },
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
                Showing {filteredNotifications.length} of {totalCount}
              </span>
            }
          />

          {/* List or Empty State */}
          {totalCount === 0 ? (
            <EmptyState
              title="All caught up"
              description="No notifications are currently waiting for you. Approval decisions, department assignments, and operational updates will appear here."
              icon={<Bell size={32} style={{ color: 'var(--color-sage)' }} />}
            />
          ) : filteredNotifications.length === 0 ? (
            <EmptyState
              title="No matching notifications"
              description="No notifications match your current search and filter criteria. Try adjusting or clearing your filters."
              action={
                <Button variant="outline" size="sm" onClick={clearFilters}>
                  Clear Filters
                </Button>
              }
            />
          ) : (
            <NotificationList
              notifications={filteredNotifications}
              onMarkRead={handleMarkRead}
              markingReadId={markingId}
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
            Displaying up to 50 most recent persistent notifications for your authenticated organization session.
          </p>
        </>
      )}
    </PageContainer>
  )
}

export default NotificationsPage
