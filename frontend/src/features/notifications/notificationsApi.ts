/**
 * Notifications service boundary.
 *
 * Connects to the live backend notifications endpoints:
 *   GET   /organizations/{id}/notifications                 — retrieve user notifications
 *   PATCH /organizations/{id}/notifications/{nid}/read       — mark a notification as read
 *   POST  /organizations/{id}/notifications/mark-all-read   — mark all user notifications as read
 */

import {
  getOrganizations,
  resolveActiveOrganization,
} from '../roles-permissions/rolesPermissionsApi'

export type NotificationResourceType =
  | 'document'
  | 'collection'
  | 'organization'
  | 'user'

export type NotificationType =
  | 'approval'
  | 'access'
  | 'department'
  | 'processing'
  | 'system'

export type NotificationTone = 'positive' | 'negative' | 'neutral'

export interface AppNotification {
  id: string
  type: NotificationType
  title: string
  message: string
  occurredAt: string
  isRead: boolean
  resourceName: string | null
  resourceType: NotificationResourceType | null
  tone: NotificationTone
  link?: string | null
}

export type GetNotificationsResult =
  | { kind: 'success'; notifications: AppNotification[]; unreadCount: number; generatedAt: string }
  | { kind: 'unauthenticated' }
  | { kind: 'forbidden' }
  | { kind: 'error'; status: number }
  | { kind: 'network' }

const NOTIFICATION_TYPE_LABELS: Record<NotificationType, string> = {
  approval: 'Approval',
  access: 'Access',
  department: 'Department',
  processing: 'Processing',
  system: 'System',
}

export function notificationTypeLabel(type: NotificationType): string {
  return NOTIFICATION_TYPE_LABELS[type] ?? 'System'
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
  return RESOURCE_TYPE_LABELS[type] ?? 'Resource'
}

const apiBaseUrl =
  (import.meta.env.VITE_API_BASE_URL as string | undefined)?.replace(/\/+$/, '') ??
  'http://localhost:8000'

async function resolveTenantId(preferredOrganizationId?: string): Promise<string | null> {
  if (preferredOrganizationId) return preferredOrganizationId

  try {
    const orgsRes = await getOrganizations()
    if (orgsRes.kind === 'success' && orgsRes.organizations.length > 0) {
      const active = resolveActiveOrganization(orgsRes.organizations)
      return active?.id ?? orgsRes.organizations[0].id
    }
  } catch {
    return null
  }
  return null
}

export async function getNotifications(
  organizationId?: string,
  limit: number = 50,
): Promise<GetNotificationsResult> {
  try {
    const tenantId = await resolveTenantId(organizationId)
    if (!tenantId) {
      return { kind: 'unauthenticated' }
    }

    const response = await fetch(
      `${apiBaseUrl}/organizations/${tenantId}/notifications?limit=${limit}`,
      {
        method: 'GET',
        credentials: 'include',
        headers: { Accept: 'application/json' },
      },
    )

    if (!response.ok) {
      if (response.status === 401) return { kind: 'unauthenticated' }
      if (response.status === 403) return { kind: 'forbidden' }
      return { kind: 'error', status: response.status }
    }

    const data = (await response.json()) as {
      notifications: Array<{
        id: string
        type: string
        tone: string
        title: string
        message: string
        link: string | null
        is_read: boolean
        occurred_at: string
      }>
      unread_count: number
    }

    const notifications: AppNotification[] = (data.notifications || []).map((raw) => ({
      id: String(raw.id),
      type: (['approval', 'access', 'department', 'processing', 'system'].includes(raw.type)
        ? raw.type
        : 'system') as NotificationType,
      title: raw.title,
      message: raw.message,
      occurredAt: raw.occurred_at,
      isRead: Boolean(raw.is_read),
      resourceName: null,
      resourceType: null,
      tone: (['positive', 'negative', 'neutral'].includes(raw.tone)
        ? raw.tone
        : 'neutral') as NotificationTone,
      link: raw.link ?? null,
    }))

    return {
      kind: 'success',
      notifications,
      unreadCount: data.unread_count ?? 0,
      generatedAt: new Date().toISOString(),
    }
  } catch {
    return { kind: 'network' }
  }
}

export async function markNotificationAsRead(
  notificationId: string,
  organizationId?: string,
): Promise<boolean> {
  try {
    const tenantId = await resolveTenantId(organizationId)
    if (!tenantId) return false

    const response = await fetch(
      `${apiBaseUrl}/organizations/${tenantId}/notifications/${notificationId}/read`,
      {
        method: 'PATCH',
        credentials: 'include',
        headers: { Accept: 'application/json' },
      },
    )
    return response.ok
  } catch {
    return false
  }
}

export async function markAllNotificationsAsRead(
  organizationId?: string,
): Promise<boolean> {
  try {
    const tenantId = await resolveTenantId(organizationId)
    if (!tenantId) return false

    const response = await fetch(
      `${apiBaseUrl}/organizations/${tenantId}/notifications/mark-all-read`,
      {
        method: 'POST',
        credentials: 'include',
        headers: { Accept: 'application/json' },
      },
    )
    return response.ok
  } catch {
    return false
  }
}
