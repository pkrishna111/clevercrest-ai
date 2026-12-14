/**
 * Access Requests service boundary.
 *
 * Connects to the live backend access requests endpoints:
 *   GET  /organizations/{id}/access-requests                           — list access requests
 *   GET  /organizations/{id}/access-requests/requestable-collections   — list requestable collections
 *   POST /organizations/{id}/access-requests                           — submit access request
 *   POST /organizations/{id}/access-requests/{req_id}/review           — approve/reject request
 *   POST /organizations/{id}/access-requests/{req_id}/revoke           — revoke access grant
 */

import {
  getOrganizations,
  resolveActiveOrganization,
} from '../roles-permissions/rolesPermissionsApi'

export type AccessRequestStatus = 'pending' | 'approved' | 'rejected' | 'revoked'

export interface AccessRequestItem {
  id: string
  organizationId: string
  collectionId: string
  collectionName: string
  departmentId: string | null
  departmentName: string | null
  requesterUserId: string
  requesterName: string
  requesterEmail: string
  reason: string
  status: AccessRequestStatus
  reviewedByUserId: string | null
  reviewedByName: string | null
  reviewComment: string | null
  createdAt: string
  reviewedAt: string | null
}

export interface RequestableDepartment {
  id: string | null
  name: string
  isOrgWide: boolean
  collectionCount: number
}

export interface RequestableCollection {
  id: string
  name: string
  description: string | null
  departmentId: string | null
  departmentName: string | null
}

export interface AccessRequestCreatePayload {
  collection_id: string
  department_id?: string | null
  reason: string
}

export interface AccessRequestReviewPayload {
  decision: 'approved' | 'rejected' | 'revoked'
  review_comment?: string | null
}

export type ListAccessRequestsResult =
  | { kind: 'success'; requests: AccessRequestItem[]; total: number; pendingCount?: number }
  | { kind: 'unauthenticated' }
  | { kind: 'forbidden' }
  | { kind: 'error'; status: number; message?: string }
  | { kind: 'network' }

export type RequestableDepartmentsResult =
  | { kind: 'success'; departments: RequestableDepartment[] }
  | { kind: 'unauthenticated' }
  | { kind: 'forbidden' }
  | { kind: 'error'; status: number; message?: string }
  | { kind: 'network' }

export type RequestableCollectionsResult =
  | { kind: 'success'; collections: RequestableCollection[] }
  | { kind: 'unauthenticated' }
  | { kind: 'forbidden' }
  | { kind: 'error'; status: number; message?: string }
  | { kind: 'network' }

export type MutateAccessRequestResult =
  | { kind: 'success'; request: AccessRequestItem }
  | { kind: 'unauthenticated' }
  | { kind: 'forbidden' }
  | { kind: 'conflict'; message: string }
  | { kind: 'validation'; message: string }
  | { kind: 'error'; status: number; message?: string }
  | { kind: 'network' }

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

function mapRawItem(raw: Record<string, unknown>): AccessRequestItem {
  return {
    id: String(raw.id),
    organizationId: String(raw.organization_id),
    collectionId: String(raw.collection_id),
    collectionName: String(raw.collection_name ?? 'Collection'),
    departmentId: raw.department_id ? String(raw.department_id) : null,
    departmentName: raw.department_name ? String(raw.department_name) : null,
    requesterUserId: String(raw.requester_user_id),
    requesterName: String(raw.requester_name ?? 'Requester'),
    requesterEmail: String(raw.requester_email ?? ''),
    reason: String(raw.reason ?? ''),
    status: (raw.status as AccessRequestStatus) ?? 'pending',
    reviewedByUserId: raw.reviewed_by_user_id ? String(raw.reviewed_by_user_id) : null,
    reviewedByName: raw.reviewed_by_name ? String(raw.reviewed_by_name) : null,
    reviewComment: raw.review_comment ? String(raw.review_comment) : null,
    createdAt: String(raw.created_at),
    reviewedAt: raw.reviewed_at ? String(raw.reviewed_at) : null,
  }
}

export async function listAccessRequests(
  statusFilter?: string,
  organizationId?: string,
  limit?: number,
): Promise<ListAccessRequestsResult> {
  try {
    const tenantId = await resolveTenantId(organizationId)
    if (!tenantId) return { kind: 'unauthenticated' }

    const url = new URL(`${apiBaseUrl}/organizations/${tenantId}/access-requests`)
    if (statusFilter && statusFilter !== 'all') {
      url.searchParams.set('status', statusFilter)
    }
    if (limit !== undefined) {
      url.searchParams.set('limit', String(limit))
    }

    const response = await fetch(url.toString(), {
      method: 'GET',
      credentials: 'include',
      headers: { Accept: 'application/json' },
    })

    if (!response.ok) {
      if (response.status === 401) return { kind: 'unauthenticated' }
      if (response.status === 403) return { kind: 'forbidden' }
      return { kind: 'error', status: response.status }
    }

    const data = (await response.json()) as {
      requests: Array<Record<string, unknown>>
      total: number
      pending_count?: number | null
    }

    return {
      kind: 'success',
      requests: (data.requests || []).map(mapRawItem),
      total: data.total,
      pendingCount: typeof data.pending_count === 'number' ? data.pending_count : undefined,
    }
  } catch {
    return { kind: 'network' }
  }
}

export async function getRequestableDepartments(
  organizationId?: string,
): Promise<RequestableDepartmentsResult> {
  try {
    const tenantId = await resolveTenantId(organizationId)
    if (!tenantId) return { kind: 'unauthenticated' }

    const response = await fetch(
      `${apiBaseUrl}/organizations/${tenantId}/access-requests/requestable-departments`,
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
      departments: Array<{
        id: string | null
        name: string
        is_org_wide: boolean
        collection_count: number
      }>
      total: number
    }

    return {
      kind: 'success',
      departments: (data.departments || []).map((d) => ({
        id: d.id ? String(d.id) : null,
        name: String(d.name),
        isOrgWide: Boolean(d.is_org_wide),
        collectionCount: Number(d.collection_count || 0),
      })),
    }
  } catch {
    return { kind: 'network' }
  }
}

export async function getRequestableCollections(
  options?: { departmentId?: string | null; isOrgWide?: boolean },
  organizationId?: string,
): Promise<RequestableCollectionsResult> {
  try {
    const tenantId = await resolveTenantId(organizationId)
    if (!tenantId) return { kind: 'unauthenticated' }

    const url = new URL(
      `${apiBaseUrl}/organizations/${tenantId}/access-requests/requestable-collections`,
    )
    if (options?.isOrgWide) {
      url.searchParams.set('is_org_wide', 'true')
    } else if (options?.departmentId) {
      url.searchParams.set('department_id', options.departmentId)
    }

    const response = await fetch(url.toString(), {
      method: 'GET',
      credentials: 'include',
      headers: { Accept: 'application/json' },
    })

    if (!response.ok) {
      if (response.status === 401) return { kind: 'unauthenticated' }
      if (response.status === 403) return { kind: 'forbidden' }
      return { kind: 'error', status: response.status }
    }

    const data = (await response.json()) as {
      collections: Array<Record<string, unknown>>
      total: number
    }

    return {
      kind: 'success',
      collections: (data.collections || []).map((c) => ({
        id: String(c.id),
        name: String(c.name),
        description: c.description ? String(c.description) : null,
        departmentId: c.department_id ? String(c.department_id) : null,
        departmentName: c.department_name ? String(c.department_name) : null,
      })),
    }
  } catch {
    return { kind: 'network' }
  }
}

export async function createAccessRequest(
  payload: AccessRequestCreatePayload,
  organizationId?: string,
): Promise<MutateAccessRequestResult> {
  try {
    const tenantId = await resolveTenantId(organizationId)
    if (!tenantId) return { kind: 'unauthenticated' }

    const response = await fetch(`${apiBaseUrl}/organizations/${tenantId}/access-requests`, {
      method: 'POST',
      credentials: 'include',
      headers: {
        'Content-Type': 'application/json',
        Accept: 'application/json',
      },
      body: JSON.stringify(payload),
    })

    if (!response.ok) {
      const err = (await response.json().catch(() => ({}))) as { detail?: string }
      const detail = err.detail || 'Failed to submit access request.'
      if (response.status === 401) return { kind: 'unauthenticated' }
      if (response.status === 403) return { kind: 'forbidden' }
      if (response.status === 409) return { kind: 'conflict', message: detail }
      if (response.status === 422) return { kind: 'validation', message: detail }
      return { kind: 'error', status: response.status, message: detail }
    }

    const data = (await response.json()) as Record<string, unknown>
    return { kind: 'success', request: mapRawItem(data) }
  } catch {
    return { kind: 'network' }
  }
}

export async function reviewAccessRequest(
  requestId: string,
  payload: AccessRequestReviewPayload,
  organizationId?: string,
): Promise<MutateAccessRequestResult> {
  try {
    const tenantId = await resolveTenantId(organizationId)
    if (!tenantId) return { kind: 'unauthenticated' }

    const response = await fetch(
      `${apiBaseUrl}/organizations/${tenantId}/access-requests/${requestId}/review`,
      {
        method: 'POST',
        credentials: 'include',
        headers: {
          'Content-Type': 'application/json',
          Accept: 'application/json',
        },
        body: JSON.stringify(payload),
      },
    )

    if (!response.ok) {
      const err = (await response.json().catch(() => ({}))) as { detail?: string }
      const detail = err.detail || 'Failed to review access request.'
      if (response.status === 401) return { kind: 'unauthenticated' }
      if (response.status === 403) return { kind: 'forbidden' }
      if (response.status === 409) return { kind: 'conflict', message: detail }
      if (response.status === 422) return { kind: 'validation', message: detail }
      return { kind: 'error', status: response.status, message: detail }
    }

    const data = (await response.json()) as Record<string, unknown>
    return { kind: 'success', request: mapRawItem(data) }
  } catch {
    return { kind: 'network' }
  }
}

export async function revokeAccessRequest(
  requestId: string,
  reviewComment?: string | null,
  organizationId?: string,
): Promise<MutateAccessRequestResult> {
  try {
    const tenantId = await resolveTenantId(organizationId)
    if (!tenantId) return { kind: 'unauthenticated' }

    const url = new URL(
      `${apiBaseUrl}/organizations/${tenantId}/access-requests/${requestId}/revoke`,
    )
    if (reviewComment) {
      url.searchParams.set('review_comment', reviewComment)
    }

    const response = await fetch(url.toString(), {
      method: 'POST',
      credentials: 'include',
      headers: {
        Accept: 'application/json',
      },
    })

    if (!response.ok) {
      const err = (await response.json().catch(() => ({}))) as { detail?: string }
      const detail = err.detail || 'Failed to revoke access request.'
      if (response.status === 401) return { kind: 'unauthenticated' }
      if (response.status === 403) return { kind: 'forbidden' }
      if (response.status === 409) return { kind: 'conflict', message: detail }
      if (response.status === 422) return { kind: 'validation', message: detail }
      return { kind: 'error', status: response.status, message: detail }
    }

    const data = (await response.json()) as Record<string, unknown>
    return { kind: 'success', request: mapRawItem(data) }
  } catch {
    return { kind: 'network' }
  }
}
