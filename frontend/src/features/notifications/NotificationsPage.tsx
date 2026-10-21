import { useEffect, useMemo, useState } from 'react'
import {
  getNotifications,
  type AppNotification,
} from './notificationsApi'
import { NotificationList } from './components/NotificationList'

type NotificationsRenderState =
  | { kind: 'loading' }
  | { kind: 'success'; notifications: AppNotification[] }
  | { kind: 'error' }

export function NotificationsPage() {
  const [state, setState] = useState<NotificationsRenderState>({
    kind: 'loading',
  })

  useEffect(() => {
    let cancelled = false
    void (async () => {
      const result = await getNotifications()
      if (cancelled) return
      if (result.kind === 'success') {
        setState({ kind: 'success', notifications: result.notifications })
        return
      }
      setState({ kind: 'error' })
    })()
    return () => {
      cancelled = true
    }
  }, [])

  const summary = useMemo(() => {
    if (state.kind !== 'success') return ''
    const unread = state.notifications.filter((entry) => !entry.isRead).length
    const total = state.notifications.length
    const noun = total === 1 ? 'notification' : 'notifications'
    const unreadNoun = unread === 1 ? 'notification' : 'notifications'
    return `${total} ${noun} · ${unread} unread ${unreadNoun}`
  }, [state])

  return (
    <section className="notifications-page" aria-labelledby="notifications-title">
      <header className="notifications-header">
        <div className="crest-divider" aria-hidden="true"><span /><span /></div>
        <p className="eyebrow">Account</p>
        <h1 id="notifications-title" className="notifications-title">Notifications</h1>
        <p className="notifications-subheading">
          Updates that concern you: approval decisions on your documents, changes to
          your access, and processing updates for knowledge you added. This record is
          read-only, so nothing here can be changed or dismissed.
        </p>
      </header>

      {state.kind === 'loading' && (
        <p className="notifications-state" role="status" aria-live="polite">
          Loading notifications…
        </p>
      )}

      {state.kind === 'error' && (
        <div className="notifications-state notifications-state-error" role="alert" aria-live="assertive">
          <p className="eyebrow">Unavailable</p>
          <p>Notifications could not be loaded. Return shortly or sign out if the issue continues.</p>
        </div>
      )}

      {state.kind === 'success' && (
        <>
          <p className="eyebrow notifications-summary">{summary}</p>

          {state.notifications.length === 0 ? (
            <div className="notifications-empty">
              <p className="eyebrow">Nothing waiting</p>
              <p>
                No notifications are waiting for you. Approval decisions, access
                changes, and processing updates will appear here.
              </p>
            </div>
          ) : (
            <NotificationList notifications={state.notifications} />
          )}

          <p className="notifications-footnote">
            CleverCrest is not delivering notifications yet. The entries above are
            sample frontend data showing the notification centre this release will
            provide, and no notification is stored, marked, or retained.
          </p>
        </>
      )}
    </section>
  )
}

export default NotificationsPage