/**
 * Documents service boundary (Module 7 - Document Core).
 *
 * Connects to live backend document endpoints:
 *   GET    /organizations/{id}/documents                   — list documents
 *   POST   /organizations/{id}/documents                   — upload document
 *   GET    /organizations/{id}/documents/{document_id}     — retrieve document metadata
 *   PATCH  /organizations/{id}/documents/{document_id}     — update document metadata
 *   POST   /organizations/{id}/documents/{document_id}/replace — replace content (new version)
 *   POST   /organizations/{id}/documents/{document_id}/archive — archive document
 *   DELETE /organizations/{id}/documents/{document_id}     — delete document
 *   GET    /organizations/{id}/documents/{document_id}/content — retrieve protected file content
 *
 * Real API persistence respects organization tenancy and RBAC boundaries:
 *   - documents.view required to read / view content
 *   - documents.manage required to upload, update, replace, archive, or delete
 */

import {
  getOrganizations,
  resolveActiveOrganization,
} from '../../features/roles-permissions/rolesPermissionsApi'

export type KnowledgeDocumentStatus =
  | 'active'
  | 'archived'
  | 'approved'
  | 'processing'
  | 'pending'
  | 'rejected'
  | 'draft'
  | 'failed'
  | 'submitted'
  | 'under_review'
  | 'revision_requested'
  | 'published'
  | 'indexed'

export interface ApiDocumentVersion {
  id: string
  document_id: string
  version_number: number
  file_name: string
  file_size_bytes: number
  file_type: string
  mime_type: string
  checksum: string
  approval_status?: string | null
  uploaded_by?: string | null
  uploader_name?: string | null
  is_current?: boolean
  metadata_snapshot?: Record<string, unknown> | null
  created_at: string
}


export interface ApiDocument {
  id: string
  organization_id: string
  collection_id: string
  collection_name?: string | null
  created_by_user_id?: string | null
  created_by_name?: string | null
  name: string
  file_type: string
  description?: string | null
  tags: string[]
  language: string
  status: string
  approval_status?: string | null
  current_version_id?: string | null
  current_version_number: number
  created_at: string
  updated_at: string
  expiry?: string | null
  current_version?: ApiDocumentVersion | null
}

export interface CollectionDocumentSummary {
  id: string
  name: string
  fileType: string
  version: string
  status: KnowledgeDocumentStatus
  uploaderName: string
  updatedAt: string
}

export interface DocumentListEntry {
  document: CollectionDocumentSummary
  collectionId: string
  collectionName: string
  raw?: ApiDocument
}

export interface DocumentCollectionRef {
  id: string
  name: string
}

export type GetDocumentsResult =
  | { kind: 'success'; documents: DocumentListEntry[]; rawDocuments: ApiDocument[]; total?: number }
  | { kind: 'unauthenticated' }
  | { kind: 'forbidden'; status: number; message?: string }
  | { kind: 'error'; status: number; message?: string }
  | { kind: 'network' }

export type GetDocumentResult =
  | { kind: 'success'; document: ApiDocument }
  | { kind: 'not_found'; message?: string }
  | { kind: 'unauthenticated' }
  | { kind: 'forbidden'; status: number; message?: string }
  | { kind: 'error'; status: number; message?: string }
  | { kind: 'network' }

export type GetDocumentVersionsResult =
  | { kind: 'success'; versions: ApiDocumentVersion[]; total: number; current_version_id?: string | null }
  | { kind: 'not_found'; message?: string }
  | { kind: 'unauthenticated' }
  | { kind: 'forbidden'; status: number; message?: string }
  | { kind: 'error'; status: number; message?: string }
  | { kind: 'network' }

export type GetDocumentVersionResult =
  | { kind: 'success'; version: ApiDocumentVersion }
  | { kind: 'not_found'; message?: string }
  | { kind: 'unauthenticated' }
  | { kind: 'forbidden'; status: number; message?: string }
  | { kind: 'error'; status: number; message?: string }
  | { kind: 'network' }

export type RestoreDocumentVersionResult =
  | { kind: 'success'; document: ApiDocument; message: string }
  | { kind: 'not_found'; message: string }
  | { kind: 'unauthenticated' }
  | { kind: 'forbidden'; status: number; message: string }
  | { kind: 'error'; status: number; message: string }
  | { kind: 'network' }


export type UploadDocumentResult =
  | { kind: 'success'; document: ApiDocument; message: string }
  | { kind: 'unauthenticated' }
  | { kind: 'forbidden'; status: number; message: string }
  | { kind: 'validation'; message: string }
  | { kind: 'error'; status: number; message: string }
  | { kind: 'network' }

export type UpdateDocumentResult =
  | { kind: 'success'; document: ApiDocument; message: string }
  | { kind: 'not_found'; message: string }
  | { kind: 'unauthenticated' }
  | { kind: 'forbidden'; status: number; message: string }
  | { kind: 'validation'; message: string }
  | { kind: 'error'; status: number; message: string }
  | { kind: 'network' }

export type ReplaceDocumentResult =
  | { kind: 'success'; document: ApiDocument; message: string }
  | { kind: 'not_found'; message: string }
  | { kind: 'unauthenticated' }
  | { kind: 'forbidden'; status: number; message: string }
  | { kind: 'validation'; message: string }
  | { kind: 'error'; status: number; message: string }
  | { kind: 'network' }

export type ArchiveDocumentResult =
  | { kind: 'success'; message: string; id: string; status: string }
  | { kind: 'not_found'; message: string }
  | { kind: 'unauthenticated' }
  | { kind: 'forbidden'; status: number; message: string }
  | { kind: 'error'; status: number; message: string }
  | { kind: 'network' }

export type DeleteDocumentResult =
  | { kind: 'success'; message: string; id: string }
  | { kind: 'not_found'; message: string }
  | { kind: 'unauthenticated' }
  | { kind: 'forbidden'; status: number; message: string }
  | { kind: 'error'; status: number; message: string }
  | { kind: 'network' }

export type DocumentUploadFormatId = 'pdf' | 'docx' | 'pptx' | 'xlsx' | 'image' | 'txt'

export interface DocumentUploadFormat {
  id: DocumentUploadFormatId
  label: string
  extensions: readonly string[]
}

export const supportedUploadFormats: readonly DocumentUploadFormat[] = [
  { id: 'pdf', label: 'PDF', extensions: ['.pdf'] },
  { id: 'docx', label: 'DOCX', extensions: ['.docx'] },
  { id: 'pptx', label: 'PPTX', extensions: ['.pptx'] },
  { id: 'xlsx', label: 'XLSX / Excel', extensions: ['.xlsx', '.xls'] },
  { id: 'txt', label: 'Text', extensions: ['.txt'] },
  {
    id: 'image',
    label: 'Images',
    extensions: ['.png', '.jpg', '.jpeg', '.gif', '.webp', '.svg'],
  },
]

export const supportedUploadFormatsLabel = supportedUploadFormats
  .map((format) => format.label)
  .join(' · ')

export interface SelectedDocumentFile {
  name: string
  sizeBytes: number
  formatId: DocumentUploadFormatId
  formatLabel: string
}

export type UploadField =
  | 'file'
  | 'collection'
  | 'name'
  | 'description'
  | 'tags'
  | 'language'
  | 'expiry'

export interface UploadValidationIssue {
  field: UploadField
  message: string
}

export interface DocumentUploadDraft {
  file: SelectedDocumentFile | null
  collectionId: string
  name: string
  description: string
  tags: string
  language: string
  expiry: string
}

export const MAX_DESCRIPTION_LENGTH = 2000

export type SubmitDocumentUploadResult =
  | {
      kind: 'simulated'
      receiptId: string
      draft: DocumentUploadDraft
      collectionName: string
      simulatedAt: string
    }
  | {
      kind: 'success'
      receiptId: string
      document: ApiDocument
      collectionName: string
    }
  | { kind: 'unauthenticated' }
  | { kind: 'forbidden'; status: number }
  | { kind: 'error'; status: number; message?: string }
  | { kind: 'network' }

const apiBaseUrl =
  (import.meta.env.VITE_API_BASE_URL as string | undefined)?.replace(/\/+$/, '') ??
  'http://localhost:8000'

function lowerCaseExtension(fileName: string): string {
  const dotIndex = fileName.lastIndexOf('.')
  if (dotIndex < 0 || dotIndex === fileName.length - 1) return ''
  return fileName.slice(dotIndex).toLowerCase()
}

export function resolveUploadFormat(file: File): DocumentUploadFormat | null {
  const extension = lowerCaseExtension(file.name)
  if (!extension) return null
  return (
    supportedUploadFormats.find((format) =>
      format.extensions.includes(extension),
    ) ?? null
  )
}

export function formatFileSize(sizeBytes: number): string {
  if (sizeBytes < 1024) return `${sizeBytes} B`
  const kilobytes = sizeBytes / 1024
  if (kilobytes < 1024) return `${kilobytes.toFixed(1)} KB`
  return `${(kilobytes / 1024).toFixed(1)} MB`
}

export function formatDescription(value: string): string {
  const trimmed = value.trim()
  if (!trimmed) return 'No description'
  return trimmed.length > 120 ? `${trimmed.slice(0, 117)}…` : trimmed
}

export function validateDocumentUploadDraft(
  draft: DocumentUploadDraft,
  knownCollectionIds: readonly string[],
): UploadValidationIssue[] {
  const issues: UploadValidationIssue[] = []

  if (!draft.collectionId) {
    issues.push({
      field: 'collection',
      message: 'Choose the collection this document belongs to.',
    })
  } else if (!knownCollectionIds.includes(draft.collectionId)) {
    issues.push({
      field: 'collection',
      message: 'That collection is not available. Choose another shelf.',
    })
  }

  if (!draft.file) {
    issues.push({
      field: 'file',
      message: `Choose a document to add. Supported formats: ${supportedUploadFormatsLabel}.`,
    })
  }

  return issues
}

export function findIssueForField(
  issues: readonly UploadValidationIssue[],
  field: UploadField,
): string | null {
  return issues.find((issue) => issue.field === field)?.message ?? null
}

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

export function mapApiDocumentToListEntry(doc: ApiDocument): DocumentListEntry {
  return {
    document: {
      id: doc.id,
      name: doc.name,
      fileType: doc.file_type.toUpperCase(),
      version: `Version ${doc.current_version_number}`,
      status: (doc.status === 'archived'
        ? 'archived'
        : doc.approval_status || doc.status) as KnowledgeDocumentStatus,
      uploaderName: doc.created_by_name || 'Organization',
      updatedAt: doc.updated_at,
    },
    collectionId: doc.collection_id,
    collectionName: doc.collection_name || 'Shelf',
    raw: doc,
  }
}

/**
 * Fetch documents from the backend API, mapped into DocumentListEntry items.
 */
export async function getDocuments(
  _collectionDirectory?: readonly DocumentCollectionRef[],
  preferredOrgId?: string,
): Promise<GetDocumentsResult> {
  try {
    const orgId = await resolveTenantId(preferredOrgId)
    if (!orgId) {
      return { kind: 'error', status: 404, message: 'No organization found.' }
    }

    const response = await fetch(`${apiBaseUrl}/organizations/${orgId}/documents`, {
      method: 'GET',
      credentials: 'include',
      headers: { Accept: 'application/json' },
    })

    if (response.ok) {
      const data = (await response.json()) as { documents: ApiDocument[]; total: number }
      const listEntries = data.documents.map(mapApiDocumentToListEntry)
      return {
        kind: 'success',
        documents: listEntries,
        rawDocuments: data.documents,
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
 * Fetch the current user's submitted documents across all lifecycles.
 */
export async function getMySubmissions(
  preferredOrgId?: string,
  limit?: number,
): Promise<GetDocumentsResult> {
  try {
    const orgId = await resolveTenantId(preferredOrgId)
    if (!orgId) {
      return { kind: 'error', status: 404, message: 'No organization found.' }
    }

    const query = limit !== undefined ? `?limit=${limit}` : ''
    const response = await fetch(`${apiBaseUrl}/organizations/${orgId}/documents/submissions/mine${query}`, {
      method: 'GET',
      credentials: 'include',
      headers: { Accept: 'application/json' },
    })

    if (response.ok) {
      const data = (await response.json()) as { documents: ApiDocument[]; total: number }
      const listEntries = data.documents.map(mapApiDocumentToListEntry)
      return {
        kind: 'success',
        documents: listEntries,
        rawDocuments: data.documents,
        total: data.total,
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

export interface GetDocumentsCountResultSuccess {
  kind: 'success'
  total: number
}

export type GetDocumentsCountResult =
  | GetDocumentsCountResultSuccess
  | { kind: 'unauthenticated' }
  | { kind: 'forbidden'; status: number; message: string }
  | { kind: 'error'; status: number; message: string }
  | { kind: 'network' }

/**
 * Fetch only the total active authorized document count without loading full result pages.
 */
export async function getActiveDocumentCount(
  preferredOrgId?: string,
): Promise<GetDocumentsCountResult> {
  try {
    const orgId = await resolveTenantId(preferredOrgId)
    if (!orgId) {
      return { kind: 'error', status: 404, message: 'No organization found.' }
    }

    const response = await fetch(
      `${apiBaseUrl}/organizations/${orgId}/documents?status=active&active_collections_only=true&limit=1`,
      {
        method: 'GET',
        credentials: 'include',
        headers: { Accept: 'application/json' },
      },
    )

    if (response.ok) {
      const data = (await response.json()) as { total: number }
      return {
        kind: 'success',
        total: Number(data.total ?? 0),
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
 * Retrieve document metadata for a single document.
 */
export async function getDocument(
  documentId: string,
  preferredOrgId?: string,
): Promise<GetDocumentResult> {
  try {
    const orgId = await resolveTenantId(preferredOrgId)
    if (!orgId) {
      return { kind: 'error', status: 404, message: 'No organization found.' }
    }

    const response = await fetch(`${apiBaseUrl}/organizations/${orgId}/documents/${documentId}`, {
      method: 'GET',
      credentials: 'include',
      headers: { Accept: 'application/json' },
    })

    if (response.ok) {
      const doc = (await response.json()) as ApiDocument
      return { kind: 'success', document: doc }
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
 * Upload a document using multipart form data.
 */
export async function uploadDocument(
  formData: FormData,
  preferredOrgId?: string,
): Promise<UploadDocumentResult> {
  try {
    const orgId = await resolveTenantId(preferredOrgId)
    if (!orgId) {
      return { kind: 'error', status: 404, message: 'No organization found.' }
    }

    const response = await fetch(`${apiBaseUrl}/organizations/${orgId}/documents`, {
      method: 'POST',
      credentials: 'include',
      body: formData,
    })

    if (response.status === 201) {
      const body = (await response.json()) as { message: string; document: ApiDocument }
      return { kind: 'success', document: body.document, message: body.message }
    }

    if (response.status === 401) return { kind: 'unauthenticated' }
    if (response.status === 403) {
      return { kind: 'forbidden', status: 403, message: await readErrorMessage(response) }
    }
    if (response.status === 400 || response.status === 422) {
      return { kind: 'validation', message: await readErrorMessage(response) }
    }
    return { kind: 'error', status: response.status, message: await readErrorMessage(response) }
  } catch {
    return { kind: 'network' }
  }
}

/**
 * Update editable metadata of an active document.
 */
export async function updateDocumentMetadata(
  documentId: string,
  payload: {
    name?: string
    description?: string | null
    tags?: string[]
    language?: string
    expiry?: string | null
    collection_id?: string | null
  },
  preferredOrgId?: string,
): Promise<UpdateDocumentResult> {
  try {
    const orgId = await resolveTenantId(preferredOrgId)
    if (!orgId) {
      return { kind: 'error', status: 404, message: 'No organization found.' }
    }

    const response = await fetch(`${apiBaseUrl}/organizations/${orgId}/documents/${documentId}`, {
      method: 'PATCH',
      credentials: 'include',
      headers: {
        Accept: 'application/json',
        'Content-Type': 'application/json',
      },
      body: JSON.stringify(payload),
    })

    if (response.ok) {
      const body = (await response.json()) as { message: string; document: ApiDocument }
      return { kind: 'success', document: body.document, message: body.message }
    }

    if (response.status === 401) return { kind: 'unauthenticated' }
    if (response.status === 403) {
      return { kind: 'forbidden', status: 403, message: await readErrorMessage(response) }
    }
    if (response.status === 404) {
      return { kind: 'not_found', message: await readErrorMessage(response) }
    }
    if (response.status === 400 || response.status === 422) {
      return { kind: 'validation', message: await readErrorMessage(response) }
    }
    return { kind: 'error', status: response.status, message: await readErrorMessage(response) }
  } catch {
    return { kind: 'network' }
  }
}

/**
 * Replace content of a document with a new file version.
 */
export async function replaceDocumentContent(
  documentId: string,
  file: File,
  preferredOrgId?: string,
): Promise<ReplaceDocumentResult> {
  try {
    const orgId = await resolveTenantId(preferredOrgId)
    if (!orgId) {
      return { kind: 'error', status: 404, message: 'No organization found.' }
    }

    const formData = new FormData()
    formData.append('file', file)

    const response = await fetch(
      `${apiBaseUrl}/organizations/${orgId}/documents/${documentId}/replace`,
      {
        method: 'POST',
        credentials: 'include',
        body: formData,
      },
    )

    if (response.ok) {
      const body = (await response.json()) as { message: string; document: ApiDocument }
      return { kind: 'success', document: body.document, message: body.message }
    }

    if (response.status === 401) return { kind: 'unauthenticated' }
    if (response.status === 403) {
      return { kind: 'forbidden', status: 403, message: await readErrorMessage(response) }
    }
    if (response.status === 404) {
      return { kind: 'not_found', message: await readErrorMessage(response) }
    }
    if (response.status === 400 || response.status === 422) {
      return { kind: 'validation', message: await readErrorMessage(response) }
    }
    return { kind: 'error', status: response.status, message: await readErrorMessage(response) }
  } catch {
    return { kind: 'network' }
  }
}

/**
 * Archive a document.
 */
export async function archiveDocument(
  documentId: string,
  preferredOrgId?: string,
): Promise<ArchiveDocumentResult> {
  try {
    const orgId = await resolveTenantId(preferredOrgId)
    if (!orgId) {
      return { kind: 'error', status: 404, message: 'No organization found.' }
    }

    const response = await fetch(
      `${apiBaseUrl}/organizations/${orgId}/documents/${documentId}/archive`,
      {
        method: 'POST',
        credentials: 'include',
        headers: { Accept: 'application/json' },
      },
    )

      if (response.ok) {
      const body = (await response.json()) as { message: string; id: string; status: string }
      return { kind: 'success', message: body.message, id: body.id, status: body.status }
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

export type RestoreDocumentResult =
  | { kind: 'success'; message: string; id: string; status: string }
  | { kind: 'not_found'; message: string }
  | { kind: 'unauthenticated' }
  | { kind: 'forbidden'; status: number; message: string }
  | { kind: 'error'; status: number; message: string }
  | { kind: 'network' }

/**
 * Restore an archived document to active status.
 */
export async function restoreDocument(
  documentId: string,
  preferredOrgId?: string,
): Promise<RestoreDocumentResult> {
  try {
    const orgId = await resolveTenantId(preferredOrgId)
    if (!orgId) {
      return { kind: 'error', status: 404, message: 'No organization found.' }
    }

    const response = await fetch(
      `${apiBaseUrl}/organizations/${orgId}/documents/${documentId}/restore`,
      {
        method: 'POST',
        credentials: 'include',
        headers: { Accept: 'application/json' },
      },
    )

    if (response.ok) {
      const body = (await response.json()) as { message: string; id: string; status: string }
      return { kind: 'success', message: body.message, id: body.id, status: body.status }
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
 * Delete a document permanently.
 */
export async function deleteDocument(
  documentId: string,
  preferredOrgId?: string,
): Promise<DeleteDocumentResult> {
  try {
    const orgId = await resolveTenantId(preferredOrgId)
    if (!orgId) {
      return { kind: 'error', status: 404, message: 'No organization found.' }
    }

    const response = await fetch(`${apiBaseUrl}/organizations/${orgId}/documents/${documentId}`, {
      method: 'DELETE',
      credentials: 'include',
      headers: { Accept: 'application/json' },
    })

    if (response.ok) {
      const body = (await response.json()) as { message: string; id: string }
      return { kind: 'success', message: body.message, id: body.id }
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
 * URL for viewing or downloading protected document content.
 */
export function getDocumentContentUrl(
  organizationId: string,
  documentId: string,
  download = false,
): string {
  return `${apiBaseUrl}/organizations/${organizationId}/documents/${documentId}/content${download ? '?download=true' : ''}`
}

/**
 * URL for viewing or downloading a specific historical document version content.
 */
export function getDocumentVersionContentUrl(
  organizationId: string,
  documentId: string,
  versionId: string,
  download = false,
): string {
  return `${apiBaseUrl}/organizations/${organizationId}/documents/${documentId}/versions/${versionId}/content${download ? '?download=true' : ''}`
}

/**
 * List all historical versions for a document.
 */
export async function listDocumentVersions(
  documentId: string,
  preferredOrgId?: string,
  skip = 0,
  limit = 100,
): Promise<GetDocumentVersionsResult> {
  try {
    const orgId = await resolveTenantId(preferredOrgId)
    if (!orgId) {
      return { kind: 'error', status: 404, message: 'No organization found.' }
    }

    const response = await fetch(
      `${apiBaseUrl}/organizations/${orgId}/documents/${documentId}/versions?skip=${skip}&limit=${limit}`,
      {
        credentials: 'include',
        headers: { Accept: 'application/json' },
      },
    )

    if (response.ok) {
      const body = (await response.json()) as {
        versions: ApiDocumentVersion[]
        total: number
        current_version_id?: string | null
      }
      return {
        kind: 'success',
        versions: body.versions,
        total: body.total,
        current_version_id: body.current_version_id,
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
 * Retrieve metadata for a single document version.
 */
export async function getDocumentVersion(
  documentId: string,
  versionId: string,
  preferredOrgId?: string,
): Promise<GetDocumentVersionResult> {
  try {
    const orgId = await resolveTenantId(preferredOrgId)
    if (!orgId) {
      return { kind: 'error', status: 404, message: 'No organization found.' }
    }

    const response = await fetch(
      `${apiBaseUrl}/organizations/${orgId}/documents/${documentId}/versions/${versionId}`,
      {
        credentials: 'include',
        headers: { Accept: 'application/json' },
      },
    )

    if (response.ok) {
      const version = (await response.json()) as ApiDocumentVersion
      return { kind: 'success', version }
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
 * Restore a historical document version as current.
 * Creates an append-only new version derived from the historical content.
 */
export async function restoreDocumentVersion(
  documentId: string,
  versionId: string,
  preferredOrgId?: string,
): Promise<RestoreDocumentVersionResult> {
  try {
    const orgId = await resolveTenantId(preferredOrgId)
    if (!orgId) {
      return { kind: 'error', status: 404, message: 'No organization found.' }
    }

    const response = await fetch(
      `${apiBaseUrl}/organizations/${orgId}/documents/${documentId}/versions/${versionId}/restore`,
      {
        method: 'POST',
        credentials: 'include',
        headers: { Accept: 'application/json' },
      },
    )

    if (response.ok) {
      const body = (await response.json()) as { message: string; document: ApiDocument }
      return { kind: 'success', document: body.document, message: body.message }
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
 * Real submitDocumentUpload function that connects directly to the backend API.
 */
export async function submitDocumentUpload(
  draft: DocumentUploadDraft,
  collectionName: string,
  actualFile?: File | null,
  preferredOrgId?: string,
): Promise<SubmitDocumentUploadResult> {
  if (!actualFile) {
    return {
      kind: 'simulated',
      receiptId: `local-preview-${Date.now().toString(36)}`,
      draft,
      collectionName,
      simulatedAt: new Date().toISOString(),
    }
  }

  const formData = new FormData()
  formData.append('file', actualFile)
  formData.append('collection_id', draft.collectionId)
  if (draft.name && draft.name.trim()) {
    formData.append('name', draft.name.trim())
  }
  if (draft.description && draft.description.trim()) {
    formData.append('description', draft.description.trim())
  }
  if (draft.tags && draft.tags.trim()) {
    formData.append('tags', draft.tags.trim())
  }
  if (draft.language && draft.language.trim()) {
    formData.append('language', draft.language.trim())
  }
  if (draft.expiry && draft.expiry.trim()) {
    formData.append('expiry', draft.expiry.trim())
  }

  const uploadRes = await uploadDocument(formData, preferredOrgId)
  if (uploadRes.kind === 'success') {
    return {
      kind: 'success',
      receiptId: uploadRes.document.id,
      document: uploadRes.document,
      collectionName,
    }
  }

  if (uploadRes.kind === 'unauthenticated') return { kind: 'unauthenticated' }
  if (uploadRes.kind === 'forbidden') {
    return { kind: 'forbidden', status: uploadRes.status }
  }
  if (uploadRes.kind === 'network') return { kind: 'network' }
  return { kind: 'error', status: 400, message: uploadRes.message }
}

/**
 * Re-export buildCollectionDocuments for compatibility.
 */
export function buildCollectionDocuments(_collectionId?: string): CollectionDocumentSummary[] {
  void _collectionId
  return []
}
