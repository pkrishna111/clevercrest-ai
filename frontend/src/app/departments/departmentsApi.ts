/**
 * Departments service boundary.
 *
 * This module is wired to the Department endpoints in
 * `backend/app/api/routes/departments.py`:
 *
 *   GET    /organizations/{id}/departments                    — list departments
 *   GET    /organizations/{id}/departments/{department_id}    — department detail
 *   POST   /organizations/{id}/departments                    — create department
 *   PATCH  /organizations/{id}/departments/{department_id}    — update department
 *   PATCH  /organizations/{id}/departments/{department_id}/status — status transition
 *   GET    /organizations/{id}/departments/{department_id}/members — department members
 *   POST   /organizations/{id}/departments/{department_id}/members — add member
 *   DELETE /organizations/{id}/departments/{department_id}/members/{membership_id} — remove member
 *
 * Conventions follow `organizationsApi.ts` and `membersApi.ts`: every function
 * returns a discriminated union on `kind` and never throws, `credentials:
 * 'include'` carries the httpOnly auth cookie, and JSON is read with a type
 * assertion because the backend validates every response against a Pydantic
 * model.
 *
 * Forbidden and conflict results carry the server's own `detail` or `message`
 * rather than a generic string. The backend states the reason it refused — a
 * missing permission, an invalid status transition, or a duplicate department
 * name — and those are exactly the messages a user needs to understand which
 * rule they hit.
 *
 * Department and membership state are the backend's to decide. This module
 * never infers an outcome: a mutation is reported as successful only when the
 * server confirmed it.
 */

const apiBaseUrl = (import.meta.env.VITE_API_BASE_URL as string | undefined)?.replace(/\/+$/, '') ?? 'http://localhost:8000'

// --- Types ------------------------------------------------------------------

export type DepartmentStatus = 'active' | 'inactive'

export interface Department {
  id: string
  organization_id: string
  name: string
  description: string | null
  status: DepartmentStatus
  created_at: string
  updated_at: string
  member_count?: number
}

export interface DepartmentDetail extends Department {
  member_count: number
}

export interface DepartmentCreateInput {
  name: string
  description?: string | null
}

export interface DepartmentUpdateInput {
  name?: string
  description?: string | null
}

export interface DepartmentStatusUpdateInput {
  status: DepartmentStatus
}

export interface DepartmentMember {
  membership_id: string
  user_id: string
  email: string | null
  first_name: string
  last_name: string | null
  role_id: string
  role_name: string
  role_is_system: boolean
  membership_status: string
  joined_at: string
  is_email_verified: boolean | null
  is_primary?: boolean
}

// --- Results ----------------------------------------------------------------

export type DepartmentsResult =
  | { kind: 'success'; departments: Department[] }
  | { kind: 'unauthenticated' }
  | { kind: 'forbidden'; status: number; message: string }
  | { kind: 'not_found'; message?: string }
  | { kind: 'error'; status: number }
  | { kind: 'network' }

export type DepartmentResult =
  | { kind: 'success'; department: DepartmentDetail }
  | { kind: 'unauthenticated' }
  | { kind: 'forbidden'; status: number; message: string }
  | { kind: 'not_found'; message?: string }
  | { kind: 'error'; status: number }
  | { kind: 'network' }

export type DepartmentMutationResult =
  | { kind: 'success'; message: string; department: DepartmentDetail | null }
  | { kind: 'unauthenticated' }
  | { kind: 'forbidden'; status: number; message: string }
  | { kind: 'not_found'; message?: string }
  | { kind: 'conflict'; message: string }
  | { kind: 'validation'; message: string }
  | { kind: 'error'; status: number }
  | { kind: 'network' }

export type DepartmentMembersResult =
  | { kind: 'success'; members: DepartmentMember[] }
  | { kind: 'unauthenticated' }
  | { kind: 'forbidden'; status: number; message: string }
  | { kind: 'not_found'; message?: string }
  | { kind: 'error'; status: number }
  | { kind: 'network' }

export type DepartmentMemberMutationResult =
  | { kind: 'success'; message: string; department: DepartmentDetail | null }
  | { kind: 'unauthenticated' }
  | { kind: 'forbidden'; status: number; message: string }
  | { kind: 'not_found'; message: string }
  | { kind: 'conflict'; message: string }
  | { kind: 'validation'; message: string }
  | { kind: 'error'; status: number }
  | { kind: 'network' }

export type DepartmentMemberRemoveResult =
  | { kind: 'success' }
  | { kind: 'unauthenticated' }
  | { kind: 'forbidden'; status: number; message: string }
  | { kind: 'not_found'; message: string }
  | { kind: 'error'; status: number }
  | { kind: 'network' }

// --- Shared helpers ---------------------------------------------------------

async function readErrorMessage(response: Response): Promise<string> {
  try {
    const body = (await response.json()) as { detail?: unknown }
    const detail = body.detail

    if (typeof detail === 'string') {
      return detail
    }

    if (Array.isArray(detail)) {
      const messages = detail
        .map((item) => {
          if (item && typeof item === 'object' && 'msg' in item) {
            return String((item as { msg: unknown }).msg)
          }
          return String(item)
        })
        .filter(Boolean)

      if (messages.length > 0) {
        return messages.join(' ')
      }
    }
  } catch {
    // A non-JSON error body falls through to the generic status text below
    // rather than masking the failure.
  }

  return response.statusText || `Request failed with status ${response.status}.`
}

async function readJson<T>(response: Response): Promise<T> {
  return (await response.json()) as T
}

function jsonHeaders(): Record<string, string> {
  return {
    Accept: 'application/json',
    'Content-Type': 'application/json',
  }
}

// --- Departments ------------------------------------------------------------

export async function getDepartments(
  organizationId: string,
  assignedOnly: boolean = false,
): Promise<DepartmentsResult> {
  try {
    const url = assignedOnly
      ? `${apiBaseUrl}/organizations/${organizationId}/departments?assigned_only=true`
      : `${apiBaseUrl}/organizations/${organizationId}/departments`
    const response = await fetch(
      url,
      {
        method: 'GET',
        credentials: 'include',
        headers: { Accept: 'application/json' },
      },
    )

    if (response.ok) {
      const body = await readJson<{ departments: Department[] }>(response)
      return { kind: 'success', departments: body.departments }
    }

    if (response.status === 401) {
      return { kind: 'unauthenticated' }
    }

    if (response.status === 403) {
      return {
        kind: 'forbidden',
        status: response.status,
        message: await readErrorMessage(response),
      }
    }

    if (response.status === 404) {
      return { kind: 'not_found', message: await readErrorMessage(response) }
    }

    return { kind: 'error', status: response.status }
  } catch {
    return { kind: 'network' }
  }
}

export async function getDepartment(
  organizationId: string,
  departmentId: string,
): Promise<DepartmentResult> {
  try {
    const response = await fetch(
      `${apiBaseUrl}/organizations/${organizationId}/departments/${departmentId}`,
      {
        method: 'GET',
        credentials: 'include',
        headers: { Accept: 'application/json' },
      },
    )

    if (response.ok) {
      return { kind: 'success', department: await readJson<DepartmentDetail>(response) }
    }

    if (response.status === 401) {
      return { kind: 'unauthenticated' }
    }

    if (response.status === 403) {
      return {
        kind: 'forbidden',
        status: response.status,
        message: await readErrorMessage(response),
      }
    }

    if (response.status === 404) {
      return { kind: 'not_found', message: await readErrorMessage(response) }
    }

    return { kind: 'error', status: response.status }
  } catch {
    return { kind: 'network' }
  }
}

export async function createDepartment(
  organizationId: string,
  input: DepartmentCreateInput,
): Promise<DepartmentMutationResult> {
  try {
    const response = await fetch(
      `${apiBaseUrl}/organizations/${organizationId}/departments`,
      {
        method: 'POST',
        credentials: 'include',
        headers: jsonHeaders(),
        body: JSON.stringify({
          name: input.name,
          description: input.description ?? null,
        }),
      },
    )

    if (response.ok) {
      const body = await readJson<{ message: string; department: DepartmentDetail | null }>(response)
      return { kind: 'success', message: body.message, department: body.department }
    }

    if (response.status === 401) {
      return { kind: 'unauthenticated' }
    }

    if (response.status === 403) {
      return {
        kind: 'forbidden',
        status: response.status,
        message: await readErrorMessage(response),
      }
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

    return { kind: 'error', status: response.status }
  } catch {
    return { kind: 'network' }
  }
}

export async function updateDepartment(
  organizationId: string,
  departmentId: string,
  input: DepartmentUpdateInput,
): Promise<DepartmentMutationResult> {
  try {
    const body: Record<string, unknown> = {}

    if (input.name !== undefined) body.name = input.name
    if (input.description !== undefined) body.description = input.description

    if (Object.keys(body).length === 0) {
      return { kind: 'validation', message: 'At least one field must be provided for update.' }
    }

    const response = await fetch(
      `${apiBaseUrl}/organizations/${organizationId}/departments/${departmentId}`,
      {
        method: 'PATCH',
        credentials: 'include',
        headers: jsonHeaders(),
        body: JSON.stringify(body),
      },
    )

    if (response.ok) {
      const payload = await readJson<{ message: string; department: DepartmentDetail | null }>(response)
      return { kind: 'success', message: payload.message, department: payload.department }
    }

    if (response.status === 401) {
      return { kind: 'unauthenticated' }
    }

    if (response.status === 403) {
      return {
        kind: 'forbidden',
        status: response.status,
        message: await readErrorMessage(response),
      }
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

    return { kind: 'error', status: response.status }
  } catch {
    return { kind: 'network' }
  }
}

export async function updateDepartmentStatus(
  organizationId: string,
  departmentId: string,
  status: DepartmentStatus,
): Promise<DepartmentMutationResult> {
  try {
    const response = await fetch(
      `${apiBaseUrl}/organizations/${organizationId}/departments/${departmentId}/status`,
      {
        method: 'PATCH',
        credentials: 'include',
        headers: jsonHeaders(),
        body: JSON.stringify({ status }),
      },
    )

    if (response.ok) {
      const payload = await readJson<{ message: string; department: DepartmentDetail | null }>(response)
      return { kind: 'success', message: payload.message, department: payload.department }
    }

    if (response.status === 401) {
      return { kind: 'unauthenticated' }
    }

    if (response.status === 403) {
      return {
        kind: 'forbidden',
        status: response.status,
        message: await readErrorMessage(response),
      }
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

    return { kind: 'error', status: response.status }
  } catch {
    return { kind: 'network' }
  }
}

// --- Department Members -----------------------------------------------------

export async function getDepartmentMembers(
  organizationId: string,
  departmentId: string,
): Promise<DepartmentMembersResult> {
  try {
    const response = await fetch(
      `${apiBaseUrl}/organizations/${organizationId}/departments/${departmentId}/members`,
      {
        method: 'GET',
        credentials: 'include',
        headers: { Accept: 'application/json' },
      },
    )

    if (response.ok) {
      const body = await readJson<{ members: DepartmentMember[] }>(response)
      return { kind: 'success', members: body.members }
    }

    if (response.status === 401) {
      return { kind: 'unauthenticated' }
    }

    if (response.status === 403) {
      return {
        kind: 'forbidden',
        status: response.status,
        message: await readErrorMessage(response),
      }
    }

    if (response.status === 404) {
      return { kind: 'not_found', message: await readErrorMessage(response) }
    }

    return { kind: 'error', status: response.status }
  } catch {
    return { kind: 'network' }
  }
}

export async function addDepartmentMember(
  organizationId: string,
  departmentId: string,
  organizationMembershipId: string,
): Promise<DepartmentMemberMutationResult> {
  try {
    const response = await fetch(
      `${apiBaseUrl}/organizations/${organizationId}/departments/${departmentId}/members`,
      {
        method: 'POST',
        credentials: 'include',
        headers: jsonHeaders(),
        body: JSON.stringify({ organization_membership_id: organizationMembershipId }),
      },
    )

    if (response.ok) {
      const payload = await readJson<{ message: string; department: DepartmentDetail | null }>(response)
      return { kind: 'success', message: payload.message, department: payload.department }
    }

    if (response.status === 401) {
      return { kind: 'unauthenticated' }
    }

    if (response.status === 403) {
      return {
        kind: 'forbidden',
        status: response.status,
        message: await readErrorMessage(response),
      }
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

    return { kind: 'error', status: response.status }
  } catch {
    return { kind: 'network' }
  }
}

export async function setPrimaryDepartmentMember(
  organizationId: string,
  departmentId: string,
  membershipId: string,
): Promise<DepartmentMemberMutationResult> {
  try {
    const response = await fetch(
      `${apiBaseUrl}/organizations/${organizationId}/departments/${departmentId}/members/${membershipId}/primary`,
      {
        method: 'POST',
        credentials: 'include',
        headers: jsonHeaders(),
      },
    )

    if (!response.ok) {
      if (response.status === 401) {
        return { kind: 'unauthenticated' }
      }
      if (response.status === 403) {
        return {
          kind: 'forbidden',
          status: response.status,
          message: await readErrorMessage(response),
        }
      }
      if (response.status === 404) {
        return {
          kind: 'not_found',
          message: await readErrorMessage(response),
        }
      }
      if (response.status === 409) {
        return {
          kind: 'conflict',
          message: await readErrorMessage(response),
        }
      }
      return { kind: 'error', status: response.status }
    }

    const payload = (await response.json()) as { message: string; department: DepartmentDetail | null }
    return { kind: 'success', message: payload.message, department: payload.department }
  } catch {
    return { kind: 'network' }
  }
}

export async function leaveDepartment(
  organizationId: string,
  departmentId: string,
): Promise<DepartmentMutationResult> {
  try {
    const response = await fetch(
      `${apiBaseUrl}/organizations/${organizationId}/departments/${departmentId}/leave`,
      {
        method: 'POST',
        credentials: 'include',
        headers: jsonHeaders(),
      },
    )

    if (response.ok) {
      const body = await readJson<{ message: string; department?: DepartmentDetail }>(response)
      return { kind: 'success', message: body.message, department: body.department ?? ({} as DepartmentDetail) }
    }

    if (response.status === 401) {
      return { kind: 'unauthenticated' }
    }

    if (response.status === 403) {
      return {
        kind: 'forbidden',
        status: response.status,
        message: await readErrorMessage(response),
      }
    }

    if (response.status === 404) {
      return { kind: 'not_found', message: await readErrorMessage(response) }
    }

    if (response.status === 409) {
      return { kind: 'conflict', message: await readErrorMessage(response) }
    }

    return { kind: 'error', status: response.status }
  } catch {
    return { kind: 'network' }
  }
}

export async function removeDepartmentMember(
  organizationId: string,
  departmentId: string,
  membershipId: string,
): Promise<DepartmentMemberRemoveResult> {
  try {
    const response = await fetch(
      `${apiBaseUrl}/organizations/${organizationId}/departments/${departmentId}/members/${membershipId}`,
      {
        method: 'DELETE',
        credentials: 'include',
        headers: { Accept: 'application/json' },
      },
    )

    if (response.ok) {
      return { kind: 'success' }
    }

    if (response.status === 401) {
      return { kind: 'unauthenticated' }
    }

    if (response.status === 403) {
      return {
        kind: 'forbidden',
        status: response.status,
        message: await readErrorMessage(response),
      }
    }

    if (response.status === 404) {
      return { kind: 'not_found', message: await readErrorMessage(response) }
    }

    return { kind: 'error', status: response.status }
  } catch {
    return { kind: 'network' }
  }
}

// --- Presentation helpers ---------------------------------------------------

export function departmentMutationErrorMessage(
  result: DepartmentMutationResult,
): string | null {
  switch (result.kind) {
    case 'success':
      return null
    case 'conflict':
    case 'validation':
      return result.message
    case 'forbidden':
      return result.message
    case 'not_found':
      return 'That department no longer exists. Refresh the list and try again.'
    case 'unauthenticated':
      return 'Your session has ended. Sign in again to continue.'
    case 'network':
      return 'The server could not be reached. Check your connection and try again.'
    case 'error':
      return `The request failed with status ${result.status}.`
  }
}

export function departmentMemberMutationErrorMessage(
  result: DepartmentMemberMutationResult,
): string | null {
  switch (result.kind) {
    case 'success':
      return null
    case 'conflict':
    case 'validation':
      return result.message
    case 'forbidden':
      return result.message
    case 'not_found':
      return result.message
    case 'unauthenticated':
      return 'Your session has ended. Sign in again to continue.'
    case 'network':
      return 'The server could not be reached. Check your connection and try again.'
    case 'error':
      return `The request failed with status ${result.status}.`
  }
}

export function departmentMemberRemoveErrorMessage(
  result: DepartmentMemberRemoveResult,
): string | null {
  switch (result.kind) {
    case 'success':
      return null
    case 'forbidden':
      return result.message
    case 'not_found':
      return result.message
    case 'unauthenticated':
      return 'Your session has ended. Sign in again to continue.'
    case 'network':
      return 'The server could not be reached. Check your connection and try again.'
    case 'error':
      return `The request failed with status ${result.status}.`
  }
}

export function formatDepartmentStatus(status: DepartmentStatus): string {
  return status.charAt(0).toUpperCase() + status.slice(1)
}

export function formatJoinedDate(isoTimestamp: string): string {
  const parsed = new Date(isoTimestamp)

  if (Number.isNaN(parsed.getTime())) {
    return '—'
  }

  return new Intl.DateTimeFormat(undefined, {
    year: 'numeric',
    month: 'short',
    day: 'numeric',
  }).format(parsed)
}

export function memberDisplayName(member: DepartmentMember): string {
  return `${member.first_name} ${member.last_name ?? ''}`.trim() || (member.email ?? 'Colleague')
}

export const DEPARTMENT_STATUSES: readonly DepartmentStatus[] = ['active', 'inactive']