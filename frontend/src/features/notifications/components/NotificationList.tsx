import {
  notificationResourceTypeLabel,
  notificationTypeLabel,
  type AppNotification,
} from '../notificationsApi'

export interface NotificationListProps {
  notifications: readonly AppNotification[]
}

function formatTimestamp(iso: string): string {
  return new Date(iso).toLocaleString(undefined, {
    day: 'numeric',
    month: 'short',
    year: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  })
}

/**
 * Read-only notification list. Nothing here is interactive: no mark-as-read
 * control, no dismiss, no link, so no notification can change state.
 *
 * Unread state is carried by three signals so it never depends on colour alone:
 * a visible "Unread" label, stronger title typography, and a filled marker.
 * Read entries carry no state label at all, which is what keeps them quiet.
 */
export function NotificationList({ notifications }: NotificationListProps) {
  return (
    <ul className="notification-list" aria-label="Notifications">
      {notifications.map((notification) => (
        <li
          key={notification.id}
          className={`notification-item${notification.isRead ? ' is-read' : ''}`}
          data-tone={notification.tone}
        >
          <div className="notification-item-head">
            {notification.isRead ? null : (
              <span className="notification-item-unread">Unread</span>
            )}
            <p className="eyebrow notification-item-timestamp">
              {formatTimestamp(notification.occurredAt)}
            </p>
          </div>
          <p className="notification-item-title">{notification.title}</p>
          <p className="notification-item-message">{notification.message}</p>
          <p className="notification-item-metadata">
            {notification.resourceName && notification.resourceType
              ? `${notificationTypeLabel(notification.type)} · ${notificationResourceTypeLabel(notification.resourceType)} · ${notification.resourceName}`
              : notificationTypeLabel(notification.type)}
          </p>
        </li>
      ))}
    </ul>
  )
}