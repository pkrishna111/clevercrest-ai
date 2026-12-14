import { Link } from 'react-router-dom'
import { Bell } from 'lucide-react'
import type { GetNotificationsResult } from '../../../notifications/notificationsApi'
import { notificationTypeLabel } from '../../../notifications/notificationsApi'
import { routePaths } from '../../../../app/router/routes'
import { Badge } from '../../../../components/ui'
import { DashboardWidgetShell } from '../DashboardWidgetShell'
import { formatRelativeTime, type WidgetSlice } from '../../types'

export interface NotificationsWidgetProps {
  slice: WidgetSlice<Extract<GetNotificationsResult, { kind: 'success' }>>
}

export function NotificationsWidget({ slice }: NotificationsWidgetProps) {
  const notifications = slice.data?.notifications ?? []
  const unreadCount = slice.data?.unreadCount ?? 0

  return (
    <DashboardWidgetShell
      eyebrow="Inbox"
      title="Recent Notifications"
      status={slice.status}
      badge={
        slice.status === 'success' ? (
          <Badge tone={unreadCount > 0 ? 'brand' : 'neutral'} variant="subtle" size="sm">
            {unreadCount} unread
          </Badge>
        ) : undefined
      }
      isEmpty={notifications.length === 0}
      emptyTitle="You're all caught up"
      emptyDescription="No notifications have been delivered for your account in this organization."
      emptyIcon={<Bell size={24} />}
      routePath={routePaths.notifications}
      routeLabel="Open Notification Center"
      errorMessage={slice.errorMessage}
    >
      <ul className="cc-dash-list" aria-label="Recent notifications">
        {notifications.slice(0, 5).map((item) => {
          const target = item.link?.startsWith('/') ? item.link : routePaths.notifications
          const badgeTone =
            item.tone === 'positive'
              ? 'success'
              : item.tone === 'negative'
                ? 'critical'
                : 'neutral'

          return (
            <li
              key={item.id}
              className={`cc-dash-list-item ${!item.isRead ? 'is-unread' : ''}`.trim()}
            >
              <div className="cc-dash-list-main">
                <Link to={target} className="cc-dash-list-title cc-dash-list-link">
                  {!item.isRead && <span className="cc-dash-unread-dot" aria-label="Unread" />}
                  {item.title}
                </Link>
                <p className="cc-dash-list-meta">
                  {item.message} &middot; {formatRelativeTime(item.occurredAt)}
                </p>
              </div>
              <div className="cc-dash-list-aside">
                <Badge tone={badgeTone} variant="subtle" size="sm">
                  {notificationTypeLabel(item.type)}
                </Badge>
              </div>
            </li>
          )
        })}
      </ul>
    </DashboardWidgetShell>
  )
}
