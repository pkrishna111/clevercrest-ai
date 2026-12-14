/**
 * Organization service boundary.
 *
 * This is the third organization-scoped module wired to a live backend. The
 * contracts are the organization endpoints in `app/api/routes/organizations.py`:
 *
 *   GET    /organizations/{id}                               — profile detail
 *   PATCH  /organizations/{id}                               — profile update
 *   GET    /organizations/{id}/settings                      — settings read
 *   PATCH  /organizations/{id}/settings                      — settings update
 *   PATCH  /organizations/{id}/status                        — status transition
 *
 * Conventions follow `membersApi.ts` and `rolesPermissionsApi.ts`: every
 * function returns a discriminated union on `kind` and never throws,
 * `credentials: 'include'` carries the httpOnly auth cookie, and JSON is read
 * with a type assertion because the backend validates every response against a
 * Pydantic model.
 *
 * Forbidden and conflict results carry the server's own `detail` or `message`
 * rather than a generic string. The backend states the reason it refused — a
 * missing permission, an invalid status transition, or a non-dict settings
 * payload — and those are exactly the messages a user needs to understand which
 * rule they hit.
 *
 * Organization and membership state are the backend's to decide. This module
 * never infers an outcome: a mutation is reported as successful only when the
 * server confirmed it.
 */

const apiBaseUrl = (import.meta.env.VITE_API_BASE_URL as string | undefined)?.replace(/\/+$/, '') ?? 'http://localhost:8000'

// --- Types ------------------------------------------------------------------

export interface Organization {
  id: string
  name: string
  slug: string
  description: string | null
  logo_url: string | null
  status: string
  created_at: string
  updated_at: string
}

export interface OrganizationUpdateInput {
  name?: string | null
  description?: string | null
  logo_url?: string | null
}

export interface OrganizationSettings {
  [key: string]: unknown
}

export interface OrganizationSettingsUpdateInput {
  settings: OrganizationSettings | null
}

// --- Results ----------------------------------------------------------------

export type OrganizationResult =
  | { kind: 'success'; organization: Organization }
  | { kind: 'unauthenticated' }
  | { kind: 'forbidden'; status: number; message: string }
  | { kind: 'not_found' }
  | { kind: 'validation'; message: string }
  | { kind: 'error'; status: number }
  | { kind: 'network' }

export type OrganizationMutationResult =
  | { kind: 'success'; organization: Organization }
  | { kind: 'unauthenticated' }
  | { kind: 'forbidden'; status: number; message: string }
  | { kind: 'not_found' }
  | { kind: 'validation'; message: string }
  | { kind: 'error'; status: number }
  | { kind: 'network' }

export type OrganizationSettingsResult =
  | { kind: 'success'; settings: OrganizationSettings }
  | { kind: 'unauthenticated' }
  | { kind: 'forbidden'; status: number; message: string }
  | { kind: 'not_found' }
  | { kind: 'error'; status: number }
  | { kind: 'network' }

export type OrganizationSettingsMutationResult =
  | { kind: 'success'; settings: OrganizationSettings }
  | { kind: 'unauthenticated' }
  | { kind: 'forbidden'; status: number; message: string }
  | { kind: 'not_found' }
  | { kind: 'conflict'; message: string }
  | { kind: 'validation'; message: string }
  | { kind: 'error'; status: number }
  | { kind: 'network' }

export type OrganizationStatusMutationResult =
  | { kind: 'success'; organization: Organization }
  | { kind: 'unauthenticated' }
  | { kind: 'forbidden'; status: number; message: string }
  | { kind: 'not_found' }
  | { kind: 'conflict'; message: string }
  | { kind: 'validation'; message: string }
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

// --- Organization ----------------------------------------------------------

export async function getOrganization(
  organizationId: string,
): Promise<OrganizationResult> {
  try {
    const response = await fetch(
      `${apiBaseUrl}/organizations/${organizationId}`,
      {
        method: 'GET',
        credentials: 'include',
        headers: { Accept: 'application/json' },
      },
    )

    if (response.ok) {
      return { kind: 'success', organization: await readJson<Organization>(response) }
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
      return { kind: 'not_found' }
    }

    if (response.status === 422) {
      return { kind: 'validation', message: await readErrorMessage(response) }
    }

    return { kind: 'error', status: response.status }
  } catch {
    return { kind: 'network' }
  }
}

export async function updateOrganization(
  organizationId: string,
  input: OrganizationUpdateInput,
): Promise<OrganizationMutationResult> {
  try {
    const response = await fetch(
      `${apiBaseUrl}/organizations/${organizationId}`,
      {
        method: 'PATCH',
        credentials: 'include',
        headers: jsonHeaders(),
        body: JSON.stringify(input),
      },
    )

    if (response.ok) {
      return {
        kind: 'success',
        organization: await readJson<Organization>(response),
      }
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
      return { kind: 'not_found' }
    }

    if (response.status === 422) {
      return { kind: 'validation', message: await readErrorMessage(response) }
    }

    return { kind: 'error', status: response.status }
  } catch {
    return { kind: 'network' }
  }
}

// --- Settings --------------------------------------------------------------

export async function getOrganizationSettings(
  organizationId: string,
): Promise<OrganizationSettingsResult> {
  try {
    const response = await fetch(
      `${apiBaseUrl}/organizations/${organizationId}/settings`,
      {
        method: 'GET',
        credentials: 'include',
        headers: { Accept: 'application/json' },
      },
    )

    if (response.ok) {
      const body = await readJson<{ settings: OrganizationSettings }>(response)
      return { kind: 'success', settings: body.settings }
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
      return { kind: 'not_found' }
    }

    return { kind: 'error', status: response.status }
  } catch {
    return { kind: 'network' }
  }
}

export async function updateOrganizationSettings(
  organizationId: string,
  settings: OrganizationSettings,
): Promise<OrganizationSettingsMutationResult> {
  try {
    const response = await fetch(
      `${apiBaseUrl}/organizations/${organizationId}/settings`,
      {
        method: 'PATCH',
        credentials: 'include',
        headers: jsonHeaders(),
        body: JSON.stringify({ settings }),
      },
    )

    if (response.ok) {
      const body = await readJson<{ settings: OrganizationSettings }>(response)
      return { kind: 'success', settings: body.settings }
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
      return { kind: 'not_found' }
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

// --- Status ----------------------------------------------------------------

export async function updateOrganizationStatus(
  organizationId: string,
  status: string,
): Promise<OrganizationStatusMutationResult> {
  try {
    const response = await fetch(
      `${apiBaseUrl}/organizations/${organizationId}/status`,
      {
        method: 'PATCH',
        credentials: 'include',
        headers: jsonHeaders(),
        body: JSON.stringify({ status }),
      },
    )

    if (response.ok) {
      return {
        kind: 'success',
        organization: await readJson<Organization>(response),
      }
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
      return { kind: 'not_found' }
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
