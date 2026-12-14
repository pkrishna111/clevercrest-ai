/**
 * Audit Logs service boundary.
 *
 * Connects to the live backend audit logs endpoint:
 *   GET /organizations/{id}/audit-logs — retrieve organization audit log entries
 *
 * Respects multi-tenancy and RBAC: requires audit_logs.view permission.
 * Supports server-side filtering (action, resource_type) and server-side pagination (skip, limit).
 */

import type { KnowledgeDocumentStatus } from '../../app/documents/documentsApi'
import {
  getOrganizations,
  resolveActiveOrganization,
} from '../roles-permissions/rolesPermissionsApi'

export type AuditResourceType =
  | 'document'
  | 'collection'
  | 'organization'
  | 'department'
  | 'member'
  | 'invitation'
  | 'access_request'
  | 'user'
  | string

export interface AuditEvent {
  id: string
  occurredAt: string
  actorName: string
  actorUserId?: string | null
  action: string
  resourceType: AuditResourceType
  resourceId?: string | null
  resourceName: string
  details: string
  outcome: KnowledgeDocumentStatus | string | null
}

export interface AuditQueryParams {
  action?: string
  resource_type?: string
  skip?: number
  limit?: number
}

export type GetAuditEventsResult =
  | { kind: 'success'; events: AuditEvent[]; total: number; generatedAt: string }
  | { kind: 'unauthenticated' }
  | { kind: 'forbidden' }
  | { kind: 'error'; status: number }
  | { kind: 'network' }

const RESOURCE_TYPE_LABELS: Record<string, string> = {
  document: 'Document',
  collection: 'Collection',
  organization: 'Organization',
  department: 'Department',
  member: 'Member',
  invitation: 'Invitation',
  access_request: 'Access Request',
  user: 'User',
}

export function auditResourceTypeLabel(type: AuditResourceType): string {
  if (RESOURCE_TYPE_LABELS[type]) {
    return RESOURCE_TYPE_LABELS[type]
  }
  return type
    .split('_')
    .map((word) => word.charAt(0).toUpperCase() + word.slice(1))
    .join(' ')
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

/**
 * Fetch persistent organization audit logs from the backend.
 * Supports server-side pagination (skip, limit) and server-side filtering (action, resource_type).
 */
export async function getAuditEvents(
  organizationId?: string,
  params?: AuditQueryParams,
): Promise<GetAuditEventsResult> {
  try {
    const tenantId = await resolveTenantId(organizationId)
    if (!tenantId) {
      return { kind: 'unauthenticated' }
    }

    const query = new URLSearchParams()
    query.set('skip', String(params?.skip ?? 0))
    query.set('limit', String(params?.limit ?? 50))
    if (params?.action && params.action !== 'all') {
      query.set('action', params.action)
    }
    if (params?.resource_type && params.resource_type !== 'all') {
      query.set('resource_type', params.resource_type)
    }

    const response = await fetch(
      `${apiBaseUrl}/organizations/${tenantId}/audit-logs?${query.toString()}`,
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
      events: Array<{
        id: string
        occurred_at: string
        actor_name: string
        actor_user_id: string | null
        action: string
        resource_type: string
        resource_id: string | null
        resource_name: string | null
        details: string | null
        outcome: string | null
      }>
      total: number
    }

    const events: AuditEvent[] = (data.events || []).map((raw) => {
      const fallbackName =
        raw.details?.match(/'([^']+)'/)?.[1] ||
        auditResourceTypeLabel(raw.resource_type) ||
        'Resource'

      return {
        id: String(raw.id),
        occurredAt: raw.occurred_at,
        actorName: raw.actor_name || 'System',
        actorUserId: raw.actor_user_id,
        action: raw.action,
        resourceType: raw.resource_type as AuditResourceType,
        resourceId: raw.resource_id,
        resourceName: raw.resource_name || fallbackName,
        details: raw.details || '',
        outcome: raw.outcome || null,
      }
    })

    return {
      kind: 'success',
      events,
      total: data.total ?? events.length,
      generatedAt: new Date().toISOString(),
    }
  } catch {
    return { kind: 'network' }
  }
}
