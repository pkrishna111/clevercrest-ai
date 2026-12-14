/**
 * Members service boundary.
 *
 * This is the second organization-scoped module wired to a live backend. The
 * contracts are the member and invitation endpoints added in
 * `app/api/routes/members.py` and `app/api/routes/invitations.py`, plus tenant
 * discovery and the role list it already shares with Roles & Permissions:
 *
 *   GET   /organizations                                     — discover the tenant id
 *   GET   /organizations/{id}/roles                          — roles for the dropdown
 *   GET   /organizations/{id}/members                        — every membership
 *   PATCH /organizations/{id}/members/{member_id}/role        — assign a role
 *   PATCH /organizations/{id}/members/{member_id}/status      — activate/suspend/remove
 *   POST  /organizations/{id}/invitations                    — invite
 *   GET   /organizations/{id}/invitations                    — pending + closed
 *   POST  /organizations/{id}/invitations/{id}/revoke        — revoke
 *   POST  /organizations/invitations/accept                  — accept (public route)
 *
 * Conventions follow `rolesPermissionsApi.ts` and `authApi.ts`: every function
 * returns a discriminated union on `kind` and never throws, `credentials:
 * 'include'` carries the httpOnly auth cookie, and JSON is read with a type
 * assertion because the backend validates every response against a Pydantic
 * model.
 *
 * Forbidden results carry the server's own `detail` rather than a generic
 * string. The backend states the reason it refused — "You cannot change your
 * own role", "Only an organization owner can assign the owner role", "This is
 * the last active owner of the organization" — and those are exactly the
 * messages an administrator needs in order to understand which rule they hit.
 *
 * Role and membership state are the backend's to decide. This module never
 * infers an outcome: a mutation is reported as successful only when the server
 * confirmed it.
 *
 * Deliberately NOT implemented here, because the project plan does not require
 * them for this module:
 * - server-side search, filtering, sorting or pagination
 * - bulk actions
 * - a user-administration screen distinct from organization membership
 */

import {
  getActiveOrganizationId,
  getOrganizations,
  getRoles,
  resolveActiveOrganization,
  setActiveOrganizationId,
  type OrganizationMembershipSummary,
  type RoleSummary,
  type RolesResult,
} from '../roles-permissions/rolesPermissionsApi'

export {
  getActiveOrganizationId,
  getOrganizations,
  resolveActiveOrganization,
  setActiveOrganizationId,
}
export type { OrganizationMembershipSummary, RoleSummary, RolesResult }

const apiBaseUrl = (import.meta.env.VITE_API_BASE_URL as string | undefined)?.replace(/\/+$/, '') ?? 'http://localhost:8000'

// --- Types ------------------------------------------------------------------

/** The membership lifecycle, mirroring the backend's status enum exactly. */
export type MembershipStatus = 'active' | 'suspended' | 'removed'

export const MEMBERSHIP_STATUSES: readonly MembershipStatus[] = [
  'active',
  'suspended',
  'removed',
]

/** Derived invitation state. The backend computes it; it is never stored twice. */
export type InvitationState = 'pending' | 'accepted' | 'revoked' | 'expired'

/**
 * One organization membership.
 *
 * `id` is the **membership** id, not the user id: it is what the role and status
 * endpoints take, and what `user_id` is for when the account itself matters.
 */
export interface DepartmentAssignment {
  id: string
  name: string
  is_primary: boolean
}

export interface Member {
  id: string
  user_id: string
  email: string | null
  first_name: string
  last_name: string | null
  membership_status: MembershipStatus
  role_id: string
  role_name: string
  role_is_system: boolean
  joined_at: string
  is_email_verified: boolean | null
  department_id?: string | null
  department_name?: string | null
  departments?: DepartmentAssignment[]
}

/** A pending or closed invitation for this organization. */
export interface Invitation {
  id: string
  organization_id: string
  email: string
  role_id: string
  role_name: string
  role_is_system: boolean
  department_id?: string | null
  department_name?: string | null
  invited_by_user_id: string | null
  invited_by_email: string | null
  expires_at: string
  accepted_at: string | null
  revoked_at: string | null
  created_at: string
  state: InvitationState
}

export interface InvitationCreateInput {
  email: string
  role_id: string
  department_id?: string | null
}

export interface InvitationAccepted {
  message: string
  organization_id: string
  organization_name: string
  organization_slug: string
  role_id: string
  role_name: string
  membership_status: MembershipStatus
  joined_at: string
  membership_reactivated: boolean
}

export type PendingUserInvitation = {
  id: string
  organization_id: string
  organization_name: string
  organization_slug: string
  role_id: string
  role_name: string
  role_is_system: boolean
  invited_by_email: string | null
  expires_at: string
  created_at: string
}

export type PendingUserInvitationsResult =
  | { kind: 'success'; invitations: PendingUserInvitation[] }
  | { kind: 'unauthenticated' }
  | { kind: 'network' }
  | { kind: 'error'; status: number }

// --- Results ----------------------------------------------------------------

export type MembersResult =
  | { kind: 'success'; members: Member[] }
  | { kind: 'unauthenticated' }
  | { kind: 'forbidden'; status: number; message: string }
  | { kind: 'not_found' }
  | { kind: 'error'; status: number }
  | { kind: 'network' }

export type InvitationsResult =
  | { kind: 'success'; invitations: Invitation[] }
  | { kind: 'unauthenticated' }
  | { kind: 'forbidden'; status: number; message: string }
  | { kind: 'not_found' }
  | { kind: 'error'; status: number }
  | { kind: 'network' }

/** The outcome of a role assignment or a lifecycle transition. */
export type MemberMutationResult =
  | { kind: 'success'; message: string; member: Member }
  | { kind: 'unauthenticated' }
  | { kind: 'forbidden'; status: number; message: string }
  | { kind: 'not_found'; message: string }
  | { kind: 'conflict'; message: string }
  | { kind: 'validation'; message: string }
  | { kind: 'error'; status: number }
  | { kind: 'network' }

export type InvitationMutationResult =
  | { kind: 'success'; message: string; invitation: Invitation }
  | { kind: 'unauthenticated' }
  | { kind: 'forbidden'; status: number; message: string }
  | { kind: 'not_found'; message: string }
  | { kind: 'conflict'; message: string }
  | { kind: 'validation'; message: string }
  | { kind: 'unavailable'; message: string }
  | { kind: 'error'; status: number }
  | { kind: 'network' }

export type InvitationAcceptResult =
  | { kind: 'success'; accepted: InvitationAccepted }
  | { kind: 'unauthenticated' }
  | { kind: 'forbidden'; status: number; message: string }
  | { kind: 'invalid'; message: string }
  | { kind: 'validation'; message: string }
  | { kind: 'error'; status: number }
  | { kind: 'network' }

export interface InvitationDetails {
  organization_id: string
  organization_name: string
  email: string
  role_name: string
  role_is_system: boolean
  expires_at: string
}

export type InvitationDetailsResult =
  | { kind: 'success'; details: InvitationDetails }
  | { kind: 'invalid'; message: string }
  | { kind: 'not_found' }
  | { kind: 'error'; status: number }
  | { kind: 'network' }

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

// --- Members ----------------------------------------------------------------

/**
 * Load every membership in the organization, including suspended and removed
 * ones. Removal is a soft operation, so a removed member still has a row and an
 * administrator has to be able to see them in order to reactivate.
 */
export interface GetMembersOptions {
  query?: string
  department_id?: string
  status?: string
}

export async function getMembers(
  organizationId: string,
  options?: GetMembersOptions,
): Promise<MembersResult> {
  try {
    const params = new URLSearchParams()
    if (options?.query && options.query.trim()) {
      params.set('search', options.query.trim())
    }
    if (options?.department_id && options.department_id !== 'all') {
      params.set('department_id', options.department_id)
    }
    if (options?.status && options.status !== 'all') {
      params.set('status', options.status)
    }
    const qs = params.toString() ? `?${params.toString()}` : ''

    const response = await fetch(
      `${apiBaseUrl}/organizations/${organizationId}/members${qs}`,
      {
        method: 'GET',
        credentials: 'include',
        headers: { Accept: 'application/json' },
      },
    )

    if (response.ok) {
      const body = await readJson<{ members: Member[] }>(response)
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
      return { kind: 'not_found' }
    }

    return { kind: 'error', status: response.status }
  } catch {
    return { kind: 'network' }
  }
}

async function sendMemberMutation(
  organizationId: string,
  memberId: string,
  path: 'role' | 'status' | 'department',
  body: Record<string, unknown>,
): Promise<MemberMutationResult> {
  try {
    const response = await fetch(
      `${apiBaseUrl}/organizations/${organizationId}/members/${memberId}/${path}`,
      {
        method: 'PATCH',
        credentials: 'include',
        headers: jsonHeaders(),
        body: JSON.stringify(body),
      },
    )

    if (response.ok) {
      const payload = await readJson<{ message: string; member: Member }>(response)
      return { kind: 'success', message: payload.message, member: payload.member }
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

/**
 * Assign an organization role to a member.
 *
 * The backend owns every restriction here: whether the role belongs to this
 * organization, whether the caller may hand out the owner role, and whether the
 * change would leave the organization without an active owner. A 403 or 409 is
 * surfaced with the server's wording rather than being retried or worked around.
 */
export function updateMemberRole(
  organizationId: string,
  memberId: string,
  roleId: string,
): Promise<MemberMutationResult> {
  return sendMemberMutation(organizationId, memberId, 'role', { role_id: roleId })
}

/**
 * Move a member between active, suspended and removed.
 *
 * `removed` is a status change, not a deletion: the membership row survives so
 * the member can be reactivated later with their original join date intact.
 */
export function updateMemberStatus(
  organizationId: string,
  memberId: string,
  status: MembershipStatus,
): Promise<MemberMutationResult> {
  return sendMemberMutation(organizationId, memberId, 'status', { status })
}

/**
 * Assign a member to a primary department, or unassign them by passing null.
 */
export function updateMemberDepartment(
  organizationId: string,
  memberId: string,
  departmentId: string | null,
): Promise<MemberMutationResult> {
  return sendMemberMutation(organizationId, memberId, 'department', { department_id: departmentId })
}

// --- Invitations ------------------------------------------------------------

/**
 * Invite an email address into the organization with a chosen role.
 *
 * The raw acceptance token is not part of any response: the backend delivers it
 * by email and stores only its hash, so a success here genuinely means the email
 * was handed to the SMTP service, not merely that a row was written.
 */
export async function createInvitation(
  organizationId: string,
  input: InvitationCreateInput,
): Promise<InvitationMutationResult> {
  try {
    const response = await fetch(
      `${apiBaseUrl}/organizations/${organizationId}/invitations`,
      {
        method: 'POST',
        credentials: 'include',
        headers: jsonHeaders(),
        body: JSON.stringify({
          email: input.email,
          role_id: input.role_id,
          department_id: input.department_id || null,
        }),
      },
    )

    if (response.ok) {
      const payload = await readJson<{
        message: string
        invitation: Invitation
      }>(response)
      return {
        kind: 'success',
        message: payload.message,
        invitation: payload.invitation,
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
      return { kind: 'not_found', message: await readErrorMessage(response) }
    }

    // A duplicate live invitation, or an address that is already an active
    // member, is a conflict the administrator can act on.
    if (response.status === 409) {
      return { kind: 'conflict', message: await readErrorMessage(response) }
    }

    if (response.status === 422) {
      return { kind: 'validation', message: await readErrorMessage(response) }
    }

    // 503 means the invitation was recorded but its email could not be sent.
    if (response.status === 503) {
      return { kind: 'unavailable', message: await readErrorMessage(response) }
    }

    return { kind: 'error', status: response.status }
  } catch {
    return { kind: 'network' }
  }
}

/** Load every invitation issued in this organization, newest first. */
export async function getInvitations(
  organizationId: string,
): Promise<InvitationsResult> {
  try {
    const response = await fetch(
      `${apiBaseUrl}/organizations/${organizationId}/invitations`,
      {
        method: 'GET',
        credentials: 'include',
        headers: { Accept: 'application/json' },
      },
    )

    if (response.ok) {
      const body = await readJson<{ invitations: Invitation[] }>(response)
      return { kind: 'success', invitations: body.invitations }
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

/** Revoke a pending invitation so its emailed link can never be accepted. */
export async function revokeInvitation(
  organizationId: string,
  invitationId: string,
): Promise<InvitationMutationResult> {
  try {
    const response = await fetch(
      `${apiBaseUrl}/organizations/${organizationId}/invitations/${invitationId}/revoke`,
      {
        method: 'POST',
        credentials: 'include',
        headers: jsonHeaders(),
        body: JSON.stringify({}),
      },
    )

    if (response.ok) {
      const payload = await readJson<{
        message: string
        invitation: Invitation
      }>(response)
      return {
        kind: 'success',
        message: payload.message,
        invitation: payload.invitation,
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

/**
 * Inspect invitation details using a raw token without requiring an active session.
 */
export async function getInvitationDetails(
  token: string,
): Promise<InvitationDetailsResult> {
  try {
    const response = await fetch(
      `${apiBaseUrl}/organizations/invitations/details?token=${encodeURIComponent(token)}`,
      {
        method: 'GET',
        headers: { Accept: 'application/json' },
      },
    )

    if (response.ok) {
      const payload = await readJson<InvitationDetails>(response)
      return { kind: 'success', details: payload }
    }

    if (response.status === 400) {
      return { kind: 'invalid', message: await readErrorMessage(response) }
    }

    if (response.status === 404) {
      return { kind: 'not_found' }
    }

    return { kind: 'error', status: response.status }
  } catch {
    return { kind: 'network' }
  }
}

/**
 * Accept an invitation using the raw token from the emailed link.
 *
 * This is the only endpoint in the module that is not organization-scoped: the
 * recipient cannot be a member of the inviting organization yet, so the backend
 * authenticates the caller alone and reads the organization from the invitation.
 */
export async function acceptInvitation(
  token: string,
): Promise<InvitationAcceptResult> {
  try {
    const response = await fetch(
      `${apiBaseUrl}/organizations/invitations/accept`,
      {
        method: 'POST',
        credentials: 'include',
        headers: jsonHeaders(),
        body: JSON.stringify({ token }),
      },
    )

    if (response.ok) {
      const payload = await readJson<InvitationAccepted>(response)
      return { kind: 'success', accepted: payload }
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

    // 400 covers an unknown, expired, revoked or already-accepted token.
    if (response.status === 400) {
      return { kind: 'invalid', message: await readErrorMessage(response) }
    }

    if (response.status === 422) {
      return { kind: 'validation', message: await readErrorMessage(response) }
    }

    return { kind: 'error', status: response.status }
  } catch {
    return { kind: 'network' }
  }
}

/**
 * Fetch all pending, unexpired invitations addressed to the current user's email.
 */
export async function getMyPendingInvitations(): Promise<PendingUserInvitationsResult> {
  try {
    const response = await fetch(`${apiBaseUrl}/organizations/invitations/my-pending`, {
      method: 'GET',
      credentials: 'include',
      headers: { Accept: 'application/json' },
    })

    if (response.ok) {
      const payload = await readJson<{ invitations: PendingUserInvitation[] }>(response)
      return { kind: 'success', invitations: payload.invitations }
    }

    if (response.status === 401) {
      return { kind: 'unauthenticated' }
    }

    return { kind: 'error', status: response.status }
  } catch {
    return { kind: 'network' }
  }
}

/**
 * Accept a pending invitation by ID for an authenticated user with verified email.
 */
export async function acceptInvitationById(
  invitationId: string,
): Promise<InvitationAcceptResult> {
  try {
    const response = await fetch(
      `${apiBaseUrl}/organizations/invitations/${invitationId}/accept`,
      {
        method: 'POST',
        credentials: 'include',
        headers: jsonHeaders(),
      },
    )

    if (response.ok) {
      const payload = await readJson<InvitationAccepted>(response)
      return { kind: 'success', accepted: payload }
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

    if (response.status === 400) {
      return { kind: 'invalid', message: await readErrorMessage(response) }
    }

    if (response.status === 422) {
      return { kind: 'validation', message: await readErrorMessage(response) }
    }

    return { kind: 'error', status: response.status }
  } catch {
    return { kind: 'network' }
  }
}

// --- Presentation helpers ---------------------------------------------------

/**
 * Validate an invitee address the way the backend does, so feedback is immediate
 * rather than arriving as a round-trip 422.
 */
export function validateInvitationEmail(email: string): string | null {
  const trimmed = email.trim()

  if (trimmed.length === 0) {
    return 'Email address is required.'
  }

  if (trimmed.length > 320) {
    return 'Email address cannot exceed 320 characters.'
  }

  if (!/^[^@\s]+@[^@\s.]+(\.[^@\s.]+)+$/.test(trimmed)) {
    return 'Enter a valid email address.'
  }

  return null
}

/**
 * Narrow a member list against a free-text query.
 *
 * Client-side only: the member endpoint takes no search parameters, and adding a
 * first query-parameter contract to this API is out of scope for this module.
 * Matches first name, last name, email and role name, case-insensitively.
 */
export function filterMembers(
  members: readonly Member[],
  query: string,
): Member[] {
  const needle = query.trim().toLowerCase()

  if (needle.length === 0) {
    return [...members]
  }

  return members.filter((member) => {
    const haystack = [
      member.first_name,
      member.last_name ?? '',
      member.email ?? '',
      member.role_name,
    ]

    return haystack.some((value) => Boolean(value && value.toLowerCase().includes(needle)))
  })
}

/** A member's display name, tolerating a missing last name. */
export function memberDisplayName(member: Member): string {
  return `${member.first_name} ${member.last_name ?? ''}`.trim() || (member.email ?? 'Colleague')
}

/**
 * Whether a member row is the signed-in user.
 *
 * The backend refuses self-management on every mutation ("You cannot change your
 * own role", "You cannot change your own membership status"). Rather than let an
 * administrator discover that by clicking, the row is marked and its controls
 * are disabled here. The comparison is on `user_id`, which `/auth/me` provides;
 * email would work too but is not a unique identifier across a tenant.
 *
 * A null `currentUserId` means the identity is not known yet, in which case the
 * caller is treated as *not* self and the backend remains the authority.
 */
export function isSelf(
  member: Member,
  currentUserId: string | null,
): boolean {
  return currentUserId !== null && member.user_id === currentUserId
}

/**
 * Format an ISO timestamp for display.
 *
 * `joined_at` is the membership creation time and is preserved across removal
 * and reactivation, so it answers "when did this person first join" rather than
 * "when was this row last touched".
 */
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

/** A readable label for an invitation's derived state. */
export function invitationStateLabel(state: InvitationState): string {
  switch (state) {
    case 'pending':
      return 'Pending'
    case 'accepted':
      return 'Accepted'
    case 'revoked':
      return 'Revoked'
    case 'expired':
      return 'Expired'
  }
}

/**
 * Turn a role or lifecycle result into the message to show, or null on success.
 *
 * 403 and 409 keep the server's own wording: those responses explain a real
 * business rule (self-management, owner assignment, the last active owner) and
 * replacing them with a generic string would hide the reason.
 */
export function memberMutationErrorMessage(
  result: MemberMutationResult,
): string | null {
  switch (result.kind) {
    case 'success':
      return null
    case 'forbidden':
    case 'not_found':
    case 'conflict':
    case 'validation':
      return result.message
    case 'unauthenticated':
      return 'Your session has ended. Sign in again to continue.'
    case 'network':
      return 'The server could not be reached. Check your connection and try again.'
    case 'error':
      return `The request failed with status ${result.status}.`
  }
}

export function invitationMutationErrorMessage(
  result: InvitationMutationResult,
): string | null {
  switch (result.kind) {
    case 'success':
      return null
    case 'forbidden':
    case 'not_found':
    case 'conflict':
    case 'validation':
    case 'unavailable':
      return result.message
    case 'unauthenticated':
      return 'Your session has ended. Sign in again to continue.'
    case 'network':
      return 'The server could not be reached. Check your connection and try again.'
    case 'error':
      return `The request failed with status ${result.status}.`
  }
}

export function acceptInvitationErrorMessage(
  result: InvitationAcceptResult,
): string | null {
  switch (result.kind) {
    case 'success':
      return null
    case 'forbidden':
    case 'invalid':
    case 'validation':
      return result.message
    case 'unauthenticated':
      return 'Sign in to accept this invitation.'
    case 'network':
      return 'The server could not be reached. Check your connection and try again.'
    case 'error':
      return `The request failed with status ${result.status}.`
  }
}

export { getRoles }