/**
 * Processing Jobs API client (Module 10 — Document Processing Jobs).
 *
 * Connects to live backend endpoints:
 *   GET   /organizations/{id}/processing-jobs             — list processing jobs & metrics
 *   GET   /organizations/{id}/processing-jobs/{job_id}    — get job details & attempt history
 *   POST  /organizations/{id}/processing-jobs/{job_id}/retry — retry failed job
 *
 * Real multi-tenant authorization:
 *   - documents.view required to view processing jobs
 *   - documents.manage or document creator with documents.upload required to retry
 *   - jobs are bound strictly to exact DocumentVersion and organization boundary
 */

import {
  getOrganizations,
  resolveActiveOrganization,
} from '../roles-permissions/rolesPermissionsApi'

export type ProcessingStageId =
  | 'upload'
  | 'extract'
  | 'chunk'
  | 'embed'
  | 'index'
  | 'ready'

export type ProcessingStageState = 'completed' | 'current' | 'upcoming' | 'failed'

export type ProcessingJobStatus =
  | 'pending'
  | 'processing'
  | 'ocr'
  | 'chunking'
  | 'embedding'
  | 'completed'
  | 'failed'
  | 'retry'

export const runningJobStatuses: readonly ProcessingJobStatus[] = [
  'processing',
  'ocr',
  'chunking',
  'embedding',
]

export interface ProcessingStageDefinition {
  id: ProcessingStageId
  label: string
}

export const PROCESSING_STAGES: readonly ProcessingStageDefinition[] = [
  { id: 'upload', label: 'Upload' },
  { id: 'extract', label: 'Extract' },
  { id: 'chunk', label: 'Chunk' },
  { id: 'embed', label: 'Embed' },
  { id: 'index', label: 'Index' },
  { id: 'ready', label: 'Knowledge Ready' },
]

export function processingStageLabel(id: ProcessingStageId): string {
  return PROCESSING_STAGES.find((stage) => stage.id === id)?.label ?? 'Not started'
}

export interface ProcessingStage {
  id: ProcessingStageId
  label: string
  state: ProcessingStageState
}

export interface ProcessingJobAttempt {
  attempt: number
  failed_at?: string
  failedAt?: string
  stage?: string
  error_code?: string | null
  errorCode?: string | null
  error_message?: string | null
  errorMessage?: string | null
}

export interface ProcessingJob {
  id: string
  documentId: string
  documentName: string
  fileType: string
  version: string
  versionId: string
  collectionId: string | null
  collectionName: string
  status: ProcessingJobStatus
  currentStage: string
  activeStage: ProcessingStage | null
  startedAt: string | null
  updatedAt: string
  createdAt: string
  completedAt: string | null
  retryCount: number
  errorMessage: string | null
  stages: readonly ProcessingStage[]
  isOwner?: boolean
  canExecute?: boolean
  canRetry?: boolean
}

export interface ProcessingJobDetail extends ProcessingJob {
  attemptHistory: ProcessingJobAttempt[]
  uploaderName?: string | null
  isOwner: boolean
  canExecute?: boolean
  canRetry: boolean
}

export type GetProcessingJobsResult =
  | {
      kind: 'success'
      jobs: ProcessingJob[]
      total: number
      queuedCount: number
      runningCount: number
      completedCount: number
      failedCount: number
      generatedAt: string
    }
  | { kind: 'unauthenticated'; message: string }
  | { kind: 'forbidden'; status: number; message: string }
  | { kind: 'error'; status: number; message: string }
  | { kind: 'network'; message: string }

export type GetProcessingJobDetailResult =
  | { kind: 'success'; job: ProcessingJobDetail }
  | { kind: 'unauthenticated'; message: string }
  | { kind: 'forbidden'; status: number; message: string }
  | { kind: 'not_found'; message: string }
  | { kind: 'error'; status: number; message: string }
  | { kind: 'network'; message: string }

export type RetryProcessingJobResult =
  | { kind: 'success'; message: string; job: ProcessingJob }
  | { kind: 'unauthenticated'; message: string }
  | { kind: 'forbidden'; status: number; message: string }
  | { kind: 'bad_request'; message: string }
  | { kind: 'error'; status: number; message: string }
  | { kind: 'network'; message: string }

export interface DocumentChunk {
  id: string
  organizationId: string
  documentId: string
  documentVersionId: string
  collectionId: string | null
  chunkIndex: number
  content: string
  charCount: number
  tokenCount: number
  provenance: Record<string, unknown>
  metadataSnapshot: Record<string, unknown>
  checksum: string
  createdAt: string
}

export interface DocumentChunkList {
  chunks: DocumentChunk[]
  total: number
  documentId: string
  versionId: string
  versionNumber?: number | null
  generatedAt: string
}

export type GetChunksResult =
  | { kind: 'success'; data: DocumentChunkList }
  | { kind: 'unauthenticated'; message: string }
  | { kind: 'forbidden'; status: number; message: string }
  | { kind: 'not_found'; message: string }
  | { kind: 'error'; status: number; message: string }
  | { kind: 'network'; message: string }

export type ExecuteProcessingJobResult =
  | { kind: 'success'; message: string; job: ProcessingJob }
  | { kind: 'unauthenticated'; message: string }
  | { kind: 'forbidden'; status: number; message: string }
  | { kind: 'not_found'; message: string }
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

interface RawApiStage {
  id: string
  label?: string
  state: string
}

function mapApiJob(raw: Record<string, unknown>): ProcessingJob {
  const rawStages = Array.isArray(raw.stages) ? (raw.stages as RawApiStage[]) : []
  const stages: ProcessingStage[] = rawStages.map((s) => ({
    id: s.id as ProcessingStageId,
    label: s.label || processingStageLabel(s.id as ProcessingStageId),
    state: s.state as ProcessingStageState,
  }))

  const rawActive = raw.activeStage as RawApiStage | null | undefined
  const activeStage: ProcessingStage | null = rawActive
    ? {
        id: rawActive.id as ProcessingStageId,
        label: rawActive.label || processingStageLabel(rawActive.id as ProcessingStageId),
        state: rawActive.state as ProcessingStageState,
      }
    : null

  return {
    id: String(raw.id || ''),
    documentId: String(raw.documentId || raw.document_id || ''),
    documentName: String(raw.documentName || raw.document_name || 'Document'),
    fileType: String(raw.fileType || raw.file_type || 'FILE'),
    version: String(raw.version || 'v1'),
    versionId: String(raw.versionId || raw.version_id || ''),
    collectionId: raw.collectionId ? String(raw.collectionId) : (raw.collection_id ? String(raw.collection_id) : null),
    collectionName: String(raw.collectionName || raw.collection_name || 'Shelf'),
    status: String(raw.status || 'pending').toLowerCase() as ProcessingJobStatus,
    currentStage: String(raw.currentStage || raw.current_stage || 'upload'),
    activeStage,
    startedAt: raw.startedAt ? String(raw.startedAt) : (raw.started_at ? String(raw.started_at) : null),
    updatedAt: String(raw.updatedAt || raw.updated_at || new Date().toISOString()),
    createdAt: String(raw.createdAt || raw.created_at || new Date().toISOString()),
    completedAt: raw.completedAt ? String(raw.completedAt) : (raw.completed_at ? String(raw.completed_at) : null),
    retryCount: typeof raw.retryCount === 'number' ? raw.retryCount : (typeof raw.retry_count === 'number' ? raw.retry_count : 0),
    errorMessage: raw.errorMessage ? String(raw.errorMessage) : (raw.error_message ? String(raw.error_message) : null),
    stages,
    isOwner: Boolean(raw.isOwner ?? raw.is_owner ?? false),
    canExecute: Boolean(raw.canExecute ?? raw.can_execute ?? false),
    canRetry: Boolean(raw.canRetry ?? raw.can_retry ?? false),
  }
}

/**
 * Fetch all processing jobs for the active organization.
 */
export async function getProcessingJobs(
  statusFilter?: string,
  preferredOrgId?: string,
  limit: number = 100,
): Promise<GetProcessingJobsResult> {
  try {
    const orgId = await resolveTenantId(preferredOrgId)
    if (!orgId) {
      return { kind: 'unauthenticated', message: 'No active organization found.' }
    }

    let url = `${apiBaseUrl}/organizations/${orgId}/processing-jobs?limit=${limit}`
    if (statusFilter && statusFilter !== 'all') {
      url += `&status=${encodeURIComponent(statusFilter)}`
    }

    const response = await fetch(url, {
      method: 'GET',
      headers: { Accept: 'application/json' },
      credentials: 'include',
    })

    if (response.status === 401) {
      return { kind: 'unauthenticated', message: 'Authentication required.' }
    }
    if (response.status === 403) {
      const msg = await readErrorMessage(response)
      return { kind: 'forbidden', status: 403, message: msg }
    }
    if (!response.ok) {
      const msg = await readErrorMessage(response)
      return { kind: 'error', status: response.status, message: msg }
    }

    const data = await response.json()
    const rawJobs = Array.isArray(data.jobs) ? data.jobs : []
    const jobs = rawJobs.map(mapApiJob)

    return {
      kind: 'success',
      jobs,
      total: data.total ?? jobs.length,
      queuedCount: data.queuedCount ?? data.queued_count ?? 0,
      runningCount: data.runningCount ?? data.running_count ?? 0,
      completedCount: data.completedCount ?? data.completed_count ?? 0,
      failedCount: data.failedCount ?? data.failed_count ?? 0,
      generatedAt: data.generatedAt ?? data.generated_at ?? new Date().toISOString(),
    }
  } catch (err) {
    return {
      kind: 'network',
      message: err instanceof Error ? err.message : 'Network error loading processing jobs.',
    }
  }
}

/**
 * Inspect detailed state of a single processing job.
 */
export async function getProcessingJobDetail(
  jobId: string,
  preferredOrgId?: string,
): Promise<GetProcessingJobDetailResult> {
  try {
    const orgId = await resolveTenantId(preferredOrgId)
    if (!orgId) {
      return { kind: 'unauthenticated', message: 'No active organization found.' }
    }

    const response = await fetch(
      `${apiBaseUrl}/organizations/${orgId}/processing-jobs/${jobId}`,
      {
        method: 'GET',
        headers: { Accept: 'application/json' },
        credentials: 'include',
      },
    )

    if (response.status === 401) {
      return { kind: 'unauthenticated', message: 'Authentication required.' }
    }
    if (response.status === 403) {
      const msg = await readErrorMessage(response)
      return { kind: 'forbidden', status: 403, message: msg }
    }
    if (response.status === 404) {
      return { kind: 'not_found', message: 'Processing job not found.' }
    }
    if (!response.ok) {
      const msg = await readErrorMessage(response)
      return { kind: 'error', status: response.status, message: msg }
    }

    const data = await response.json()
    const baseJob = mapApiJob(data)

    const detail: ProcessingJobDetail = {
      ...baseJob,
      attemptHistory: data.attemptHistory || data.attempt_history || [],
      uploaderName: data.uploaderName || data.uploader_name || null,
      isOwner: Boolean(data.isOwner ?? data.is_owner),
      canRetry: Boolean(data.canRetry ?? data.can_retry),
    }

    return { kind: 'success', job: detail }
  } catch (err) {
    return {
      kind: 'network',
      message: err instanceof Error ? err.message : 'Network error loading job details.',
    }
  }
}

/**
 * Safely request retry for a failed processing job.
 */
export async function retryProcessingJob(
  jobId: string,
  preferredOrgId?: string,
): Promise<RetryProcessingJobResult> {
  try {
    const orgId = await resolveTenantId(preferredOrgId)
    if (!orgId) {
      return { kind: 'unauthenticated', message: 'No active organization found.' }
    }

    const response = await fetch(
      `${apiBaseUrl}/organizations/${orgId}/processing-jobs/${jobId}/retry`,
      {
        method: 'POST',
        headers: { Accept: 'application/json' },
        credentials: 'include',
      },
    )

    if (response.status === 401) {
      return { kind: 'unauthenticated', message: 'Authentication required.' }
    }
    if (response.status === 403) {
      const msg = await readErrorMessage(response)
      return { kind: 'forbidden', status: 403, message: msg }
    }
    if (response.status === 400) {
      const msg = await readErrorMessage(response)
      return { kind: 'bad_request', message: msg }
    }
    if (!response.ok) {
      const msg = await readErrorMessage(response)
      return { kind: 'error', status: response.status, message: msg }
    }

    const data = await response.json()
    const job = mapApiJob(data.job)

    return {
      kind: 'success',
      message: data.message || 'Processing job retry scheduled successfully.',
      job,
    }
  } catch (err) {
    return {
      kind: 'network',
      message: err instanceof Error ? err.message : 'Network error retrying job.',
    }
  }
}

/**
 * Helper to trigger simulation failure for manual acceptance / testing.
 */
export async function failProcessingJobForTest(
  jobId: string,
  preferredOrgId?: string,
): Promise<RetryProcessingJobResult> {
  try {
    const orgId = await resolveTenantId(preferredOrgId)
    if (!orgId) {
      return { kind: 'unauthenticated', message: 'No active organization found.' }
    }

    const response = await fetch(
      `${apiBaseUrl}/organizations/${orgId}/processing-jobs/${jobId}/fail-for-test`,
      {
        method: 'POST',
        headers: { Accept: 'application/json' },
        credentials: 'include',
      },
    )

    if (!response.ok) {
      const msg = await readErrorMessage(response)
      return { kind: 'error', status: response.status, message: msg }
    }

    const data = await response.json()
    const job = mapApiJob(data)

    return {
      kind: 'success',
      message: 'Job transitioned to failed state for test.',
      job,
    }
  } catch (err) {
    return {
      kind: 'network',
      message: err instanceof Error ? err.message : 'Network error.',
    }
  }
}

/**
 * Execute processing pipeline for a processing job.
 */
export async function executeProcessingJob(
  jobId: string,
  preferredOrgId?: string,
): Promise<ExecuteProcessingJobResult> {
  try {
    const orgId = await resolveTenantId(preferredOrgId)
    if (!orgId) {
      return { kind: 'unauthenticated', message: 'No active organization found.' }
    }

    const response = await fetch(
      `${apiBaseUrl}/organizations/${orgId}/processing-jobs/${jobId}/execute`,
      {
        method: 'POST',
        headers: { Accept: 'application/json' },
        credentials: 'include',
      },
    )

    if (response.status === 401) {
      return { kind: 'unauthenticated', message: 'Authentication required.' }
    }
    if (response.status === 403) {
      const msg = await readErrorMessage(response)
      return { kind: 'forbidden', status: 403, message: msg }
    }
    if (response.status === 404) {
      const msg = await readErrorMessage(response)
      return { kind: 'not_found', message: msg }
    }
    if (!response.ok) {
      const msg = await readErrorMessage(response)
      return { kind: 'error', status: response.status, message: msg }
    }

    const data = await response.json()
    const job = mapApiJob(data)

    return {
      kind: 'success',
      message: 'Processing job executed successfully.',
      job,
    }
  } catch (err) {
    return {
      kind: 'network',
      message: err instanceof Error ? err.message : 'Network error executing job.',
    }
  }
}

/**
 * Fetch deterministic chunks generated for a processing job.
 */
export async function getProcessingJobChunks(
  jobId: string,
  preferredOrgId?: string,
  limit: number = 100,
  offset: number = 0,
): Promise<GetChunksResult> {
  try {
    const orgId = await resolveTenantId(preferredOrgId)
    if (!orgId) {
      return { kind: 'unauthenticated', message: 'No active organization found.' }
    }

    const response = await fetch(
      `${apiBaseUrl}/organizations/${orgId}/processing-jobs/${jobId}/chunks?limit=${limit}&offset=${offset}`,
      {
        method: 'GET',
        headers: { Accept: 'application/json' },
        credentials: 'include',
      },
    )

    if (response.status === 401) {
      return { kind: 'unauthenticated', message: 'Authentication required.' }
    }
    if (response.status === 403) {
      const msg = await readErrorMessage(response)
      return { kind: 'forbidden', status: 403, message: msg }
    }
    if (response.status === 404) {
      const msg = await readErrorMessage(response)
      return { kind: 'not_found', message: msg }
    }
    if (!response.ok) {
      const msg = await readErrorMessage(response)
      return { kind: 'error', status: response.status, message: msg }
    }

    const data = (await response.json()) as DocumentChunkList
    return {
      kind: 'success',
      data,
    }
  } catch (err) {
    return {
      kind: 'network',
      message: err instanceof Error ? err.message : 'Network error fetching chunks.',
    }
  }
}

/**
 * Fetch deterministic chunks for a specific document version.
 */
export async function getDocumentVersionChunks(
  documentId: string,
  versionId: string,
  preferredOrgId?: string,
  limit: number = 100,
  offset: number = 0,
): Promise<GetChunksResult> {
  try {
    const orgId = await resolveTenantId(preferredOrgId)
    if (!orgId) {
      return { kind: 'unauthenticated', message: 'No active organization found.' }
    }

    const response = await fetch(
      `${apiBaseUrl}/organizations/${orgId}/documents/${documentId}/versions/${versionId}/chunks?limit=${limit}&offset=${offset}`,
      {
        method: 'GET',
        headers: { Accept: 'application/json' },
        credentials: 'include',
      },
    )

    if (response.status === 401) {
      return { kind: 'unauthenticated', message: 'Authentication required.' }
    }
    if (response.status === 403) {
      const msg = await readErrorMessage(response)
      return { kind: 'forbidden', status: 403, message: msg }
    }
    if (response.status === 404) {
      const msg = await readErrorMessage(response)
      return { kind: 'not_found', message: msg }
    }
    if (!response.ok) {
      const msg = await readErrorMessage(response)
      return { kind: 'error', status: response.status, message: msg }
    }

    const data = (await response.json()) as DocumentChunkList
    return {
      kind: 'success',
      data,
    }
  } catch (err) {
    return {
      kind: 'network',
      message: err instanceof Error ? err.message : 'Network error fetching chunks.',
    }
  }
}
