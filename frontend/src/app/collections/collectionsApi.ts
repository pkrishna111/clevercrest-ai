/**
 * Collections service boundary.
 *
 * This module connects to the live backend collections endpoints:
 *   GET    /organizations/{id}/collections                    — list collections
 *   POST   /organizations/{id}/collections                    — create collection
 *   GET    /organizations/{id}/collections/{collection_id}    — retrieve collection
 *   PATCH  /organizations/{id}/collections/{collection_id}    — update collection
 *   DELETE /organizations/{id}/collections/{collection_id}    — delete collection
 *
 * Real API persistence respects organization tenancy and RBAC boundaries:
 *   - collections.view required to read
 *   - collections.manage required to create, update, or delete
 */

import {
  getOrganizations,
  resolveActiveOrganization,
} from '../../features/roles-permissions/rolesPermissionsApi'
import {
  buildCollectionDocuments,
  type CollectionDocumentSummary,
  type KnowledgeDocumentStatus,
} from '../documents/documentsApi'

export type { CollectionDocumentSummary, KnowledgeDocumentStatus }

export type CollectionKnowledgeStatus = 'approved' | 'processing' | 'pending'
export type CollectionMarkVariant = 'planes' | 'crest' | 'grid' | 'layers'
export type CollectionStatus = 'active' | 'archived'
export type CollectionVisibility = 'private' | 'internal' | 'public'

export interface CollectionOwner {
  id: string
  email: string
  first_name: string
  last_name: string | null
}

export interface CollectionDepartment {
  id: string
  name: string
}

export interface BackendCollectionResponse {
  id: string
  organization_id: string
  name: string
  description: string | null
  owner_id: string
  owner: CollectionOwner
  department_id: string | null
  department: CollectionDepartment | null
  tags: string[]
  status: CollectionStatus
  visibility: CollectionVisibility
  created_at: string
  updated_at: string
  document_count: number
  approved_document_count?: number
  pending_approval_document_count?: number
}

export interface CollectionSummary {
  id: string
  organization_id: string
  name: string
  description: string
  owner_id: string
  owner: CollectionOwner
  department_id: string | null
  department: CollectionDepartment | null
  tags: string[]
  status: CollectionStatus
  visibility: CollectionVisibility
  mark: CollectionMarkVariant
  /** Group or steward responsible for the shelf's content. */
  stewardGroup: string
  documentCount: number
  approvedCount: number
  awaitingApprovalCount: number
  processingCount: number
  knowledgeStatus: CollectionKnowledgeStatus | null
  createdAt: string
  updatedAt: string
}

export interface CollectionDetail {
  collection: CollectionSummary
  documents: CollectionDocumentSummary[]
  generatedAt: string
}

export interface CollectionCreateInput {
  name: string
  description?: string | null
  owner_id?: string | null
  department_id?: string | null
  tags?: string[]
  status?: CollectionStatus
  visibility?: CollectionVisibility
}

export interface CollectionUpdateInput {
  name?: string
  description?: string | null
  owner_id?: string | null
  department_id?: string | null
  tags?: string[]
  status?: CollectionStatus
  visibility?: CollectionVisibility
}

export type GetCollectionsResult =
  | { kind: 'success'; collections: CollectionSummary[]; generatedAt: string }
  | { kind: 'unauthenticated' }
  | { kind: 'forbidden'; status: number; message?: string }
  | { kind: 'error'; status: number; message?: string }
  | { kind: 'network' }

export type GetCollectionDetailResult =
  | { kind: 'success'; detail: CollectionDetail }
  | { kind: 'not_found'; message?: string }
  | { kind: 'unauthenticated' }
  | { kind: 'forbidden'; status: number; message?: string }
  | { kind: 'error'; status: number; message?: string }
  | { kind: 'network' }

export type CollectionMutationResult =
  | { kind: 'success'; message: string; collection: CollectionSummary }
  | { kind: 'unauthenticated' }
  | { kind: 'forbidden'; status: number; message: string }
  | { kind: 'not_found'; message: string }
  | { kind: 'conflict'; message: string }
  | { kind: 'validation'; message: string }
  | { kind: 'error'; status: number; message: string }
  | { kind: 'network' }

export type CollectionDeleteResult =
  | { kind: 'success' }
  | { kind: 'unauthenticated' }
  | { kind: 'forbidden'; status: number; message: string }
  | { kind: 'not_found'; message: string }
  | { kind: 'error'; status: number; message: string }
  | { kind: 'network' }

const apiBaseUrl =
  (import.meta.env.VITE_API_BASE_URL as string | undefined)?.replace(/\/+$/, '') ??
  'http://localhost:8000'

function getMarkForCollection(id: string): CollectionMarkVariant {
  const variants: CollectionMarkVariant[] = ['planes', 'crest', 'grid', 'layers']
  let hash = 0
  for (let i = 0; i < id.length; i++) {
    hash = (hash << 5) - hash + id.charCodeAt(i)
    hash |= 0
  }
  return variants[Math.abs(hash) % variants.length]
}

function deriveKnowledgeStatus(input: {
  documentCount: number
  awaitingApprovalCount: number
  processingCount: number
}): CollectionKnowledgeStatus | null {
  if (input.documentCount === 0) return null
  if (input.awaitingApprovalCount > 0) return 'pending'
  if (input.processingCount > 0) return 'processing'
  return 'approved'
}

export function mapToCollectionSummary(raw: BackendCollectionResponse): CollectionSummary {
  const steward =
    raw.department?.name ??
    (raw.owner ? `${raw.owner.first_name} ${raw.owner.last_name || ''}`.trim() : 'Organization')

  const documentCount = raw.document_count || 0
  const approvedCount = raw.approved_document_count ?? (raw.document_count || 0)
  const awaitingApprovalCount = raw.pending_approval_document_count ?? 0
  const processingCount = 0

  return {
    id: raw.id,
    organization_id: raw.organization_id,
    name: raw.name,
    description: raw.description ?? '',
    owner_id: raw.owner_id,
    owner: raw.owner,
    department_id: raw.department_id,
    department: raw.department,
    tags: raw.tags || [],
    status: raw.status,
    visibility: raw.visibility,
    mark: getMarkForCollection(raw.id),
    stewardGroup: steward,
    documentCount,
    approvedCount,
    awaitingApprovalCount,
    processingCount,
    knowledgeStatus: deriveKnowledgeStatus({
      documentCount,
      awaitingApprovalCount,
      processingCount,
    }),
    createdAt: raw.created_at,
    updatedAt: raw.updated_at,
  }
}

async function readErrorMessage(response: Response): Promise<string> {
  try {
    const body = (await response.json()) as { detail?: unknown }
    const detail = body.detail
    if (typeof detail === 'string') return detail
    if (Array.isArray(detail)) {
      const messages = detail
        .map((item) => (item && typeof item === 'object' && 'msg' in item ? String((item as { msg: unknown }).msg) : String(item)))
        .filter(Boolean)
      if (messages.length > 0) return messages.join(' ')
    }
  } catch {
    // Non-JSON error body fallback
  }
  return response.statusText || `Request failed with status ${response.status}.`
}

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

export async function getCollections(organizationId?: string): Promise<GetCollectionsResult> {
  try {
    const orgId = await resolveTenantId(organizationId)
    if (!orgId) {
      return { kind: 'error', status: 404, message: 'No organization found.' }
    }

    const response = await fetch(`${apiBaseUrl}/organizations/${orgId}/collections`, {
      method: 'GET',
      credentials: 'include',
      headers: { Accept: 'application/json' },
    })

    if (response.ok) {
      const data = (await response.json()) as { collections: BackendCollectionResponse[] }
      const summaries = data.collections.map(mapToCollectionSummary)
      return {
        kind: 'success',
        collections: summaries,
        generatedAt: new Date().toISOString(),
      }
    }

    if (response.status === 401) return { kind: 'unauthenticated' }
    if (response.status === 403) {
      return { kind: 'forbidden', status: 403, message: await readErrorMessage(response) }
    }

    return { kind: 'error', status: response.status, message: await readErrorMessage(response) }
  } catch {
    return { kind: 'network' }
  }
}

export async function getCollectionDetail(
  collectionId: string,
  organizationId?: string,
): Promise<GetCollectionDetailResult> {
  try {
    const orgId = await resolveTenantId(organizationId)
    if (!orgId) {
      return { kind: 'not_found', message: 'No organization found.' }
    }

    const response = await fetch(
      `${apiBaseUrl}/organizations/${orgId}/collections/${collectionId}`,
      {
        method: 'GET',
        credentials: 'include',
        headers: { Accept: 'application/json' },
      },
    )

    if (response.ok) {
      const raw = (await response.json()) as BackendCollectionResponse
      const collection = mapToCollectionSummary(raw)

      let collectionDocs: CollectionDocumentSummary[] = []
      try {
        const docsResponse = await fetch(
          `${apiBaseUrl}/organizations/${orgId}/documents?collection_id=${collectionId}`,
          {
            method: 'GET',
            credentials: 'include',
            headers: { Accept: 'application/json' },
          },
        )
        if (docsResponse.ok) {
          const docsData = (await docsResponse.json()) as {
            documents: Array<{
              id: string
              name: string
              file_type: string
              current_version_number: number
              status: string
              created_by_name?: string | null
              updated_at: string
            }>
          }
          collectionDocs = docsData.documents.map((doc) => ({
            id: doc.id,
            name: doc.name,
            fileType: doc.file_type.toUpperCase(),
            version: `Version ${doc.current_version_number}`,
            status: doc.status as KnowledgeDocumentStatus,
            uploaderName: doc.created_by_name || 'Organization',
            updatedAt: doc.updated_at,
          }))
        }
      } catch {
        collectionDocs = buildCollectionDocuments(collectionId)
      }

      return {
        kind: 'success',
        detail: {
          collection,
          documents: collectionDocs,
          generatedAt: new Date().toISOString(),
        },
      }
    }

    if (response.status === 401) return { kind: 'unauthenticated' }
    if (response.status === 403) {
      return { kind: 'forbidden', status: 403, message: await readErrorMessage(response) }
    }
    if (response.status === 404) {
      return { kind: 'not_found', message: await readErrorMessage(response) }
    }

    return { kind: 'error', status: response.status, message: await readErrorMessage(response) }
  } catch {
    return { kind: 'network' }
  }
}

export async function createCollection(
  organizationId: string,
  input: CollectionCreateInput,
): Promise<CollectionMutationResult> {
  try {
    const response = await fetch(`${apiBaseUrl}/organizations/${organizationId}/collections`, {
      method: 'POST',
      credentials: 'include',
      headers: {
        Accept: 'application/json',
        'Content-Type': 'application/json',
      },
      body: JSON.stringify(input),
    })

    if (response.status === 201) {
      const body = (await response.json()) as { message: string; collection: BackendCollectionResponse }
      return {
        kind: 'success',
        message: body.message,
        collection: mapToCollectionSummary(body.collection),
      }
    }

    if (response.status === 401) return { kind: 'unauthenticated' }
    if (response.status === 403) {
      return { kind: 'forbidden', status: 403, message: await readErrorMessage(response) }
    }
    if (response.status === 404) {
      return { kind: 'not_found', message: await readErrorMessage(response) }
    }
    if (response.status === 409) {
      return { kind: 'conflict', message: await readErrorMessage(response) }
    }
    if (response.status === 422) {
      return { kind: 'validation', message: await readErrorMessage(response) }
    }

    return { kind: 'error', status: response.status, message: await readErrorMessage(response) }
  } catch {
    return { kind: 'network' }
  }
}

export async function updateCollection(
  organizationId: string,
  collectionId: string,
  input: CollectionUpdateInput,
): Promise<CollectionMutationResult> {
  try {
    const response = await fetch(
      `${apiBaseUrl}/organizations/${organizationId}/collections/${collectionId}`,
      {
        method: 'PATCH',
        credentials: 'include',
        headers: {
          Accept: 'application/json',
          'Content-Type': 'application/json',
        },
        body: JSON.stringify(input),
      },
    )

    if (response.ok) {
      const body = (await response.json()) as { message: string; collection: BackendCollectionResponse }
      return {
        kind: 'success',
        message: body.message,
        collection: mapToCollectionSummary(body.collection),
      }
    }

    if (response.status === 401) return { kind: 'unauthenticated' }
    if (response.status === 403) {
      return { kind: 'forbidden', status: 403, message: await readErrorMessage(response) }
    }
    if (response.status === 404) {
      return { kind: 'not_found', message: await readErrorMessage(response) }
    }
    if (response.status === 409) {
      return { kind: 'conflict', message: await readErrorMessage(response) }
    }
    if (response.status === 422) {
      return { kind: 'validation', message: await readErrorMessage(response) }
    }

    return { kind: 'error', status: response.status, message: await readErrorMessage(response) }
  } catch {
    return { kind: 'network' }
  }
}

export async function deleteCollection(
  organizationId: string,
  collectionId: string,
): Promise<CollectionDeleteResult> {
  try {
    const response = await fetch(
      `${apiBaseUrl}/organizations/${organizationId}/collections/${collectionId}`,
      {
        method: 'DELETE',
        credentials: 'include',
        headers: { Accept: 'application/json' },
      },
    )

    if (response.status === 204) {
      return { kind: 'success' }
    }

    if (response.status === 401) return { kind: 'unauthenticated' }
    if (response.status === 403) {
      return { kind: 'forbidden', status: 403, message: await readErrorMessage(response) }
    }
    if (response.status === 404) {
      return { kind: 'not_found', message: await readErrorMessage(response) }
    }

    return { kind: 'error', status: response.status, message: await readErrorMessage(response) }
  } catch {
    return { kind: 'network' }
  }
}


export interface CollectionShare {
  id: string
  organization_id: string
  collection_id: string
  department_id: string
  department_name?: string
  created_at: string
}

export type ListCollectionSharesResult =
  | { kind: 'success'; shares: CollectionShare[] }
  | { kind: 'unauthenticated' }
  | { kind: 'forbidden' }
  | { kind: 'error'; status: number; message?: string }
  | { kind: 'network' }

export type MutateCollectionShareResult =
  | { kind: 'success'; share?: CollectionShare }
  | { kind: 'unauthenticated' }
  | { kind: 'forbidden' }
  | { kind: 'conflict'; message: string }
  | { kind: 'error'; status: number; message?: string }
  | { kind: 'network' }

export async function listCollectionShares(
  collectionId: string,
  organizationId?: string,
): Promise<ListCollectionSharesResult> {
  try {
    const tenantId = await resolveTenantId(organizationId)
    if (!tenantId) return { kind: 'unauthenticated' }

    const response = await fetch(
      `${apiBaseUrl}/organizations/${tenantId}/collections/${collectionId}/shares`,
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

    const data = (await response.json()) as { shares: CollectionShare[] }
    return { kind: 'success', shares: data.shares || [] }
  } catch {
    return { kind: 'network' }
  }
}

export async function shareCollectionWithDepartment(
  collectionId: string,
  departmentId: string,
  organizationId?: string,
): Promise<MutateCollectionShareResult> {
  try {
    const tenantId = await resolveTenantId(organizationId)
    if (!tenantId) return { kind: 'unauthenticated' }

    const response = await fetch(
      `${apiBaseUrl}/organizations/${tenantId}/collections/${collectionId}/shares`,
      {
        method: 'POST',
        credentials: 'include',
        headers: {
          'Content-Type': 'application/json',
          Accept: 'application/json',
        },
        body: JSON.stringify({ department_id: departmentId }),
      },
    )

    if (!response.ok) {
      const err = (await response.json().catch(() => ({}))) as { detail?: string }
      const detail = err.detail || 'Failed to share collection.'
      if (response.status === 401) return { kind: 'unauthenticated' }
      if (response.status === 403) return { kind: 'forbidden' }
      if (response.status === 409) return { kind: 'conflict', message: detail }
      return { kind: 'error', status: response.status, message: detail }
    }

    const data = (await response.json()) as CollectionShare
    return { kind: 'success', share: data }
  } catch {
    return { kind: 'network' }
  }
}

export async function revokeCollectionShare(
  collectionId: string,
  departmentId: string,
  organizationId?: string,
): Promise<MutateCollectionShareResult> {
  try {
    const tenantId = await resolveTenantId(organizationId)
    if (!tenantId) return { kind: 'unauthenticated' }

    const response = await fetch(
      `${apiBaseUrl}/organizations/${tenantId}/collections/${collectionId}/shares/${departmentId}`,
      {
        method: 'DELETE',
        credentials: 'include',
        headers: { Accept: 'application/json' },
      },
    )

    if (!response.ok) {
      const err = (await response.json().catch(() => ({}))) as { detail?: string }
      const detail = err.detail || 'Failed to revoke collection share.'
      if (response.status === 401) return { kind: 'unauthenticated' }
      if (response.status === 403) return { kind: 'forbidden' }
      return { kind: 'error', status: response.status, message: detail }
    }

    return { kind: 'success' }
  } catch {
    return { kind: 'network' }
  }
}
