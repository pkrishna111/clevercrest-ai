import { useCallback, useEffect, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { getCurrentUser } from '../../app/auth/authApi'
import { routePaths } from '../../app/router/routes'
import {
  acceptInvitation,
  acceptInvitationById,
  acceptInvitationErrorMessage,
  getInvitationDetails,
  getMyPendingInvitations,
  setActiveOrganizationId,
  type InvitationDetails,
  type PendingUserInvitation,
} from '../members/membersApi'

type RenderState =
  | { kind: 'idle' }
  | { kind: 'accepting' }
  | {
      kind: 'accepted'
      message: string
      organizationName: string
      roleName: string
    }
  | { kind: 'pending_invitations'; invitations: PendingUserInvitation[] }
  | { kind: 'signed_out'; details?: InvitationDetails | null }
  | { kind: 'error'; title: string; message: string }

const MISSING_TOKEN: RenderState = {
  kind: 'error',
  title: 'Link incomplete',
  message:
    'This invitation link is missing its token. Open the link from your invitation email again.',
}

/**
 * Public landing page for an emailed invitation link.
 *
 * The acceptance endpoint is deliberately not organization-scoped: the recipient
 * is by definition not yet a member of the inviting organization, so the backend
 * authenticates the caller alone and reads the organization from the invitation
 * itself. This page mirrors that — it never asks for an organization id, and it
 * never creates anything for a visitor who cannot prove control of the invited
 * address.
 *
 * A visitor without a session is asked to sign in or create an account with the
 * invitation token preserved.
 */
export function AcceptInvitationPage() {
  const [searchParams] = useSearchParams()
  const token = searchParams.get('token') ?? ''

  const [state, setState] = useState<RenderState>({ kind: 'idle' })

  const accept = useCallback(async (rawToken: string) => {
    if (rawToken.length === 0) {
      setState(MISSING_TOKEN)
      return
    }

    setState({ kind: 'accepting' })

    const currentUserResult = await getCurrentUser()

    if (currentUserResult.kind !== 'success') {
      const detailsResult = await getInvitationDetails(rawToken)
      if (detailsResult.kind === 'success') {
        setState({ kind: 'signed_out', details: detailsResult.details })
      } else if (detailsResult.kind === 'invalid') {
        setState({
          kind: 'error',
          title: 'Invitation no longer valid',
          message: detailsResult.message,
        })
      } else {
        setState({ kind: 'signed_out' })
      }
      return
    }

    const result = await acceptInvitation(rawToken)

    if (result.kind === 'success') {
      setActiveOrganizationId(result.accepted.organization_id)
      setState({
        kind: 'accepted',
        message: result.accepted.message,
        organizationName: result.accepted.organization_name,
        roleName: result.accepted.role_name,
      })
      return
    }

    setState({
      kind: 'error',
      title:
        result.kind === 'forbidden'
          ? 'Invitation not for this account'
          : result.kind === 'invalid'
            ? 'Invitation no longer valid'
            : 'Invitation could not be accepted',
      message:
        acceptInvitationErrorMessage(result) ??
        'The invitation could not be accepted.',
    })
  }, [])

  const acceptById = useCallback(async (invitationId: string) => {
    setState({ kind: 'accepting' })

    const result = await acceptInvitationById(invitationId)

    if (result.kind === 'success') {
      setActiveOrganizationId(result.accepted.organization_id)
      setState({
        kind: 'accepted',
        message: result.accepted.message,
        organizationName: result.accepted.organization_name,
        roleName: result.accepted.role_name,
      })
      return
    }

    setState({
      kind: 'error',
      title:
        result.kind === 'forbidden'
          ? 'Invitation not for this account'
          : result.kind === 'invalid'
            ? 'Invitation no longer valid'
            : 'Invitation could not be accepted',
      message:
        acceptInvitationErrorMessage(result) ??
        'The invitation could not be accepted.',
    })
  }, [])

  useEffect(() => {
    let cancelled = false

    void (async () => {
      const currentUserResult = await getCurrentUser()

      if (cancelled) return

      if (token.length > 0) {
        if (currentUserResult.kind === 'success') {
          await accept(token)
          return
        }

        const detailsResult = await getInvitationDetails(token)

        if (cancelled) return

        if (detailsResult.kind === 'success') {
          setState({ kind: 'signed_out', details: detailsResult.details })
        } else if (detailsResult.kind === 'invalid') {
          setState({
            kind: 'error',
            title: 'Invitation no longer valid',
            message: detailsResult.message,
          })
        } else {
          setState({ kind: 'signed_out' })
        }
        return
      }

      // No token in query param: if user is logged in, check for their pending invitations
      if (currentUserResult.kind === 'success') {
        const pendingResult = await getMyPendingInvitations()
        if (cancelled) return

        if (pendingResult.kind === 'success' && pendingResult.invitations.length > 0) {
          if (pendingResult.invitations.length === 1) {
            await acceptById(pendingResult.invitations[0].id)
            return
          }
          setState({
            kind: 'pending_invitations',
            invitations: pendingResult.invitations,
          })
          return
        }

        setState({
          kind: 'error',
          title: 'No pending invitations',
          message: 'You have no pending invitations to accept.',
        })
        return
      }

      setState(MISSING_TOKEN)
    })()

    return () => {
      cancelled = true
    }
  }, [accept, acceptById, token])

  return (
    <main className="accept-invitation-page">
      <section
        className="accept-invitation-panel"
        aria-labelledby="accept-invitation-title"
      >
        <div className="crest-divider" aria-hidden="true">
          <span />
          <span />
        </div>
        <p className="eyebrow">Organization</p>
        <h1 id="accept-invitation-title">Accept your invitation</h1>

        {state.kind === 'idle' && (
          <p className="members-hint" role="status" aria-live="polite">
            Checking your invitation…
          </p>
        )}

        {state.kind === 'accepting' && (
          <p className="members-hint" role="status" aria-live="polite">
            Accepting your invitation…
          </p>
        )}

        {state.kind === 'pending_invitations' && (
          <div>
            <p className="members-hint" role="status" aria-live="polite" style={{ marginBottom: '1rem' }}>
              You have {state.invitations.length} pending invitation{state.invitations.length === 1 ? '' : 's'}:
            </p>
            {state.invitations.map((inv) => (
              <div
                key={inv.id}
                className="members-notice members-notice-success"
                style={{ marginBottom: '1.25rem', textAlign: 'left' }}
              >
                <p className="eyebrow">{inv.organization_name}</p>
                <p>
                  You are invited to join <strong>{inv.organization_name}</strong> as <strong>{inv.role_name}</strong>.
                </p>
                <button
                  type="button"
                  className="members-button-primary"
                  onClick={() => void acceptById(inv.id)}
                  style={{ marginTop: '0.75rem', width: '100%' }}
                >
                  Accept invitation to {inv.organization_name}
                </button>
              </div>
            ))}
          </div>
        )}

        {state.kind === 'signed_out' && (
          <>
            {state.details ? (
              <div
                className="members-notice members-notice-success"
                role="status"
                aria-live="polite"
              >
                <p className="eyebrow">Invitation for {state.details.email}</p>
                <p>
                  You have been invited to join <strong>{state.details.organization_name}</strong> as <strong>{state.details.role_name}</strong>.
                </p>
              </div>
            ) : (
              <p className="members-hint">
                Sign in with the email address your invitation was sent to, or create an account to join the organization.
              </p>
            )}
            <div className="members-form-actions">
              <Link
                className="members-button-primary"
                to={`${routePaths.login}?invitation_token=${encodeURIComponent(token)}`}
              >
                Sign in
              </Link>
              <Link
                className="members-button-secondary"
                to={`${routePaths.register}?invitation_token=${encodeURIComponent(token)}`}
              >
                Create an account
              </Link>
            </div>
          </>
        )}

        {state.kind === 'accepted' && (
          <>
            <div
              className="members-notice members-notice-success"
              role="status"
              aria-live="polite"
            >
              <p className="eyebrow">Invitation accepted</p>
              <p>{state.message}</p>
            </div>
            <p className="members-hint">
              You joined {state.organizationName} as a {state.roleName}.
            </p>
            <div className="members-form-actions">
              <Link className="members-button-primary" to={routePaths.app}>
                Go to your workspace
              </Link>
            </div>
          </>
        )}

        {state.kind === 'error' && (
          <>
            <div
              className="members-notice members-notice-error"
              role="alert"
              aria-live="assertive"
            >
              <p className="eyebrow">{state.title}</p>
              <p>{state.message}</p>
            </div>
            <div className="members-form-actions">
              <Link className="members-button-secondary" to={routePaths.login}>
                Sign in
              </Link>
              <Link className="members-button-secondary" to={routePaths.app}>
                Go to your workspace
              </Link>
            </div>
          </>
        )}
      </section>
    </main>
  )
}

export default AcceptInvitationPage