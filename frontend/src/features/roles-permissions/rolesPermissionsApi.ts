/**
 * Roles & Permissions service boundary.
 *
 * This is the first organization-scoped module wired to a live backend. The
 * contracts are the RBAC endpoints added in `app/api/routes/roles.py` plus the
 * tenant discovery endpoint in `app/api/routes/organizations.py`:
 *
 *   GET    /organizations                                     — discover the tenant id
 *   GET    /organizations/{id}/permissions                    — the global catalogue
 *   GET    /organizations/{id}/roles                          — roles without permissions
 *   POST   /organizations/{id}/roles                          — create a custom role
 *   GET    /organizations/{id}/roles/{role_id}                — role with permissions
 *   PATCH  /organizations/{id}/roles/{role_id}                — update a custom role
 *   DELETE /organizations/{id}/roles/{role_id}                — delete a custom role
 *
 * Conventions follow `app/auth/authApi.ts`: every function returns a
 * discriminated union on `kind` and never throws, `credentials: 'include'`
 * carries the httpOnly auth cookie, and JSON is read with a type assertion
 * because the backend validates every response against a Pydantic model.
 *
 * Deliberately NOT implemented here:
 * - assigning a role to a member (that is the Members module's concern)
 * - inviting members or handling access requests
 * - pagination, search, filtering or sorting on the server
 */

const apiBaseUrl = (import.meta.env.VITE_API_BASE_URL as string | undefined)?.replace(/\/+$/, '') ?? 'http://localhost:8000'

// --- Types ------------------------------------------------------------------

/** One entry from the global permission catalogue. */
export interface RolePermission {
  id: string
  name: string
  description: string | null
}

/** An organization role without its permission set, as returned by the list. */
export interface RoleSummary {
  id: string
  organization_id: string
  name: string
  description: string | null
  is_system: boolean
  permission_count?: number
  member_count?: number
  is_customized?: boolean
  permissions?: RolePermission[]
  created_at: string
  updated_at: string
}

/** An organization role together with its resolved permissions. */
export interface RoleDetail extends RoleSummary {
  permissions: RolePermission[]
}

/**
 * The organization the signed-in user acts in, as returned by tenant
 * discovery. The role is included so the page can state which role the viewer
 * is acting under.
 */
export interface OrganizationMembershipSummary {
  id: string
  name: string
  slug: string
  status: string
  logo_url?: string | null
  role_id: string
  role_name: string
  role_is_system: boolean
  permissions?: string[]
}

/** Payload for creating a role. `is_system` is server-controlled and never sent. */
export interface RoleCreateInput {
  name: string
  description?: string | null
  permissions: string[]
}

/** Payload for updating a role. Omitted keys are left untouched by the backend. */
export interface RoleUpdateInput {
  name?: string
  description?: string | null
  permissions?: string[]
}

// --- Results ----------------------------------------------------------------

export type OrganizationsResult =
  | { kind: 'success'; organizations: OrganizationMembershipSummary[] }
  | { kind: 'unauthenticated' }
  | { kind: 'error'; status: number }
  | { kind: 'network' }

export type PermissionsResult =
  | { kind: 'success'; permissions: RolePermission[] }
  | { kind: 'unauthenticated' }
  | { kind: 'forbidden'; status: number }
  | { kind: 'not_found' }
  | { kind: 'error'; status: number }
  | { kind: 'network' }

export type RolesResult =
  | { kind: 'success'; roles: RoleSummary[] }
  | { kind: 'unauthenticated' }
  | { kind: 'forbidden'; status: number }
  | { kind: 'not_found' }
  | { kind: 'error'; status: number }
  | { kind: 'network' }

export type RoleResult =
  | { kind: 'success'; role: RoleDetail }
  | { kind: 'unauthenticated' }
  | { kind: 'forbidden'; status: number }
  | { kind: 'not_found' }
  | { kind: 'conflict'; message: string }
  | { kind: 'validation'; message: string }
  | { kind: 'error'; status: number }
  | { kind: 'network' }

/** The outcome of a create, update or delete. The backend states it in words. */
export type RoleMutationResult =
  | { kind: 'success'; message: string; role: RoleDetail | null }
  | { kind: 'unauthenticated' }
  | { kind: 'forbidden'; status: number; message?: string }
  | { kind: 'not_found' }
  | { kind: 'conflict'; message: string }
  | { kind: 'validation'; message: string }
  | { kind: 'error'; status: number; message?: string }
  | { kind: 'network' }

/** A user-correctable problem with a submitted role form. */
export interface RoleFormIssue {
  field: 'name' | 'description' | 'permissions' | 'form'
  message: string
}

// --- Shared helpers ---------------------------------------------------------

/**
 * Read a FastAPI error body. FastAPI returns `{ detail }` for raised
 * HTTPExceptions and `{ detail: [...] }` for request validation, so the
 * validation shape is flattened into one readable sentence.
 */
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
    // A non-JSON error body (a proxy timeout, for instance) falls through to
    // the generic status text below rather than masking the failure.
  }

  return response.statusText || `Request failed with status ${response.status}.`
}

function mapRolesStatus(status: number): RolesResult | null {
  if (status === 401) return { kind: 'unauthenticated' }
  if (status === 403) return { kind: 'forbidden', status }
  if (status === 404) return { kind: 'not_found' }
  return null
}

function mapPermissionsStatus(status: number): PermissionsResult | null {
  if (status === 401) return { kind: 'unauthenticated' }
  if (status === 403) return { kind: 'forbidden', status }
  if (status === 404) return { kind: 'not_found' }
  return null
}

function mapRoleStatus(status: number): RoleResult | null {
  if (status === 401) return { kind: 'unauthenticated' }
  if (status === 403) return { kind: 'forbidden', status }
  if (status === 404) return { kind: 'not_found' }
  return null
}

async function readJson<T>(response: Response): Promise<T> {
  return (await response.json()) as T
}

// --- Requests ---------------------------------------------------------------

/** Discover the organizations the signed-in user can act in. */
export async function getOrganizations(): Promise<OrganizationsResult> {
  try {
    const response = await fetch(`${apiBaseUrl}/organizations`, {
      method: 'GET',
      credentials: 'include',
      headers: { Accept: 'application/json' },
    })

    if (response.ok) {
      const body = await readJson<{ organizations: OrganizationMembershipSummary[] }>(response)
      return { kind: 'success', organizations: body.organizations }
    }

    if (response.status === 401) {
      return { kind: 'unauthenticated' }
    }

    return { kind: 'error', status: response.status }
  } catch {
    return { kind: 'network' }
  }
}

const ACTIVE_ORGANIZATION_KEY = 'clevercrest_active_org_id'

export function getActiveOrganizationId(): string | null {
  try {
    return localStorage.getItem(ACTIVE_ORGANIZATION_KEY)
  } catch {
    return null
  }
}

export function setActiveOrganizationId(organizationId: string): void {
  try {
    localStorage.setItem(ACTIVE_ORGANIZATION_KEY, organizationId)
  } catch {
    // Ignore storage errors
  }
}

export function resolveActiveOrganization(
  organizations: OrganizationMembershipSummary[],
): OrganizationMembershipSummary | undefined {
  if (organizations.length === 0) return undefined
  const activeId = getActiveOrganizationId()
  if (activeId) {
    const match = organizations.find((org) => org.id === activeId)
    if (match) return match
  }
  return organizations[0]
}

/** Load the global permission catalogue. */
export async function getPermissions(organizationId: string): Promise<PermissionsResult> {
  try {
    const response = await fetch(`${apiBaseUrl}/organizations/${organizationId}/permissions`, {
      method: 'GET',
      credentials: 'include',
      headers: { Accept: 'application/json' },
    })

    if (response.ok) {
      const body = await readJson<{ permissions: RolePermission[] }>(response)
      return { kind: 'success', permissions: body.permissions }
    }

    const mapped = mapPermissionsStatus(response.status)

    if (mapped) return mapped

    return { kind: 'error', status: response.status }
  } catch {
    return { kind: 'network' }
  }
}

/** Load every role in the organization, without permission sets. */
export async function getRoles(organizationId: string): Promise<RolesResult> {
  try {
    const response = await fetch(`${apiBaseUrl}/organizations/${organizationId}/roles`, {
      method: 'GET',
      credentials: 'include',
      headers: { Accept: 'application/json' },
    })

    if (response.ok) {
      const body = await readJson<{ roles: RoleSummary[] }>(response)
      return { kind: 'success', roles: body.roles }
    }

    const mapped = mapRolesStatus(response.status)

    if (mapped) return mapped

    return { kind: 'error', status: response.status }
  } catch {
    return { kind: 'network' }
  }
}

/** Load one role with its resolved permissions. */
export async function getRole(organizationId: string, roleId: string): Promise<RoleResult> {
  try {
    const response = await fetch(
      `${apiBaseUrl}/organizations/${organizationId}/roles/${roleId}`,
      {
        method: 'GET',
        credentials: 'include',
        headers: { Accept: 'application/json' },
      },
    )

    if (response.ok) {
      return { kind: 'success', role: await readJson<RoleDetail>(response) }
    }

    const mapped = mapRoleStatus(response.status)

    if (mapped) return mapped

    return { kind: 'error', status: response.status }
  } catch {
    return { kind: 'network' }
  }
}

/** Create a custom role. The backend always sets `is_system` to false. */
export async function createRole(
  organizationId: string,
  input: RoleCreateInput,
): Promise<RoleMutationResult> {
  try {
    const response = await fetch(`${apiBaseUrl}/organizations/${organizationId}/roles`, {
      method: 'POST',
      credentials: 'include',
      headers: {
        Accept: 'application/json',
        'Content-Type': 'application/json',
      },
      body: JSON.stringify({
        name: input.name,
        description: input.description ?? null,
        permissions: input.permissions,
      }),
    })

    if (response.ok) {
      const body = await readJson<{ message: string; role: RoleDetail | null }>(response)
      return { kind: 'success', message: body.message, role: body.role }
    }

    if (response.status === 401) return { kind: 'unauthenticated' }
    if (response.status === 403) return { kind: 'forbidden', status: 403, message: await readErrorMessage(response) }
    if (response.status === 404) return { kind: 'not_found' }
    if (response.status === 409) return { kind: 'conflict', message: await readErrorMessage(response) }
    if (response.status === 422) return { kind: 'validation', message: await readErrorMessage(response) }

    return { kind: 'error', status: response.status, message: await readErrorMessage(response) }
  } catch {
    return { kind: 'network' }
  }
}

/** Update a custom role or customize a predefined system role. Only the provided keys are sent to the backend. */
export async function updateRole(
  organizationId: string,
  roleId: string,
  input: RoleUpdateInput,
): Promise<RoleMutationResult> {
  try {
    const body: Record<string, unknown> = {}

    if (input.name !== undefined) body.name = input.name
    if (input.description !== undefined) body.description = input.description
    if (input.permissions !== undefined) body.permissions = input.permissions

    const response = await fetch(
      `${apiBaseUrl}/organizations/${organizationId}/roles/${roleId}`,
      {
        method: 'PATCH',
        credentials: 'include',
        headers: {
          Accept: 'application/json',
          'Content-Type': 'application/json',
        },
        body: JSON.stringify(body),
      },
    )

    if (response.ok) {
      const payload = await readJson<{ message: string; role: RoleDetail | null }>(response)
      return { kind: 'success', message: payload.message, role: payload.role }
    }

    if (response.status === 401) return { kind: 'unauthenticated' }
    if (response.status === 403) return { kind: 'forbidden', status: 403, message: await readErrorMessage(response) }
    if (response.status === 404) return { kind: 'not_found' }
    if (response.status === 409) return { kind: 'conflict', message: await readErrorMessage(response) }
    if (response.status === 422) return { kind: 'validation', message: await readErrorMessage(response) }

    return { kind: 'error', status: response.status, message: await readErrorMessage(response) }
  } catch {
    return { kind: 'network' }
  }
}

/** Delete a custom role. The backend refuses while a member still holds it. */
export async function deleteRole(
  organizationId: string,
  roleId: string,
): Promise<RoleMutationResult> {
  try {
    const response = await fetch(
      `${apiBaseUrl}/organizations/${organizationId}/roles/${roleId}`,
      {
        method: 'DELETE',
        credentials: 'include',
        headers: { Accept: 'application/json' },
      },
    )

    if (response.ok) {
      const body = await readJson<{ message: string; role: RoleDetail | null }>(response)
      return { kind: 'success', message: body.message, role: body.role }
    }

    if (response.status === 401) return { kind: 'unauthenticated' }
    if (response.status === 403) return { kind: 'forbidden', status: 403, message: await readErrorMessage(response) }
    if (response.status === 404) return { kind: 'not_found' }
    if (response.status === 409) return { kind: 'conflict', message: await readErrorMessage(response) }
    if (response.status === 422) return { kind: 'validation', message: await readErrorMessage(response) }

    return { kind: 'error', status: response.status, message: await readErrorMessage(response) }
  } catch {
    return { kind: 'network' }
  }
}

// --- Presentation helpers ---------------------------------------------------

/**
 * Group the catalogue by resource, preserving catalogue order.
 *
 * The catalogue is returned in name order, so `organization.manage` and
 * `organization.view` sit together. Grouping turns the flat list into the
 * resource sections a reader expects, and "All" stays a distinct group.
 */
export function groupPermissionsByResource(
  permissions: readonly RolePermission[],
): { resource: string; label: string; permissions: RolePermission[] }[] {
  const groups: { resource: string; label: string; permissions: RolePermission[] }[] = []

  for (const permission of permissions) {
    const [resource = 'other'] = permission.name.split('.')

    let group = groups.find((entry) => entry.resource === resource)

    if (!group) {
      group = { resource, label: permissionResourceLabel(resource), permissions: [] }
      groups.push(group)
    }

    group.permissions.push(permission)
  }

  return groups
}

const RESOURCE_LABELS: Record<string, string> = {
  organization: 'Organization',
  members: 'Members',
  roles: 'Roles',
  documents: 'Documents',
  collections: 'Collections',
  audit_logs: 'Audit logs',
  settings: 'Settings',
  all: 'All resources',
}

/** A human label for a permission's resource segment, falling back to the raw name. */
export function permissionResourceLabel(resource: string): string {
  const known = RESOURCE_LABELS[resource]

  if (known) return known

  return resource
    .split('_')
    .map((word) => word.charAt(0).toUpperCase() + word.slice(1))
    .join(' ')
}

/**
 * A readable label for a permission action, taken from the trailing segment.
 * `organization.manage` becomes "Manage"; `documents.view` becomes "View".
 */
export function permissionActionLabel(permission: RolePermission): string {
  const [, action = permission.name] = permission.name.split('.')

  return action
    .split('_')
    .map((word) => word.charAt(0).toUpperCase() + word.slice(1))
    .join(' ')
}

/** Validate a role name the way the backend does, so feedback is immediate. */
export function validateRoleName(name: string): string | null {
  const trimmed = name.trim()

  if (trimmed.length === 0) {
    return 'Role name is required.'
  }

  if (trimmed.length > 255) {
    return 'Role name cannot exceed 255 characters.'
  }

  return null
}

/** Validate a role description against the backend's length limit. */
export function validateRoleDescription(description: string): string | null {
  if (description.trim().length > 2000) {
    return 'Description cannot exceed 2000 characters.'
  }

  return null
}

/**
 * Turn a mutation result into the message to show, or null when the result is
 * a success. Keeps result-to-copy mapping in one place instead of in the page.
 */
export function roleMutationErrorMessage(result: RoleMutationResult): string | null {
  switch (result.kind) {
    case 'success':
      return null
    case 'conflict':
    case 'validation':
      return result.message
    case 'forbidden':
      return result.message || 'You do not have permission to manage roles in this organization.'
    case 'not_found':
      return 'That role no longer exists. Refresh the list and try again.'
    case 'unauthenticated':
      return 'Your session has ended. Sign in again to continue.'
    case 'network':
      return 'The server could not be reached. Check your connection and try again.'
    case 'error':
      return result.message || `The request failed with status ${result.status}.`
  }
}

// --- Domain Grouping for Role Studio ---------------------------------------

export interface PermissionDomainMeta {
  id: string
  label: string
  description: string
  icon: string
}

export const PERMISSION_DOMAINS: readonly PermissionDomainMeta[] = [
  {
    id: 'organization',
    label: 'Organization',
    description: 'Root organization identity, operational status, and tenant metadata.',
    icon: 'Building2',
  },
  {
    id: 'members',
    label: 'Members & Directory',
    description: 'Member directory visibility, user invitations, role assignments, and lifecycle status.',
    icon: 'Users',
  },
  {
    id: 'roles',
    label: 'Roles & Permissions',
    description: 'Role catalogue inspection, custom role authoring, and granular permissions.',
    icon: 'KeyRound',
  },
  {
    id: 'documents',
    label: 'Documents & Knowledge',
    description: 'Document uploads, content inspection, binary downloads, governance review, and approvals.',
    icon: 'Files',
  },
  {
    id: 'processing',
    label: 'Processing Engine',
    description: 'Document processing queues, ingestion job monitoring, and failure retries.',
    icon: 'Cpu',
  },
  {
    id: 'collections',
    label: 'Collections',
    description: 'Logical knowledge groupings, access policies, and cross-department sharing.',
    icon: 'FolderKanban',
  },
  {
    id: 'audit_logs',
    label: 'Audit & Compliance',
    description: 'Immutable operational audit trails, security logging, and access verification.',
    icon: 'ScrollText',
  },
  {
    id: 'settings',
    label: 'Settings & Governance',
    description: 'Organization-wide operational policies, thresholds, and administrative preferences.',
    icon: 'Settings',
  },
  {
    id: 'departments',
    label: 'Departments',
    description: 'Department structures, organizational units, and member department assignments.',
    icon: 'Network',
  },
] as const

export interface PermissionDomainGroup {
  id: string
  label: string
  description: string
  icon: string
  permissions: RolePermission[]
}

/**
 * Organizes the 24 global permissions into the 9 canonical enterprise domains.
 */
export function groupPermissionsIntoDomains(
  permissions: readonly RolePermission[],
): PermissionDomainGroup[] {
  const map: Record<string, RolePermission[]> = {}
  for (const domain of PERMISSION_DOMAINS) {
    map[domain.id] = []
  }

  for (const perm of permissions) {
    const [domain] = perm.name.split('.')
    if (map[domain]) {
      map[domain].push(perm)
    } else {
      if (!map['other']) map['other'] = []
      map['other'].push(perm)
    }
  }

  const result: PermissionDomainGroup[] = PERMISSION_DOMAINS.map((domain) => ({
    id: domain.id,
    label: domain.label,
    description: domain.description,
    icon: domain.icon,
    permissions: map[domain.id] || [],
  }))

  if (map['other'] && map['other'].length > 0) {
    result.push({
      id: 'other',
      label: 'Other Permissions',
      description: 'Additional granular system permissions.',
      icon: 'Shield',
      permissions: map['other'],
    })
  }

  return result
}