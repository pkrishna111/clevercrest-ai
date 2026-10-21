import { useCallback, useEffect, useMemo, useState } from 'react'
import { getCurrentUser } from '../../app/auth/authApi'
import { InviteMemberPanel } from './components/InviteMemberPanel'
import { MemberTable, type LifecycleAction } from './components/MemberTable'
import {
  createInvitation,
  filterMembers,
  getInvitations,
  getMembers,
  getOrganizations,
  getRoles,
  resolveActiveOrganization,
  invitationMutationErrorMessage,
  memberMutationErrorMessage,
  revokeInvitation,
  updateMemberRole,
  updateMemberStatus,
  type Invitation,
  type InvitationMutationResult,
  type Member,
  type MembershipStatus,
  type OrganizationMembershipSummary,
  type RoleSummary,
} from './membersApi'

type MembersRenderState =
  | { kind: 'loading' }
  | { kind: 'forbidden'; message: string | null }
  | { kind: 'no_organization' }
  | { kind: 'not_found' }
  | { kind: 'error' }
  | { kind: 'success' }

interface LoadedData {
  organization: OrganizationMembershipSummary
  members: Member[]
  roles: RoleSummary[]
  invitations: Invitation[]
  /** User id of the signed-in viewer, for self-management detection. */
  currentUserId: string | null
  canManageMembers: boolean
}

type Notice =
  | { tone: 'success'; text: string }
  | { tone: 'error'; text: string }

type PendingStatus = { member: Member; status: LifecycleAction } | null

/** The owner system role is the one role a non-owner may not hand out. */
const OWNER_ROLE_NAME = 'owner'

/**
 * Organization member management.
 *
 * Reads `GET /organizations/{id}/members` and drives every change through the
 * member and invitation endpoints. The role list comes from the RBAC roles
 * endpoint, so system roles and any custom role created in Roles & Permissions
 * are both assignable without a code change here.
 *
 * Authorization is the backend's. This page never decides whether an action is
 * permitted from the data it happens to hold: a 403 or 409 is shown with the
 * server's own wording. Disabling a control is a convenience, not a boundary —
 * the last line of defence is always `require_permission` and the ownership
 * invariant on the server.
 */
export function MembersPage() {
  const [state, setState] = useState<MembersRenderState>({ kind: 'loading' })
  const [data, setData] = useState<LoadedData | null>(null)

  const [query, setQuery] = useState('')
  const [notice, setNotice] = useState<Notice | null>(null)

  const [savingMemberId, setSavingMemberId] = useState<string | null>(null)
  const [pendingStatus, setPendingStatus] = useState<PendingStatus>(null)
  const [statusSaving, setStatusSaving] = useState(false)

  const [inviting, setInviting] = useState(false)
  const [invitationResult, setInvitationResult] =
    useState<InvitationMutationResult | null>(null)
  const [revokingInvitationId, setRevokingInvitationId] = useState<string | null>(
    null,
  )

  const organizationId = data?.organization.id ?? null

  // Tenant discovery first, because every organization-scoped endpoint needs an
  // organization id and /auth/me deliberately carries none. Invitations and the
  // viewer's own identity are best-effort: a viewer may hold `members.view`
  // without `members.manage`, and that must degrade the invite panel rather than
  // blank the whole page.
  useEffect(() => {
    let cancelled = false

    void (async () => {
      const organizationsResult = await getOrganizations()

      if (cancelled) return

      if (organizationsResult.kind !== 'success') {
        setState({ kind: 'error' })
        return
      }

      const organization = resolveActiveOrganization(organizationsResult.organizations)

      if (!organization) {
        setState({ kind: 'no_organization' })
        return
      }

      const [membersResult, rolesResult, invitationsResult, currentUserResult] =
        await Promise.all([
          getMembers(organization.id),
          getRoles(organization.id),
          getInvitations(organization.id),
          getCurrentUser(),
        ])

      if (cancelled) return

      if (membersResult.kind === 'forbidden') {
        setState({ kind: 'forbidden', message: membersResult.message })
        return
      }

      if (membersResult.kind === 'not_found') {
        setState({ kind: 'not_found' })
        return
      }

      if (membersResult.kind !== 'success') {
        setState({ kind: 'error' })
        return
      }

      const canManageMembers =
        organization.role_is_system
          ? organization.role_name === 'owner' || organization.role_name === 'admin'
          : invitationsResult.kind === 'success'

      setData({
        organization,
        members: membersResult.members,
        roles: rolesResult.kind === 'success' ? rolesResult.roles : [],
        invitations:
          invitationsResult.kind === 'success' ? invitationsResult.invitations : [],
        currentUserId:
          currentUserResult.kind === 'success' ? currentUserResult.user.id : null,
        canManageMembers,
      })
      setState({ kind: 'success' })
    })()

    return () => {
      cancelled = true
    }
  }, [])

  /**
   * The viewer is an owner when the role their membership carries is the owner
   * *system* role. A custom role can never reuse a reserved name, so this is a
   * reliable signal, and it comes from the backend rather than a hardcoded
   * permission list.
   */
  const viewerIsOwner = useMemo(() => {
    if (!data) return false

    return (
      data.organization.role_is_system &&
      data.organization.role_name === OWNER_ROLE_NAME
    )
  }, [data])

  /**
   * Role ids this viewer may hand out. Excluding `owner` for a non-owner is a UI
   * affordance so the dropdown does not offer an action the backend will always
   * refuse; the server still enforces it.
   */
  const assignableRoleIds = useMemo<ReadonlySet<string>>(() => {
    if (!data) return new Set<string>()

    const assignable = new Set<string>()

    for (const role of data.roles) {
      if (!viewerIsOwner && role.name === OWNER_ROLE_NAME) {
        continue
      }

      assignable.add(role.id)
    }

    return assignable
  }, [data, viewerIsOwner])

  const visibleMembers = useMemo(
    () => (data ? filterMembers(data.members, query) : []),
    [data, query],
  )

  /** Replace one member in place from a mutation response. */
  const applyMember = useCallback((updated: Member) => {
    setData((current) => {
      if (!current) return current

      return {
        ...current,
        members: current.members.map((member) =>
          member.id === updated.id ? updated : member,
        ),
      }
    })
  }, [])

  async function handleRoleChange(member: Member, roleId: string) {
    if (!organizationId || roleId === member.role_id) return

    setSavingMemberId(member.id)
    setNotice(null)

    try {
      const result = await updateMemberRole(organizationId, member.id, roleId)
      const failure = memberMutationErrorMessage(result)

      if (failure !== null) {
        setNotice({ tone: 'error', text: failure })
        return
      }

      if (result.kind === 'success') {
        applyMember(result.member)
        setNotice({ tone: 'success', text: result.message })
      }
    } finally {
      setSavingMemberId(null)
    }
  }

  async function handleConfirmStatus() {
    if (!organizationId || !pendingStatus) return

    setStatusSaving(true)
    setNotice(null)

    try {
      const result = await updateMemberStatus(
        organizationId,
        pendingStatus.member.id,
        pendingStatus.status as MembershipStatus,
      )
      const failure = memberMutationErrorMessage(result)

      if (failure !== null) {
        setNotice({ tone: 'error', text: failure })
        return
      }

      if (result.kind === 'success') {
        applyMember(result.member)
        setNotice({ tone: 'success', text: result.message })
        setPendingStatus(null)
      }
    } finally {
      setStatusSaving(false)
    }
  }

  async function handleInvite(input: { email: string; role_id: string }) {
    if (!organizationId) return

    setInviting(true)
    setNotice(null)

    try {
      const result = await createInvitation(organizationId, input)

      setInvitationResult(result)

      const failure = invitationMutationErrorMessage(result)

      if (failure !== null) {
        setNotice({ tone: 'error', text: failure })
        return
      }

      if (result.kind === 'success') {
        setNotice({ tone: 'success', text: result.message })
        setData((current) =>
          current
            ? { ...current, invitations: [result.invitation, ...current.invitations] }
            : current,
        )
      }
    } finally {
      setInviting(false)
    }
  }

  async function handleRevokeInvitation(invitationId: string) {
    if (!organizationId) return

    setRevokingInvitationId(invitationId)
    setNotice(null)

    try {
      const result = await revokeInvitation(organizationId, invitationId)
      const failure = invitationMutationErrorMessage(result)

      if (failure !== null) {
        setNotice({ tone: 'error', text: failure })
        return
      }

      if (result.kind === 'success') {
        setInvitationResult(null)
        setNotice({ tone: 'success', text: result.message })
        setData((current) =>
          current
            ? {
                ...current,
                invitations: current.invitations.map((invitation) =>
                  invitation.id === result.invitation.id
                    ? result.invitation
                    : invitation,
                ),
              }
            : current,
        )
      }
    } finally {
      setRevokingInvitationId(null)
    }
  }

  const summary = useMemo(() => {
    if (!data) return ''

    const active = data.members.filter(
      (member) => member.membership_status === 'active',
    ).length
    const suspended = data.members.filter(
      (member) => member.membership_status === 'suspended',
    ).length
    const removed = data.members.length - active - suspended

    return `${data.members.length} members · ${active} active · ${suspended} suspended · ${removed} removed · ${data.roles.length} roles`
  }, [data])

  return (
    <section className="members-page" aria-labelledby="members-title">
      <header className="members-header">
        <div className="crest-divider" aria-hidden="true">
          <span />
          <span />
        </div>
        <p className="eyebrow">Organization</p>
        <h1 id="members-title" className="members-title">
          Members
        </h1>
        <p className="members-subheading">
          People with access to {data?.organization.name ?? 'this organization'}{' '}
          and the role each one holds. Removing a member keeps their record so
          their access can be restored later.
        </p>
      </header>

      {state.kind === 'loading' && (
        <p className="members-state" role="status" aria-live="polite">
          Loading members…
        </p>
      )}

      {state.kind === 'forbidden' && (
        <div
          className="members-state members-state-error"
          role="alert"
          aria-live="assertive"
        >
          <p className="eyebrow">Not permitted</p>
          <p>
            {state.message ??
              'Your membership does not carry the members.view permission, so the member list is not available to you.'}
          </p>
        </div>
      )}

      {state.kind === 'no_organization' && (
        <div className="members-state members-state-error" role="alert">
          <p className="eyebrow">No organization</p>
          <p>
            Your account is not an active member of any organization, so there
            are no members to manage.
          </p>
        </div>
      )}

      {state.kind === 'not_found' && (
        <div className="members-state members-state-error" role="alert">
          <p className="eyebrow">Unavailable</p>
          <p>
            That organization could not be found. Apply the latest database
            migrations, then return shortly.
          </p>
        </div>
      )}

      {state.kind === 'error' && (
        <div
          className="members-state members-state-error"
          role="alert"
          aria-live="assertive"
        >
          <p className="eyebrow">Unavailable</p>
          <p>
            Members could not be loaded. Return shortly or sign out if the issue
            continues.
          </p>
        </div>
      )}

      {state.kind === 'success' && data && (
        <>
          <div className="members-controls">
            <p className="members-summary">{summary}</p>

            <div className="members-search">
              <label className="members-label" htmlFor="members-search">
                Search members
              </label>
              <input
                id="members-search"
                className="members-input"
                type="search"
                value={query}
                onChange={(event) => setQuery(event.target.value)}
                placeholder="Name, email or role"
                aria-describedby="members-search-hint"
              />
              <p className="members-hint" id="members-search-hint">
                Filters the loaded members by name, email or role.
              </p>
            </div>
          </div>

          {notice && (
            <div
              className={`members-notice members-notice-${notice.tone}`}
              role={notice.tone === 'error' ? 'alert' : 'status'}
              aria-live={notice.tone === 'error' ? 'assertive' : 'polite'}
            >
              <p className="eyebrow">
                {notice.tone === 'error' ? 'Not applied' : 'Applied'}
              </p>
              <p>{notice.text}</p>
            </div>
          )}

          {data.members.length === 0 ? (
            <div className="members-empty">
              <p className="eyebrow">No members</p>
              <p>
                This organization has no members yet. Send an invitation below to
                add the first one.
              </p>
            </div>
          ) : visibleMembers.length === 0 ? (
            <div className="members-empty">
              <p className="eyebrow">No matches</p>
              <p>
                No member matches “{query.trim()}”. Clear the search to see all{' '}
                {data.members.length} members.
              </p>
            </div>
          ) : (
            <MemberTable
              members={visibleMembers}
              roles={data.roles}
              savingMemberId={savingMemberId}
              pendingStatus={pendingStatus}
              statusSaving={statusSaving}
              currentUserId={data.currentUserId}
              assignableRoleIds={assignableRoleIds}
              canManageMembers={data.canManageMembers}
              onRoleChange={handleRoleChange}
              onRequestStatus={(member, status) => setPendingStatus({ member, status })}
              onCancelStatus={() => setPendingStatus(null)}
              onConfirmStatus={handleConfirmStatus}
            />
          )}

          {data.canManageMembers && (
            <InviteMemberPanel
              roles={data.roles}
              invitations={data.invitations}
              submitting={inviting}
              result={invitationResult}
              onSubmit={handleInvite}
              onRevoke={handleRevokeInvitation}
              revokingInvitationId={revokingInvitationId}
            />
          )}

          <p className="members-footnote">
            You are viewing this as {data.organization.role_name} in{' '}
            {data.organization.name}. Role and status changes take effect on the
            member's next request.
          </p>
        </>
      )}
    </section>
  )
}

export default MembersPage