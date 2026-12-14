/**
 * Approval Queue service boundary (Module 9 — Document Governance & Approvals).
 *
 * Connects to live backend approval endpoints:
 *   GET    /organizations/{id}/approval-queue               — list approval queue
 *   GET    /organizations/{id}/approval-queue/{document_id} — retrieve approval details
 *   POST   /organizations/{id}/documents/{document_id}/submit  — submit document for review
 *   POST   /organizations/{id}/approval-queue/{document_id}/claim — claim review
 *   POST   /organizations/{id}/approval-queue/{document_id}/decide — approve / reject / request revision
 *   POST   /organizations/{id}/documents/{document_id}/resubmit — resubmit after revision
 *   POST   /organizations/{id}/documents/{document_id}/publish — publish approved version
 *
 * Real API persistence respects organization tenancy and RBAC boundaries:
 *   - documents.review required to view approval queue and claim review
 *   - documents.approve / documents.reject required to decide
 *   - Separation of duties: requester cannot approve own submission
 */

import {
  getOrganizations,
  resolveActiveOrganization,
} from '../roles-permissions/rolesPermissionsApi'
import type { KnowledgeDocumentStatus } from '../../app/documents/documentsApi'

export interface ApprovalHistoryEvent {
  id: string
  action: string
  actorName: string
  occurredAt: string
  comment?: string | null
}

export interface CurrentReviewDetails {
  id: string
  documentId: string
  versionId: string
  status: string
  decision?: string | null
  reviewerId?: string | null
  reviewerName?: string | null
  requesterId: string
  requesterName?: string | null
  submissionComment?: string | null
  decisionComment?: string | null
  submittedAt: string
  decidedAt?: string | null
}

export interface VersionDetails {
  id: string
  versionNumber: number
  fileName: string
  fileSizeBytes: number
  checksum: string
  createdAt: string
}

export interface ApprovalQueueItem {
  documentId: string
  documentName: string
  fileType: string
  version: string
  versionId?: string
  requesterId?: string | null
  uploaderName: string
  collectionId: string
  collectionName: string
  updatedAt: string
  submittedAt: string
  uploadedAt: string
  status: KnowledgeDocumentStatus
  reviewerName: string | null
  approvalHistory: readonly ApprovalHistoryEvent[]
}

export type GetApprovalQueueResult =
  | { kind: 'success'; items: ApprovalQueueItem[]; total: number; generatedAt: string }
  | { kind: 'unauthenticated' }
  | { kind: 'forbidden'; status: number; message?: string }
  | { kind: 'error'; status: number; message?: string }
  | { kind: 'network' }

export type GetApprovalItemResult =
  | {
      kind: 'success'
      item: ApprovalQueueItem
      currentReview?: CurrentReviewDetails | null
      versionDetails?: VersionDetails | null
      generatedAt: string
    }
  | { kind: 'not_found'; message?: string }
  | { kind: 'unauthenticated' }
  | { kind: 'forbidden'; status: number; message?: string }
  | { kind: 'error'; status: number; message?: string }
  | { kind: 'network' }

export type ApprovalMutationResult =
  | {
      kind: 'success'
      message: string
      item: ApprovalQueueItem
      currentReview?: CurrentReviewDetails | null
      versionDetails?: VersionDetails | null
    }
  | { kind: 'unauthenticated'; message: string }
  | { kind: 'forbidden'; status: number; message: string }
  | { kind: 'not_found'; message: string }
  | { kind: 'validation'; status: number; message: string }
  | { kind: 'error'; status: number; message: string }
  | { kind: 'network'; message: string }

const apiBaseUrl =
  (import.meta.env.VITE_API_BASE_URL as string | undefined)?.replace(/\/+$/, '') ??
  'http://localhost:8000'

async function readErrorMessage(response: Response): Promise<string> {
  try {
    const body = (await response.json()) as { detail?: unknown }
    const detail = body.detail
    if (typeof detail === 'string') return detail
    if (Array.isArray(detail)) {
      const messages = detail
        .map((item) =>
          item && typeof item === 'object' && 'msg' in item
            ? String((item as { msg: unknown }).msg)
            : String(item),
        )
        .filter(Boolean)
      if (messages.length > 0) return messages.join(' ')
    }
  } catch {
    // Non-JSON fallback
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

/**
 * Fetch documents currently awaiting review in the approval queue.
 */
export async function getApprovalQueue(
  statusFilter?: string,
  preferredOrgId?: string,
  limit?: number,
): Promise<GetApprovalQueueResult> {
  try {
    const orgId = await resolveTenantId(preferredOrgId)
    if (!orgId) {
      return { kind: 'error', status: 404, message: 'No organization found.' }
    }

    const params = new URLSearchParams()
    if (statusFilter) params.set('status', statusFilter)
    if (limit !== undefined) params.set('limit', String(limit))
    const queryStr = params.toString()
    const query = queryStr ? `?${queryStr}` : ''
    const response = await fetch(`${apiBaseUrl}/organizations/${orgId}/approval-queue${query}`, {
      method: 'GET',
      credentials: 'include',
      headers: { Accept: 'application/json' },
    })

    if (response.ok) {
      const data = (await response.json()) as { items: ApprovalQueueItem[]; total: number }
      return {
        kind: 'success',
        items: data.items,
        total: data.total,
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

/**
 * Retrieve review details for a single document awaiting review.
 */
export async function getApprovalItem(
  documentId: string,
  preferredOrgId?: string,
): Promise<GetApprovalItemResult> {
  try {
    const orgId = await resolveTenantId(preferredOrgId)
    if (!orgId) {
      return { kind: 'error', status: 404, message: 'No organization found.' }
    }

    const response = await fetch(
      `${apiBaseUrl}/organizations/${orgId}/approval-queue/${documentId}`,
      {
        method: 'GET',
        credentials: 'include',
        headers: { Accept: 'application/json' },
      },
    )

    if (response.ok) {
      const data = (await response.json()) as {
        item: ApprovalQueueItem
        currentReview?: CurrentReviewDetails | null
        versionDetails?: VersionDetails | null
      }
      return {
        kind: 'success',
        item: data.item,
        currentReview: data.currentReview,
        versionDetails: data.versionDetails,
        generatedAt: new Date().toISOString(),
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

/**
 * Submit a draft or revision-requested document for governance review.
 */
export async function submitDocumentForReview(
  documentId: string,
  comment?: string,
  versionId?: string,
  preferredOrgId?: string,
): Promise<ApprovalMutationResult> {
  try {
    const orgId = await resolveTenantId(preferredOrgId)
    if (!orgId) {
      return { kind: 'error', status: 404, message: 'No organization found.' }
    }

    const response = await fetch(
      `${apiBaseUrl}/organizations/${orgId}/documents/${documentId}/submit`,
      {
        method: 'POST',
        credentials: 'include',
        headers: {
          Accept: 'application/json',
          'Content-Type': 'application/json',
        },
        body: JSON.stringify({
          comment: comment?.trim() || null,
          version_id: versionId || null,
        }),
      },
    )

    if (response.status === 201 || response.ok) {
      const data = (await response.json()) as {
        item: ApprovalQueueItem
        currentReview?: CurrentReviewDetails | null
        versionDetails?: VersionDetails | null
      }
      return {
        kind: 'success',
        message: 'Document submitted for governance review.',
        item: data.item,
        currentReview: data.currentReview,
        versionDetails: data.versionDetails,
      }
    }

    if (response.status === 401) return { kind: 'unauthenticated', message: 'Authentication required. Please sign in.' }
    if (response.status === 403) {
      return { kind: 'forbidden', status: 403, message: await readErrorMessage(response) }
    }
    if (response.status === 404) {
      return { kind: 'not_found', message: await readErrorMessage(response) }
    }
    if (response.status === 400 || response.status === 422) {
      return { kind: 'validation', status: response.status, message: await readErrorMessage(response) }
    }
    return { kind: 'error', status: response.status, message: await readErrorMessage(response) }
  } catch {
    return { kind: 'network', message: 'Network connection failed. Please check your connection.' }
  }
}

/**
 * Claim an unassigned document review in the approval queue.
 */
export async function claimApprovalReview(
  documentId: string,
  preferredOrgId?: string,
): Promise<ApprovalMutationResult> {
  try {
    const orgId = await resolveTenantId(preferredOrgId)
    if (!orgId) {
      return { kind: 'error', status: 404, message: 'No organization found.' }
    }

    const response = await fetch(
      `${apiBaseUrl}/organizations/${orgId}/approval-queue/${documentId}/claim`,
      {
        method: 'POST',
        credentials: 'include',
        headers: { Accept: 'application/json' },
      },
    )

    if (response.ok) {
      const data = (await response.json()) as {
        item: ApprovalQueueItem
        currentReview?: CurrentReviewDetails | null
        versionDetails?: VersionDetails | null
      }
      return {
        kind: 'success',
        message: 'Review assigned to you.',
        item: data.item,
        currentReview: data.currentReview,
        versionDetails: data.versionDetails,
      }
    }

    if (response.status === 401) return { kind: 'unauthenticated', message: 'Authentication required. Please sign in.' }
    if (response.status === 403) {
      return { kind: 'forbidden', status: 403, message: await readErrorMessage(response) }
    }
    if (response.status === 404) {
      return { kind: 'not_found', message: await readErrorMessage(response) }
    }
    if (response.status === 400 || response.status === 422) {
      return { kind: 'validation', status: response.status, message: await readErrorMessage(response) }
    }
    return { kind: 'error', status: response.status, message: await readErrorMessage(response) }
  } catch {
    return { kind: 'network', message: 'Network connection failed. Please check your connection.' }
  }
}

/**
 * Record a review decision (approve, reject, or request revision).
 */
export async function submitReviewDecision(
  documentId: string,
  action: 'approve' | 'reject' | 'request_revision',
  comment?: string,
  preferredOrgId?: string,
): Promise<ApprovalMutationResult> {
  try {
    const orgId = await resolveTenantId(preferredOrgId)
    if (!orgId) {
      return { kind: 'error', status: 404, message: 'No organization found.' }
    }

    const response = await fetch(
      `${apiBaseUrl}/organizations/${orgId}/approval-queue/${documentId}/decide`,
      {
        method: 'POST',
        credentials: 'include',
        headers: {
          Accept: 'application/json',
          'Content-Type': 'application/json',
        },
        body: JSON.stringify({
          action,
          comment: comment?.trim() || null,
        }),
      },
    )

    if (response.ok) {
      const data = (await response.json()) as {
        item: ApprovalQueueItem
        currentReview?: CurrentReviewDetails | null
        versionDetails?: VersionDetails | null
      }
      const labels: Record<string, string> = {
        approve: 'Document approved successfully.',
        reject: 'Document rejected.',
        request_revision: 'Revision requested from uploader.',
      }
      return {
        kind: 'success',
        message: labels[action] || 'Review decision recorded.',
        item: data.item,
        currentReview: data.currentReview,
        versionDetails: data.versionDetails,
      }
    }

    if (response.status === 401) return { kind: 'unauthenticated', message: 'Authentication required. Please sign in.' }
    if (response.status === 403) {
      return { kind: 'forbidden', status: 403, message: await readErrorMessage(response) }
    }
    if (response.status === 404) {
      return { kind: 'not_found', message: await readErrorMessage(response) }
    }
    if (response.status === 400 || response.status === 422) {
      return { kind: 'validation', status: response.status, message: await readErrorMessage(response) }
    }
    return { kind: 'error', status: response.status, message: await readErrorMessage(response) }
  } catch {
    return { kind: 'network', message: 'Network connection failed. Please check your connection.' }
  }
}

/**
 * Resubmit a revision-requested document for review.
 */
export async function resubmitDocumentForReview(
  documentId: string,
  comment?: string,
  preferredOrgId?: string,
): Promise<ApprovalMutationResult> {
  try {
    const orgId = await resolveTenantId(preferredOrgId)
    if (!orgId) {
      return { kind: 'error', status: 404, message: 'No organization found.' }
    }

    const response = await fetch(
      `${apiBaseUrl}/organizations/${orgId}/documents/${documentId}/resubmit`,
      {
        method: 'POST',
        credentials: 'include',
        headers: {
          Accept: 'application/json',
          'Content-Type': 'application/json',
        },
        body: JSON.stringify({
          comment: comment?.trim() || null,
        }),
      },
    )

    if (response.ok) {
      const data = (await response.json()) as {
        item: ApprovalQueueItem
        currentReview?: CurrentReviewDetails | null
        versionDetails?: VersionDetails | null
      }
      return {
        kind: 'success',
        message: 'Document resubmitted for governance review.',
        item: data.item,
        currentReview: data.currentReview,
        versionDetails: data.versionDetails,
      }
    }

    if (response.status === 401) return { kind: 'unauthenticated', message: 'Authentication required. Please sign in.' }
    if (response.status === 403) {
      return { kind: 'forbidden', status: 403, message: await readErrorMessage(response) }
    }
    if (response.status === 404) {
      return { kind: 'not_found', message: await readErrorMessage(response) }
    }
    if (response.status === 400 || response.status === 422) {
      return { kind: 'validation', status: response.status, message: await readErrorMessage(response) }
    }
    return { kind: 'error', status: response.status, message: await readErrorMessage(response) }
  } catch {
    return { kind: 'network', message: 'Network connection failed. Please check your connection.' }
  }
}

/**
 * Publish an approved document version.
 */
export async function publishDocumentVersion(
  documentId: string,
  versionId?: string,
  preferredOrgId?: string,
): Promise<ApprovalMutationResult> {
  try {
    const orgId = await resolveTenantId(preferredOrgId)
    if (!orgId) {
      return { kind: 'error', status: 404, message: 'No organization found.' }
    }

    const response = await fetch(
      `${apiBaseUrl}/organizations/${orgId}/documents/${documentId}/publish`,
      {
        method: 'POST',
        credentials: 'include',
        headers: {
          Accept: 'application/json',
          'Content-Type': 'application/json',
        },
        body: JSON.stringify({
          version_id: versionId || null,
        }),
      },
    )

    if (response.ok) {
      const data = (await response.json()) as {
        item: ApprovalQueueItem
        currentReview?: CurrentReviewDetails | null
        versionDetails?: VersionDetails | null
      }
      return {
        kind: 'success',
        message: 'Document version published successfully.',
        item: data.item,
        currentReview: data.currentReview,
        versionDetails: data.versionDetails,
      }
    }

    if (response.status === 401) return { kind: 'unauthenticated', message: 'Authentication required. Please sign in.' }
    if (response.status === 403) {
      return { kind: 'forbidden', status: 403, message: await readErrorMessage(response) }
    }
    if (response.status === 404) {
      return { kind: 'not_found', message: await readErrorMessage(response) }
    }
    if (response.status === 400 || response.status === 422) {
      return { kind: 'validation', status: response.status, message: await readErrorMessage(response) }
    }
    return { kind: 'error', status: response.status, message: await readErrorMessage(response) }
  } catch {
    return { kind: 'network', message: 'Network connection failed. Please check your connection.' }
  }
}
