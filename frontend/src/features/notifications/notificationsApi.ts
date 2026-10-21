/**
 * Notifications service boundary (frontend only).
 *
 * STATUS
 * ------
 * There is no notification backend, no delivery service, and no notification
 * persistence. `getNotifications` returns MOCK FIXTURE data so the notification
 * centre can be built and reviewed.
 *
 * Deliberately NOT implemented here (see project implementation boundary):
 * - real notification delivery, background polling, or push
 * - WebSockets, Server-Sent Events, service workers, browser notifications
 * - notification persistence and backend read-state updates
 * - mark-as-read, dismiss, archive, or any other mutation
 *
 * READ-ONLY BY DESIGN. DESIGN.md defines no Notifications section, no
 * mark-as-read control, and no filtering requirement, so this module exposes no
 * write path of any kind. Read and unread state is fixture data: reloading the
 * page always restores the same state, so nothing can appear persistently read.
 */

/**
 * The kinds of resource a notification can concern. Used only to label the
 * resource in the list; it encodes no routing or permission model.
 */
export type NotificationResourceType =
  | 'document'
  | 'collection'
  | 'organization'
  | 'user'

/**
 * The documented Version 1.0 notification purposes, in a single small union.
 * Approval covers approval and rejection, access covers granted and rejected
 * access, processing covers pipeline outcomes, and system covers account and
 * service notices.
 */
export type NotificationType = 'approval' | 'access' | 'processing' | 'system'

/**
 * Restrained semantic emphasis for a notification, used only for the list marker.
 * `positive` and `negative` follow the DESIGN.md §13 success and critical
 * languages; `neutral` stays quiet. This is deliberately not a colour per
 * notification type, so a rejection is never marked with a success colour.
 */
export type NotificationTone = 'positive' | 'negative' | 'neutral'

export interface AppNotification {
  id: string
  type: NotificationType
  title: string
  message: string
  occurredAt: string
  /** Fixture read state. Nothing in this module changes it. */
  isRead: boolean
  resourceName: string | null
  resourceType: NotificationResourceType | null
  tone: NotificationTone
}

export type GetNotificationsResult =
  | { kind: 'success'; notifications: AppNotification[]; generatedAt: string }
  | { kind: 'unauthenticated' }
  | { kind: 'forbidden' }
  | { kind: 'error'; status: number }
  | { kind: 'network' }

const MINUTE_MS = 60_000
const HOUR_MS = 60 * MINUTE_MS
const DAY_MS = 24 * HOUR_MS

/** Anchor for the fixture so relative timestamps stay meaningful. */
const fixtureNow = Date.now()

function minutesAgo(minutes: number): string {
  return new Date(fixtureNow - minutes * MINUTE_MS).toISOString()
}

function hoursAgo(hours: number): string {
  return new Date(fixtureNow - hours * HOUR_MS).toISOString()
}

function daysAgo(days: number): string {
  return new Date(fixtureNow - days * DAY_MS).toISOString()
}

/**
 * MOCK FIXTURE — representative notifications, newest first.
 *
 * Document and collection names are the ones already used across the
 * application, and the account address matches the one the Dashboard already
 * displays. Read state is fixed sample data: no notification here was actually
 * delivered, and none is stored.
 */
const notificationFixtures: readonly AppNotification[] = [
  {
    id: 'notification-01',
    type: 'approval',
    title: 'Document awaiting review',
    message: 'Workplace Standards was submitted for approval in HR Policies.',
    occurredAt: minutesAgo(12),
    isRead: false,
    resourceName: 'Workplace Standards',
    resourceType: 'document',
    tone: 'neutral',
  },
  {
    id: 'notification-02',
    type: 'approval',
    title: 'Document rejected',
    message: 'Audit Preparation Notes was not accepted for approval in Accountancy.',
    occurredAt: hoursAgo(2),
    isRead: false,
    resourceName: 'Audit Preparation Notes',
    resourceType: 'document',
    tone: 'negative',
  },
  {
    id: 'notification-03',
    type: 'processing',
    title: 'Processing completed',
    message: 'Integration Notes finished processing for Projects and is ready for review.',
    occurredAt: hoursAgo(5),
    isRead: false,
    resourceName: 'Integration Notes',
    resourceType: 'document',
    tone: 'positive',
  },
  {
    id: 'notification-04',
    type: 'approval',
    title: 'Document approved',
    message: 'Reporting Requirements was approved as Version 1 in Projects.',
    occurredAt: daysAgo(1),
    isRead: true,
    resourceName: 'Reporting Requirements',
    resourceType: 'document',
    tone: 'positive',
  },
  {
    id: 'notification-05',
    type: 'access',
    title: 'Access granted',
    message: 'You were granted access to the Company Information shelf.',
    occurredAt: daysAgo(2),
    isRead: false,
    resourceName: 'Company Information',
    resourceType: 'collection',
    tone: 'positive',
  },
  {
    id: 'notification-06',
    type: 'access',
    title: 'Access rejected',
    message: 'Your request for access to the Economics shelf was declined.',
    occurredAt: daysAgo(3),
    isRead: true,
    resourceName: 'Economics',
    resourceType: 'collection',
    tone: 'negative',
  },
  {
    id: 'notification-07',
    type: 'system',
    title: 'Scheduled maintenance',
    message: 'CleverCrest will be unavailable for planned maintenance on Sunday evening.',
    occurredAt: daysAgo(4),
    isRead: true,
    resourceName: null,
    resourceType: null,
    tone: 'neutral',
  },
  {
    id: 'notification-08',
    type: 'approval',
    title: 'Document submitted',
    message: 'Supplier Onboarding Form was submitted for approval in Accountancy.',
    occurredAt: daysAgo(5),
    isRead: true,
    resourceName: 'Supplier Onboarding Form',
    resourceType: 'document',
    tone: 'neutral',
  },
  {
    id: 'notification-09',
    type: 'system',
    title: 'Email address verified',
    message: 'priya.raman@acme.example is now a verified address on your account.',
    occurredAt: daysAgo(6),
    isRead: true,
    resourceName: 'priya.raman@acme.example',
    resourceType: 'user',
    tone: 'neutral',
  },
  {
    id: 'notification-10',
    type: 'processing',
    title: 'Processing stopped',
    message: 'Processing for Health and Safety Briefing stopped before indexing.',
    occurredAt: daysAgo(8),
    isRead: true,
    resourceName: 'Health and Safety Briefing',
    resourceType: 'document',
    tone: 'negative',
  },
]

const NOTIFICATION_TYPE_LABELS: Record<NotificationType, string> = {
  approval: 'Approval',
  access: 'Access',
  processing: 'Processing',
  system: 'System',
}

export function notificationTypeLabel(type: NotificationType): string {
  return NOTIFICATION_TYPE_LABELS[type]
}

const RESOURCE_TYPE_LABELS: Record<NotificationResourceType, string> = {
  document: 'Document',
  collection: 'Collection',
  organization: 'Organization',
  user: 'User',
}

export function notificationResourceTypeLabel(
  type: NotificationResourceType,
): string {
  return RESOURCE_TYPE_LABELS[type]
}

/**
 * MOCK FIXTURE — local notification list only.
 * Newest first. No network call, no delivery, no storage, no mutation.
 */
export async function getNotifications(): Promise<GetNotificationsResult> {
  try {
    await new Promise((resolve) => setTimeout(resolve, 220))
    const notifications = [...notificationFixtures].sort(
      (a, b) => Date.parse(b.occurredAt) - Date.parse(a.occurredAt),
    )
    return {
      kind: 'success',
      notifications,
      generatedAt: new Date().toISOString(),
    }
  } catch {
    return { kind: 'network' }
  }
}