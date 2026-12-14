import { useCallback, useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { Bell, CheckCheck, Clock, ArrowRight } from 'lucide-react'
import {
  getNotifications,
  markAllNotificationsAsRead,
  markNotificationAsRead,
  type AppNotification,
} from '../notificationsApi'
import { Popover } from '../../../components/ui/Popover'
import { Badge } from '../../../components/ui/Badge'
import { Spinner } from '../../../components/ui/Spinner'
import { routePaths } from '../../../app/router/routes'

export interface NotificationBellPopoverProps {
  organizationId?: string
}

function formatRelativeTime(iso: string): string {
  try {
    const diffMs = Date.now() - new Date(iso).getTime()
    const diffMins = Math.floor(diffMs / 60000)
    if (diffMins < 1) return 'Just now'
    if (diffMins < 60) return `${diffMins}m ago`
    const diffHours = Math.floor(diffMins / 60)
    if (diffHours < 24) return `${diffHours}h ago`
    const diffDays = Math.floor(diffHours / 24)
    if (diffDays < 7) return `${diffDays}d ago`
    return new Date(iso).toLocaleDateString(undefined, { month: 'short', day: 'numeric' })
  } catch {
    return 'Recent'
  }
}

export function NotificationBellPopover({ organizationId }: NotificationBellPopoverProps) {
  const [isOpen, setIsOpen] = useState(false)
  const [notifications, setNotifications] = useState<AppNotification[]>([])
  const [loading, setLoading] = useState(false)
  const [markingAll, setMarkingAll] = useState(false)
  const [lastFetched, setLastFetched] = useState(0)

  const loadNotifications = useCallback(async () => {
    setLoading(true)
    try {
      const res = await getNotifications(organizationId)
      if (res.kind === 'success') {
        setNotifications(res.notifications)
        setLastFetched(Date.now())
      }
    } finally {
      setLoading(false)
    }
  }, [organizationId])

  // Initial load to know unread count without synchronous setState in effect
  useEffect(() => {
    let isMounted = true
    const fetchInitial = async () => {
      try {
        const res = await getNotifications(organizationId)
        if (isMounted && res.kind === 'success') {
          setNotifications(res.notifications)
          setLastFetched(Date.now())
        }
      } catch {
        // Ignore initial fetch errors
      }
    }
    void fetchInitial()
    return () => {
      isMounted = false
    }
  }, [organizationId])

  // Refresh when opening popover if more than 30s passed
  const handleOpenChange = (open: boolean) => {
    setIsOpen(open)
    if (open && Date.now() - lastFetched > 30000) {
      void loadNotifications()
    }
  }

  const handleMarkRead = async (id: string, e: React.MouseEvent) => {
    e.stopPropagation()
    const ok = await markNotificationAsRead(id, organizationId)
    if (ok) {
      setNotifications((prev) =>
        prev.map((n) => (n.id === id ? { ...n, isRead: true } : n)),
      )
    }
  }

  const handleMarkAllRead = async () => {
    setMarkingAll(true)
    try {
      const ok = await markAllNotificationsAsRead(organizationId)
      if (ok) {
        setNotifications((prev) => prev.map((n) => ({ ...n, isRead: true })))
      }
    } finally {
      setMarkingAll(false)
    }
  }

  const unreadCount = notifications.filter((n) => !n.isRead).length
  const recentNotifications = notifications.slice(0, 5)

  return (
    <Popover
      isOpen={isOpen}
      onOpenChange={handleOpenChange}
      align="end"
      width="22rem"
      className="cc-notification-popover"
      trigger={
        <button
          type="button"
          aria-label={unreadCount > 0 ? `Notifications (${unreadCount} unread)` : 'Notifications'}
          className="cc-icon-btn cc-icon-btn-ghost cc-icon-btn-md cc-header-bell-btn"
        >
          <Bell size={18} />
          {unreadCount > 0 && (
            <span className="cc-bell-unread-dot" aria-hidden="true" />
          )}
        </button>
      }
    >
      <div className="cc-notification-panel">
        <div className="cc-notification-panel-header">
          <div className="cc-notification-panel-title-row">
            <h3 className="cc-notification-panel-title">Notifications</h3>
            {unreadCount > 0 && (
              <Badge tone="brand" size="sm">
                {unreadCount} unread
              </Badge>
            )}
          </div>
          {unreadCount > 0 && (
            <button
              type="button"
              onClick={() => void handleMarkAllRead()}
              disabled={markingAll}
              className="cc-notification-mark-all-btn"
            >
              <CheckCheck size={14} />
              <span>{markingAll ? 'Marking…' : 'Mark all read'}</span>
            </button>
          )}
        </div>

        <div className="cc-notification-panel-body">
          {loading && notifications.length === 0 ? (
            <div className="cc-notification-panel-loading">
              <Spinner size="sm" />
              <span>Loading notifications…</span>
            </div>
          ) : recentNotifications.length === 0 ? (
            <div className="cc-notification-panel-empty">
              <p className="cc-notification-empty-title">Nothing waiting</p>
              <p className="cc-notification-empty-desc">
                Approval decisions, access updates, and processing alerts will appear here.
              </p>
            </div>
          ) : (
            <ul className="cc-notification-panel-list" aria-label="Recent notifications">
              {recentNotifications.map((item) => (
                <li
                  key={item.id}
                  className={`cc-notification-panel-item ${item.isRead ? 'is-read' : 'is-unread'}`}
                >
                  <div className="cc-notification-panel-item-main">
                    <div className="cc-notification-panel-item-top">
                      <span className="cc-notification-panel-item-title">{item.title}</span>
                      <span className="cc-notification-panel-item-time">
                        <Clock size={11} aria-hidden="true" />
                        <span>{formatRelativeTime(item.occurredAt)}</span>
                      </span>
                    </div>
                    <p className="cc-notification-panel-item-msg">{item.message}</p>
                    {item.resourceName && (
                      <span className="cc-notification-panel-item-resource">
                        {item.resourceType ? `${item.resourceType}: ` : ''}{item.resourceName}
                      </span>
                    )}
                  </div>
                  {!item.isRead && (
                    <button
                      type="button"
                      onClick={(e) => void handleMarkRead(item.id, e)}
                      title="Mark as read"
                      aria-label="Mark notification as read"
                      className="cc-notification-item-mark-btn"
                    >
                      <span className="cc-notification-unread-indicator" />
                    </button>
                  )}
                </li>
              ))}
            </ul>
          )}
        </div>

        <div className="cc-notification-panel-footer">
          <Link
            to={routePaths.notifications}
            onClick={() => setIsOpen(false)}
            className="cc-notification-view-all-link"
          >
            <span>View all notifications</span>
            <ArrowRight size={14} />
          </Link>
        </div>
      </div>
    </Popover>
  )
}
