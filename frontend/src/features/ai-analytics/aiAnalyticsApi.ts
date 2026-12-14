/**
 * Owner-only AI Analytics API client.
 *
 * Connects to:
 *   GET /organizations/{id}/ai-analytics/overview
 *   GET /organizations/{id}/ai-analytics/trends
 *   GET /organizations/{id}/ai-analytics/departments
 *   GET /organizations/{id}/ai-analytics/models
 *   GET /organizations/{id}/ai-analytics/users
 *   GET /organizations/{id}/ai-analytics/activity
 */

const apiBaseUrl =
  (import.meta.env.VITE_API_BASE_URL as string | undefined)?.replace(/\/+$/, '') ??
  'http://localhost:8000'

export interface AIAnalyticsCoverageSummary {
  usageKnownCount: number
  usageUnavailableCount: number
  costKnownCount: number
  costEstimatedCount: number
  costFreeCount: number
  costUnavailableCount: number
}

export interface AIAnalyticsFilterOption {
  value: string
  label: string
}

export interface AIAnalyticsFilterOptions {
  providers: string[]
  models: string[]
  operationTypes: string[]
  departments: AIAnalyticsFilterOption[]
  users: AIAnalyticsFilterOption[]
}

export interface AIAnalyticsTrendBucket {
  bucketStart: string
  label: string
  requestCount: number
  successCount: number
  failedCount: number
  userFacingCount: number
  internalCount: number
  inputTokens: number | null
  outputTokens: number | null
  totalTokens: number | null
  estimatedCostUsd: string | number | null
  usageKnownCount: number
  costKnownCount: number
}

export interface AIAnalyticsOverview {
  organizationId: string
  totalRequests: number
  successfulRequests: number
  failedRequests: number
  userFacingRequests: number
  internalRequests: number
  testRequests: number
  inputTokens: number | null
  outputTokens: number | null
  totalTokens: number | null
  estimatedCostUsd: string | number | null
  currency: string
  distinctModelsCount: number
  coverage: AIAnalyticsCoverageSummary
  bucketGranularity: string
  trends: AIAnalyticsTrendBucket[]
  filterOptions: AIAnalyticsFilterOptions
}

export interface AIAnalyticsDepartmentRow {
  departmentId: string | null
  departmentName: string
  isUnassigned: boolean
  requestCount: number
  successCount: number
  failedCount: number
  inputTokens: number | null
  outputTokens: number | null
  totalTokens: number | null
  estimatedCostUsd: string | number | null
  currency: string
  coverage: AIAnalyticsCoverageSummary
}

export interface AIAnalyticsModelRow {
  provider: string
  modelName: string
  requestCount: number
  successCount: number
  failedCount: number
  inputTokens: number | null
  outputTokens: number | null
  totalTokens: number | null
  estimatedCostUsd: string | number | null
  currency: string
  avgLatencyMs: number | null
  coverage: AIAnalyticsCoverageSummary
}

export interface AIAnalyticsUserRow {
  userId: string | null
  userName: string
  userEmail: string | null
  departmentNames: string[]
  requestCount: number
  successCount: number
  failedCount: number
  inputTokens: number | null
  outputTokens: number | null
  totalTokens: number | null
  estimatedCostUsd: string | number | null
  currency: string
  coverage: AIAnalyticsCoverageSummary
}

export interface AIAnalyticsActivityItem {
  id: string
  createdAt: string
  userId: string | null
  userName: string
  userEmail: string | null
  departmentId: string | null
  departmentName: string
  operationType: string
  isInternal: boolean
  provider: string
  modelName: string
  inputTokens: number | null
  outputTokens: number | null
  totalTokens: number | null
  usageSource: string
  estimatedCostUsd: string | number | null
  currency: string
  costStatus: string
  latencyMs: number | null
  status: string
  errorCode: string | null
}

export interface AIAnalyticsActivityPage {
  items: AIAnalyticsActivityItem[]
  total: number
  skip: number
  limit: number
}

export interface AIAnalyticsOperationRow {
  operationType: string
  isInternal: boolean
  requestCount: number
  successCount: number
  failedCount: number
  inputTokens: number | null
  outputTokens: number | null
  totalTokens: number | null
}

export interface AIAnalyticsOperationsResponse {
  operations: AIAnalyticsOperationRow[]
  totalRequests: number
}

export interface AIAnalyticsFilters {
  startDate?: string
  endDate?: string
  departmentId?: string
  provider?: string
  modelName?: string
  operationType?: string
  userId?: string
  status?: string
}

export type AIAnalyticsResult<T> =
  | { kind: 'success'; data: T }
  | { kind: 'unauthenticated' }
  | { kind: 'forbidden' }
  | { kind: 'error'; status: number; detail?: string }
  | { kind: 'network' }

function buildFilterSearchParams(
  filters: AIAnalyticsFilters,
  extra?: { skip?: number; limit?: number },
): URLSearchParams {
  const params = new URLSearchParams()
  if (filters.startDate) params.set('start_date', filters.startDate)
  if (filters.endDate) params.set('end_date', filters.endDate)
  if (filters.departmentId) params.set('department_id', filters.departmentId)
  if (filters.provider) params.set('provider', filters.provider)
  if (filters.modelName) params.set('model_name', filters.modelName)
  if (filters.operationType) params.set('operation_type', filters.operationType)
  if (filters.userId) params.set('user_id', filters.userId)
  if (filters.status) params.set('status', filters.status)
  if (typeof extra?.skip === 'number') params.set('skip', String(extra.skip))
  if (typeof extra?.limit === 'number') params.set('limit', String(extra.limit))
  return params
}

async function fetchAnalyticsJson<T>(
  organizationId: string,
  subpath: string,
  params: URLSearchParams,
): Promise<AIAnalyticsResult<T>> {
  try {
    const query = params.toString()
    const url = `${apiBaseUrl}/organizations/${organizationId}/ai-analytics/${subpath}${query ? `?${query}` : ''}`
    const response = await fetch(url, {
      method: 'GET',
      credentials: 'include',
      headers: { Accept: 'application/json' },
    })

    if (!response.ok) {
      if (response.status === 401) return { kind: 'unauthenticated' }
      if (response.status === 403) return { kind: 'forbidden' }
      let detail: string | undefined
      try {
        const body = (await response.json()) as { detail?: string }
        if (typeof body?.detail === 'string') detail = body.detail
      } catch {
        // Ignore parse failure on error body
      }
      return { kind: 'error', status: response.status, detail }
    }

    const data = (await response.json()) as T
    return { kind: 'success', data }
  } catch {
    return { kind: 'network' }
  }
}

export function getAIAnalyticsOverview(
  organizationId: string,
  filters: AIAnalyticsFilters,
): Promise<AIAnalyticsResult<AIAnalyticsOverview>> {
  return fetchAnalyticsJson<AIAnalyticsOverview>(
    organizationId,
    'overview',
    buildFilterSearchParams(filters),
  )
}

export function getAIAnalyticsDepartments(
  organizationId: string,
  filters: AIAnalyticsFilters,
): Promise<AIAnalyticsResult<{ departments: AIAnalyticsDepartmentRow[]; total: number }>> {
  return fetchAnalyticsJson<{ departments: AIAnalyticsDepartmentRow[]; total: number }>(
    organizationId,
    'departments',
    buildFilterSearchParams(filters),
  )
}

export function getAIAnalyticsModels(
  organizationId: string,
  filters: AIAnalyticsFilters,
): Promise<AIAnalyticsResult<{ models: AIAnalyticsModelRow[]; total: number }>> {
  return fetchAnalyticsJson<{ models: AIAnalyticsModelRow[]; total: number }>(
    organizationId,
    'models',
    buildFilterSearchParams(filters),
  )
}

export function getAIAnalyticsUsers(
  organizationId: string,
  filters: AIAnalyticsFilters,
): Promise<AIAnalyticsResult<{ users: AIAnalyticsUserRow[]; total: number }>> {
  return fetchAnalyticsJson<{ users: AIAnalyticsUserRow[]; total: number }>(
    organizationId,
    'users',
    buildFilterSearchParams(filters),
  )
}

export function getAIAnalyticsActivity(
  organizationId: string,
  filters: AIAnalyticsFilters,
  skip: number,
  limit: number,
): Promise<AIAnalyticsResult<AIAnalyticsActivityPage>> {
  return fetchAnalyticsJson<AIAnalyticsActivityPage>(
    organizationId,
    'activity',
    buildFilterSearchParams(filters, { skip, limit }),
  )
}

export function getAIAnalyticsOperations(
  organizationId: string,
  filters: AIAnalyticsFilters,
): Promise<AIAnalyticsResult<AIAnalyticsOperationsResponse>> {
  return fetchAnalyticsJson<AIAnalyticsOperationsResponse>(
    organizationId,
    'operations',
    buildFilterSearchParams(filters),
  )
}
