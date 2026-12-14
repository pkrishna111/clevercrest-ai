/**
 * Search service boundary.
 *
 * Connects to the live backend search endpoint:
 *   GET /organizations/{id}/search?q=...&type=... — search organizational resources
 *
 * Respects organizational tenancy and permission-filtered access.
 */

import {
  getOrganizations,
  resolveActiveOrganization,
} from '../roles-permissions/rolesPermissionsApi'

export type SearchResourceType = 'document' | 'collection' | 'user' | 'role'

export type SearchResourceFilter = 'all' | SearchResourceType

export interface SearchFilterOption {
  value: SearchResourceFilter
  label: string
}

export const SEARCH_FILTER_OPTIONS: readonly SearchFilterOption[] = [
  { value: 'all', label: 'All' },
  { value: 'document', label: 'Documents' },
  { value: 'collection', label: 'Collections' },
  { value: 'user', label: 'Users' },
  { value: 'role', label: 'Roles' },
]

const RESOURCE_TYPE_LABELS: Record<SearchResourceType, string> = {
  document: 'Document',
  collection: 'Collection',
  user: 'User',
  role: 'Role',
}

export function searchResourceTypeLabel(type: SearchResourceType): string {
  return RESOURCE_TYPE_LABELS[type] ?? 'Resource'
}

export function searchFilterLabel(filter: SearchResourceFilter): string {
  return (
    SEARCH_FILTER_OPTIONS.find((option) => option.value === filter)?.label ?? 'All'
  )
}

export interface SearchResult {
  id: string
  resourceType: SearchResourceType
  name: string
  context: string
  metadata: string | null
}

export type SearchResultResponse =
  | { kind: 'success'; results: SearchResult[]; total: number }
  | { kind: 'unauthenticated' }
  | { kind: 'forbidden' }
  | { kind: 'error'; status: number }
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

/**
 * Perform authorized search across organizational resources.
 */
export async function searchOrganization(
  query: string,
  filter: SearchResourceFilter,
  organizationId?: string,
): Promise<SearchResultResponse> {
  try {
    const tenantId = await resolveTenantId(organizationId)
    if (!tenantId) {
      return { kind: 'unauthenticated' }
    }

    const params = new URLSearchParams()
    if (query.trim()) {
      params.set('q', query.trim())
    }
    if (filter !== 'all') {
      params.set('type', filter)
    }
    params.set('limit', '50')

    const response = await fetch(
      `${apiBaseUrl}/organizations/${tenantId}/search?${params.toString()}`,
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
      query: string
      results: Array<{
        id: string
        resource_type: string
        name: string
        context: string
        metadata: string | null
      }>
      total: number
    }

    const results: SearchResult[] = (data.results || []).map((item) => ({
      id: item.id,
      resourceType: (['document', 'collection', 'user', 'role'].includes(
        item.resource_type,
      )
        ? item.resource_type
        : 'document') as SearchResourceType,
      name: item.name,
      context: item.context,
      metadata: item.metadata,
    }))

    return {
      kind: 'success',
      results,
      total: data.total,
    }
  } catch {
    return { kind: 'network' }
  }
}
