import { Link } from 'react-router-dom'
import { Check, ExternalLink, Clock, Bell, CheckCircle2, AlertCircle, Building2, FileCheck } from 'lucide-react'
import { Badge, Button } from '../../../components/ui'
import {
  notificationResourceTypeLabel,
  notificationTypeLabel,
  type AppNotification,
  type NotificationType,
} from '../notificationsApi'

export interface NotificationListProps {
  notifications: readonly AppNotification[]
  onMarkRead?: (id: string) => void
  markingReadId?: string | null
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
    return new Date(iso).toLocaleDateString(undefined, {
      month: 'short',
      day: 'numeric',
      year: new Date(iso).getFullYear() !== new Date().getFullYear() ? 'numeric' : undefined,
    })
  } catch {
    return 'Recently'
  }
}

function formatFullDate(iso: string): string {
  try {
    return new Date(iso).toLocaleString(undefined, {
      dateStyle: 'medium',
      timeStyle: 'short',
    })
  } catch {
    return iso
  }
}

function getNotificationIcon(type: NotificationType, tone: string) {
  if (type === 'approval') {
    return <FileCheck size={18} style={{ color: tone === 'positive' ? 'var(--color-success)' : tone === 'negative' ? 'var(--color-critical)' : 'var(--color-brand)' }} />
  }
  if (type === 'department') {
    return <Building2 size={18} style={{ color: 'var(--color-sage)' }} />
  }
  if (tone === 'positive') {
    return <CheckCircle2 size={18} style={{ color: 'var(--color-success)' }} />
  }
  if (tone === 'negative') {
    return <AlertCircle size={18} style={{ color: 'var(--color-critical)' }} />
  }
  return <Bell size={18} style={{ color: 'var(--color-brand)' }} />
}

export function NotificationList({
  notifications,
  onMarkRead,
  markingReadId,
}: NotificationListProps) {
  return (
    <div
      style={{
        display: 'flex',
        flexDirection: 'column',
        gap: 'var(--space-3)',
      }}
      role="feed"
      aria-label="Notifications list"
    >
      {notifications.map((notification) => {
        const isRead = notification.isRead
        const isMarking = markingReadId === notification.id

        return (
          <article
            key={notification.id}
            style={{
              display: 'flex',
              flexDirection: 'column',
              gap: 'var(--space-3)',
              padding: 'var(--space-4) var(--space-5)',
              borderRadius: 'var(--radius-card)',
              backgroundColor: isRead
                ? 'var(--color-surface)'
                : 'color-mix(in srgb, var(--color-brand-soft) 18%, var(--color-surface))',
              border: '1px solid',
              borderColor: isRead
                ? 'var(--color-border)'
                : 'color-mix(in srgb, var(--color-brand) 30%, var(--color-border))',
              boxShadow: isRead ? 'var(--shadow-soft)' : '0 2px 8px rgba(0, 0, 0, 0.05)',
              transition: 'background-color 0.2s ease, border-color 0.2s ease',
              position: 'relative',
            }}
          >
            <div
              style={{
                display: 'flex',
                alignItems: 'flex-start',
                justifyContent: 'space-between',
                gap: 'var(--space-3)',
                flexWrap: 'wrap',
              }}
            >
              <div style={{ display: 'flex', alignItems: 'center', gap: 'var(--space-3)' }}>
                <div
                  style={{
                    display: 'flex',
                    alignItems: 'center',
                    justifyContent: 'center',
                    width: '2.25rem',
                    height: '2.25rem',
                    borderRadius: 'var(--radius-button)',
                    backgroundColor: 'var(--color-surface-secondary)',
                    border: '1px solid var(--color-border)',
                    flexShrink: 0,
                  }}
                >
                  {getNotificationIcon(notification.type, notification.tone)}
                </div>

                <div>
                  <div style={{ display: 'flex', alignItems: 'center', gap: 'var(--space-2)', flexWrap: 'wrap' }}>
                    <h3
                      style={{
                        margin: 0,
                        fontSize: 'var(--font-size-body)',
                        fontWeight: isRead ? 500 : 600,
                        color: 'var(--color-ink)',
                      }}
                    >
                      {notification.title}
                    </h3>
                    {!isRead && (
                      <span
                        style={{
                          display: 'inline-flex',
                          alignItems: 'center',
                          padding: '0.125rem 0.5rem',
                          borderRadius: '9999px',
                          fontSize: '0.6875rem',
                          fontWeight: 600,
                          letterSpacing: '0.04em',
                          textTransform: 'uppercase',
                          backgroundColor: 'color-mix(in srgb, var(--color-brand) 15%, transparent)',
                          color: 'var(--color-brand-strong)',
                        }}
                      >
                        Unread
                      </span>
                    )}
                  </div>

                  <div
                    style={{
                      display: 'flex',
                      alignItems: 'center',
                      gap: 'var(--space-2)',
                      marginTop: '0.25rem',
                      fontSize: 'var(--font-size-metadata)',
                      color: 'var(--color-muted)',
                      flexWrap: 'wrap',
                    }}
                  >
                    <Badge variant="outline" size="sm">
                      {notificationTypeLabel(notification.type)}
                    </Badge>

                    {notification.resourceName && notification.resourceType && (
                      <span>
                        {notificationResourceTypeLabel(notification.resourceType)}: {notification.resourceName}
                      </span>
                    )}

                    <span>·</span>

                    <span
                      style={{ display: 'inline-flex', alignItems: 'center', gap: '0.25rem' }}
                      title={formatFullDate(notification.occurredAt)}
                    >
                      <Clock size={12} />
                      {formatRelativeTime(notification.occurredAt)}
                    </span>
                  </div>
                </div>
              </div>

              {/* Actions */}
              <div style={{ display: 'flex', alignItems: 'center', gap: 'var(--space-2)', marginLeft: 'auto' }}>
                {notification.link && (
                  <Link
                    to={notification.link}
                    className="cc-btn cc-btn-ghost cc-btn-sm"
                    style={{ display: 'inline-flex', alignItems: 'center', gap: '0.25rem' }}
                  >
                    View
                    <ExternalLink size={14} />
                  </Link>
                )}

                {!isRead && onMarkRead && (
                  <Button
                    variant="outline"
                    size="sm"
                    onClick={() => onMarkRead(notification.id)}
                    disabled={isMarking}
                    iconLeft={<Check size={14} />}
                  >
                    {isMarking ? 'Marking…' : 'Mark as read'}
                  </Button>
                )}
              </div>
            </div>

            <p
              style={{
                margin: 0,
                color: 'var(--color-text)',
                fontSize: 'var(--font-size-body)',
                lineHeight: 1.55,
                paddingLeft: '3rem',
              }}
            >
              {notification.message}
            </p>
          </article>
        )
      })}
    </div>
  )
}

export default NotificationList
