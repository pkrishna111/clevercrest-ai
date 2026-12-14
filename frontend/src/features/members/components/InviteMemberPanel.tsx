import { useState, type FormEvent } from 'react'
import {
  invitationMutationErrorMessage,
  validateInvitationEmail,
  type InvitationMutationResult,
} from '../membersApi'

export interface InviteMemberPanelProps {
  /** Roles the viewer may offer, from the RBAC roles endpoint. */
  roles: readonly { id: string; name: string; is_system: boolean }[]
  /** Departments available for primary assignment. */
  departments?: readonly { id: string; name: string }[]
  submitting: boolean
  /** Result of the last submission, so the panel can state what happened. */
  result: InvitationMutationResult | null
  onSubmit: (input: { email: string; role_id: string; department_id?: string | null }) => Promise<void>
  onCancel?: () => void
}

/**
 * Invite member form for use inside the Invite Member drawer.
 *
 * Dedicated strictly to creating invitations. The invitations list is
 * rendered separately in the Pending Invitations section on the Members page.
 */
export function InviteMemberPanel({
  roles,
  departments = [],
  submitting,
  result,
  onSubmit,
  onCancel,
}: InviteMemberPanelProps) {
  const [email, setEmail] = useState('')
  const [roleId, setRoleId] = useState('')
  const [departmentId, setDepartmentId] = useState('')
  const [touched, setTouched] = useState(false)

  const emailError = touched ? validateInvitationEmail(email) : null
  const roleError = touched && roleId.length === 0 ? 'Choose a role to offer.' : null
  const formInvalid = emailError !== null || roleError !== null

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setTouched(true)

    if (validateInvitationEmail(email) !== null || roleId.length === 0) {
      return
    }

    await onSubmit({
      email: email.trim(),
      role_id: roleId,
      department_id: departmentId ? departmentId : null,
    })

    // Reset fields upon successful submission
    setEmail('')
    setRoleId('')
    setDepartmentId('')
    setTouched(false)
  }

  return (
    <div className="members-invite-drawer-content">
      <p className="members-hint" style={{ marginTop: 0, marginBottom: 'var(--space-4)' }}>
        The invitee receives a single-use link by email. Accepting it creates or reactivates their membership with the role and department chosen below.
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
            placeholder="colleague@example.com"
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
              The invited role is applied when the invitation is accepted.
            </p>
          )}
        </div>

        <div className="members-field">
          <label className="members-label" htmlFor="invite-department">
            Primary department (optional)
          </label>
          <select
            id="invite-department"
            className="members-role-select"
            value={departmentId}
            onChange={(event) => setDepartmentId(event.target.value)}
            disabled={submitting}
          >
            <option value="">No department (unassigned)</option>
            {departments.map((dept) => (
              <option key={dept.id} value={dept.id}>
                {dept.name}
              </option>
            ))}
          </select>
          <p className="members-hint" id="invite-department-hint">
            The member will be assigned to this department as primary upon accepting the invitation.
          </p>
        </div>

        <div className="members-form-actions" style={{ display: 'flex', justifyContent: 'flex-end', gap: 'var(--space-3)', marginTop: 'var(--space-5)' }}>
          {onCancel && (
            <button
              type="button"
              className="cc-btn cc-btn-ghost cc-btn-md"
              onClick={onCancel}
              disabled={submitting}
            >
              Cancel
            </button>
          )}
          <button
            type="submit"
            className="cc-btn cc-btn-primary cc-btn-md"
            disabled={submitting || formInvalid || roles.length === 0}
          >
            {submitting ? 'Sending invitation…' : 'Send invitation'}
          </button>
        </div>
      </form>

      {result && result.kind !== 'success' && (
        <div
          className="members-notice members-notice-error"
          role="alert"
          aria-live="assertive"
          style={{ marginTop: 'var(--space-4)' }}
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
    </div>
  )
}

export default InviteMemberPanel
