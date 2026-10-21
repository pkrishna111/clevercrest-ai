import { useState, type FormEvent } from 'react'
import {
  invitationMutationErrorMessage,
  invitationStateLabel,
  validateInvitationEmail,
  type Invitation,
  type InvitationMutationResult,
} from '../membersApi'

export interface InviteMemberPanelProps {
  /** Roles the viewer may offer, from the RBAC roles endpoint. */
  roles: readonly { id: string; name: string; is_system: boolean }[]
  /** Invitations already outstanding or closed for this organization. */
  invitations: readonly Invitation[]
  submitting: boolean
  /** Result of the last submission, so the panel can state what happened. */
  result: InvitationMutationResult | null
  onSubmit: (input: { email: string; role_id: string }) => Promise<void>
  onRevoke: (invitationId: string) => void
  revokingInvitationId: string | null
}

/**
 * Invite form plus the organization's outstanding invitations.
 *
 * Roles come from the backend, so nothing about the role set is assumed here and
 * a custom role created in Roles & Permissions can be offered without a code
 * change. Addresses that already have a pending invitation are shown in the list
 * below instead of being hidden, because the duplicate rejection is something the
 * administrator needs to be able to resolve: revoke, then invite again.
 *
 * The panel never claims an invitation was sent unless the backend confirmed it.
 * A 503 means the invitation exists but its email did not go out, and that
 * distinction is stated rather than smoothed over.
 */
export function InviteMemberPanel({
  roles,
  invitations,
  submitting,
  result,
  onSubmit,
  onRevoke,
  revokingInvitationId,
}: InviteMemberPanelProps) {
  const [email, setEmail] = useState('')
  const [roleId, setRoleId] = useState('')
  const [touched, setTouched] = useState(false)

  const emailError = touched ? validateInvitationEmail(email) : null
  const roleError = touched && roleId.length === 0 ? 'Choose a role to offer.' : null
  const formInvalid = emailError !== null || roleError !== null

  const pending = invitations.filter(
    (invitation) => invitation.state === 'pending',
  )

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setTouched(true)

    if (validateInvitationEmail(email) !== null || roleId.length === 0) {
      return
    }

    await onSubmit({ email: email.trim(), role_id: roleId })

    // Only clear the form once the submission actually succeeded, so a refused
    // invitation can be corrected and retried without retyping the address.
    setEmail('')
    setRoleId('')
    setTouched(false)
  }

  return (
    <section
      className="foundation-card members-panel"
      aria-labelledby="members-invite-title"
    >
      <div className="stat-card-top">
        <span className="card-index">01</span>
        <p className="eyebrow">Invitation</p>
      </div>

      <h2 id="members-invite-title" className="stat-card-title">
        Invite a member
      </h2>
      <p className="members-hint">
        The invitee receives a single-use link by email. Accepting it creates or
        reactivates their membership with the role chosen here.
      </p>

      <form className="members-form" onSubmit={handleSubmit} noValidate>
        <div className="members-field">
          <label className="members-label" htmlFor="invite-email">
            Email address
          </label>
          <input
            id="invite-email"
            className="members-input"
            type="email"
            name="email"
            autoComplete="off"
            value={email}
            onChange={(event) => setEmail(event.target.value)}
            onBlur={() => setTouched(true)}
            disabled={submitting}
            aria-invalid={emailError !== null}
            aria-describedby={
              emailError !== null ? 'invite-email-error' : 'invite-email-hint'
            }
          />
          {emailError !== null ? (
            <p className="members-field-error" id="invite-email-error">
              {emailError}
            </p>
          ) : (
            <p className="members-hint" id="invite-email-hint">
              Use the work address the person already has, or will sign up with.
            </p>
          )}
        </div>

        <div className="members-field">
          <label className="members-label" htmlFor="invite-role">
            Role to offer
          </label>
          <select
            id="invite-role"
            className="members-role-select"
            value={roleId}
            onChange={(event) => setRoleId(event.target.value)}
            onBlur={() => setTouched(true)}
            disabled={submitting || roles.length === 0}
            aria-invalid={roleError !== null}
            aria-describedby={roleError !== null ? 'invite-role-error' : 'invite-role-hint'}
          >
            <option value="" disabled>
              {roles.length === 0 ? 'No roles available' : 'Select a role'}
            </option>
            {roles.map((role) => (
              <option key={role.id} value={role.id}>
                {role.name}
                {role.is_system ? '' : ' (custom)'}
              </option>
            ))}
          </select>
          {roleError !== null ? (
            <p className="members-field-error" id="invite-role-error">
              {roleError}
            </p>
          ) : (
            <p className="members-hint" id="invite-role-hint">
              The invited role is applied when the invitation is accepted. Only
              an organization owner may offer the owner role.
            </p>
          )}
        </div>

        <div className="members-form-actions">
          <button
            type="submit"
            className="members-button-primary"
            disabled={submitting || formInvalid || roles.length === 0}
          >
            {submitting ? 'Sending invitation…' : 'Send invitation'}
          </button>
        </div>
      </form>

      {result && result.kind === 'success' && (
        <div
          className="members-notice members-notice-success"
          role="status"
          aria-live="polite"
        >
          <p className="eyebrow">Invitation sent</p>
          <p>{result.message}</p>
        </div>
      )}

      {result && result.kind !== 'success' && (
        <div
          className="members-notice members-notice-error"
          role="alert"
          aria-live="assertive"
        >
          <p className="eyebrow">
            {result.kind === 'conflict'
              ? 'Invitation not sent'
              : result.kind === 'forbidden'
                ? 'Not permitted'
                : 'Invitation failed'}
          </p>
          <p>
            {invitationMutationErrorMessage(result) ??
              'The invitation could not be created.'}
          </p>
        </div>
      )}

      <div className="members-invitations">
        <h3 className="members-subheading">Invitations</h3>

        {invitations.length === 0 ? (
          <p className="members-hint">No invitations have been issued yet.</p>
        ) : (
          <ul className="members-invitation-list">
            {invitations.map((invitation) => (
              <li className="members-invitation" key={invitation.id}>
                <div className="members-invitation-body">
                  <p className="members-invitation-email">{invitation.email}</p>
                  <p className="members-hint">
                    {invitation.role_name}
                    {invitation.invited_by_email
                      ? ` · invited by ${invitation.invited_by_email}`
                      : ''}
                    {invitation.state === 'pending'
                      ? ` · expires ${invitation.expires_at.slice(0, 10)}`
                      : ''}
                  </p>
                </div>

                <div className="members-invitation-actions">
                  <span
                    className={`members-invitation-state members-invitation-state-${invitation.state}`}
                  >
                    {invitationStateLabel(invitation.state)}
                  </span>

                  {invitation.state === 'pending' && (
                    <button
                      type="button"
                      className="members-action members-action-danger"
                      onClick={() => onRevoke(invitation.id)}
                      disabled={revokingInvitationId === invitation.id}
                      aria-label={`Revoke the invitation for ${invitation.email}`}
                    >
                      {revokingInvitationId === invitation.id
                        ? 'Revoking…'
                        : 'Revoke'}
                    </button>
                  )}
                </div>
              </li>
            ))}
          </ul>
        )}

        {pending.length === 0 && invitations.length > 0 && (
          <p className="members-hint">
            There are no pending invitations. An address can be invited again
            once its previous invitation has been accepted, revoked or has expired.
          </p>
        )}
      </div>
    </section>
  )
}