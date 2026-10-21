import { useCallback, useEffect, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { routePaths } from '../../app/router/routes'
import { StatusChip } from '../../components/ui/StatusChip'
import { FileText, Eye, Download } from 'lucide-react'
import { getDocumentVersionContentUrl } from '../../app/documents/documentsApi'
import {
  getOrganizations,
  resolveActiveOrganization,
} from '../roles-permissions/rolesPermissionsApi'
import {
  claimApprovalReview,
  getApprovalItem,
  publishDocumentVersion,
  submitReviewDecision,
  type ApprovalQueueItem,
  type CurrentReviewDetails,
  type VersionDetails,
} from './approvalQueueApi'
import { useAuth } from '../../app/auth/useAuth'

type ApprovalReviewRenderState =
  | { kind: 'loading' }
  | {
      kind: 'success'
      item: ApprovalQueueItem
      currentReview?: CurrentReviewDetails | null
      versionDetails?: VersionDetails | null
    }
  | { kind: 'not_found' }
  | { kind: 'error'; message?: string }

function formatDate(iso?: string | null): string {
  if (!iso) return 'None'
  try {
    return new Date(iso).toLocaleDateString(undefined, {
      day: 'numeric',
      month: 'short',
      year: 'numeric',
    })
  } catch {
    return iso
  }
}

function formatDateTime(iso?: string | null): string {
  if (!iso) return 'None'
  try {
    return new Date(iso).toLocaleString(undefined, {
      day: 'numeric',
      month: 'short',
      year: 'numeric',
      hour: '2-digit',
      minute: '2-digit',
    })
  } catch {
    return iso
  }
}

export function ApprovalReviewPage() {
  const { documentId } = useParams<{ documentId: string }>()
  const [loaded, setLoaded] = useState<{
    documentId: string
    state: ApprovalReviewRenderState
  } | null>(null)

  const [decisionComment, setDecisionComment] = useState('')
  const [submittingAction, setSubmittingAction] = useState<string | null>(null)
  const [actionSuccessMessage, setActionSuccessMessage] = useState<string | null>(null)
  const [actionErrorMessage, setActionErrorMessage] = useState<string | null>(null)
  const [activeOrgId, setActiveOrgId] = useState<string>('')

  const loadItem = useCallback(async (docId: string) => {
    void (async () => {
      const orgsRes = await getOrganizations()
      if (orgsRes.kind === 'success' && orgsRes.organizations.length > 0) {
        const active = resolveActiveOrganization(orgsRes.organizations)
        if (active) setActiveOrgId(active.id)
      }
    })()

    const result = await getApprovalItem(docId)
    let next: ApprovalReviewRenderState
    if (result.kind === 'success') {
      next = {
        kind: 'success',
        item: result.item,
        currentReview: result.currentReview,
        versionDetails: result.versionDetails,
      }
    } else if (result.kind === 'not_found') {
      next = { kind: 'not_found' }
    } else {
      next = { kind: 'error', message: result.kind === 'forbidden' ? result.message : undefined }
    }
    setLoaded({ documentId: docId, state: next })
  }, [])

  useEffect(() => {
    if (!documentId) return
    let cancelled = false
    void (async () => {
      await loadItem(documentId)
      if (cancelled) return
    })()
    return () => {
      cancelled = true
    }
  }, [documentId, loadItem])

  const { currentUser } = useAuth()

  const state: ApprovalReviewRenderState = !documentId
    ? { kind: 'not_found' }
    : loaded && loaded.documentId === documentId
      ? loaded.state
      : { kind: 'loading' }

  const isSelfReview = Boolean(
    currentUser &&
      state.kind === 'success' &&
      (state.currentReview?.requesterId === currentUser.id ||
        state.item.requesterId === currentUser.id),
  )

  const handleClaim = async () => {
    if (!documentId) return
    setSubmittingAction('claim')
    setActionErrorMessage(null)
    setActionSuccessMessage(null)

    const res = await claimApprovalReview(documentId)
    setSubmittingAction(null)

    if (res.kind === 'success') {
      setActionSuccessMessage(res.message)
      void loadItem(documentId)
    } else {
      setActionErrorMessage(res.message)
    }
  }

  const handleDecision = async (action: 'approve' | 'reject' | 'request_revision') => {
    if (!documentId) return
    setActionErrorMessage(null)
    setActionSuccessMessage(null)

    const trimmedComment = decisionComment.trim()
    if ((action === 'reject' || action === 'request_revision') && trimmedComment.length < 5) {
      setActionErrorMessage(
        'A substantive reason (at least 5 characters) is required when rejecting or requesting revisions.',
      )
      return
    }

    setSubmittingAction(action)
    const res = await submitReviewDecision(documentId, action, trimmedComment || undefined)
    setSubmittingAction(null)

    if (res.kind === 'success') {
      setActionSuccessMessage(res.message)
      setDecisionComment('')
      void loadItem(documentId)
    } else {
      setActionErrorMessage(res.message)
    }
  }

  const handlePublish = async () => {
    if (!documentId) return
    setSubmittingAction('publish')
    setActionErrorMessage(null)
    setActionSuccessMessage(null)

    const res = await publishDocumentVersion(documentId)
    setSubmittingAction(null)

    if (res.kind === 'success') {
      setActionSuccessMessage(res.message)
      void loadItem(documentId)
    } else {
      setActionErrorMessage(res.message)
    }
  }

  return (
    <section className="approval-review-page" aria-labelledby="approval-review-title">
      <nav className="approval-review-back" aria-label="Breadcrumb">
        <Link to={routePaths.approvalQueue}>← Approval queue</Link>
      </nav>

      {state.kind === 'loading' && (
        <p className="approval-review-state" role="status" aria-live="polite">
          Loading document for review…
        </p>
      )}

      {state.kind === 'not_found' && (
        <div className="approval-review-state approval-review-state-empty" role="status" aria-live="polite">
          <p className="eyebrow">Not awaiting review</p>
          <p>
            This document is not currently in the approval queue. It may already have been approved,
            rejected, or unpublished.
          </p>
          <Link className="approval-review-state-link" to={routePaths.approvalQueue}>
            Return to the approval queue
          </Link>
        </div>
      )}

      {state.kind === 'error' && (
        <div className="approval-review-state approval-review-state-error" role="alert" aria-live="assertive">
          <p className="eyebrow">Unavailable</p>
          <p>
            {state.message ||
              'This document could not be loaded for review. Please check your permissions and active organization.'}
          </p>
        </div>
      )}

      {state.kind === 'success' && (
        <>
          <header className="approval-review-header">
            <div className="crest-divider" aria-hidden="true"><span /><span /></div>
            <p className="eyebrow">Operations</p>
            <div className="approval-review-title-row">
              <h1 id="approval-review-title" className="approval-review-title">
                {state.item.documentName}
              </h1>
              <StatusChip status={state.item.status} />
            </div>
            <p className="approval-review-subheading">
              Governance review console. Evaluate this document against organizational knowledge
              standards. Decisions made here update document state, create audit records, and
              determine retrieval eligibility.
            </p>
          </header>

          {actionSuccessMessage && (
            <div className="approval-banner approval-banner-success" role="status">
              <p className="eyebrow">Confirmed</p>
              <p>{actionSuccessMessage}</p>
            </div>
          )}

          {actionErrorMessage && (
            <div className="approval-banner approval-banner-error" role="alert">
              <p className="eyebrow">Action blocked</p>
              <p>{actionErrorMessage}</p>
            </div>
          )}

          <div className="approval-review-grid">
            <section className="foundation-card approval-review-information" aria-labelledby="approval-information-title">
              <div className="stat-card-top">
                <span className="card-index">01</span>
                <p className="eyebrow">Submitted document</p>
              </div>
              <h2 id="approval-information-title" className="stat-card-title">Document information</h2>
              <dl className="approval-review-rows">
                <div className="approval-review-row">
                  <dt>File type</dt>
                  <dd>{state.item.fileType}</dd>
                </div>
                <div className="approval-review-row">
                  <dt>Version</dt>
                  <dd>{state.item.version}</dd>
                </div>
                <div className="approval-review-row">
                  <dt>Uploader</dt>
                  <dd>{state.item.uploaderName}</dd>
                </div>
                <div className="approval-review-row">
                  <dt>Collection</dt>
                  <dd>
                    <Link
                      className="approval-queue-collection-link"
                      to={`${routePaths.collections}/${state.item.collectionId}`}
                    >
                      {state.item.collectionName}
                    </Link>
                  </dd>
                </div>
                <div className="approval-review-row">
                  <dt>Upload date</dt>
                  <dd>{formatDate(state.item.uploadedAt)}</dd>
                </div>
                <div className="approval-review-row">
                  <dt>Submitted</dt>
                  <dd>{formatDate(state.item.submittedAt)}</dd>
                </div>
                <div className="approval-review-row">
                  <dt>Reviewer</dt>
                  <dd>
                    {state.item.reviewerName ?? (
                      <span>
                        Not yet assigned{' '}
                        <button
                          type="button"
                          className="approval-button-secondary"
                          style={{ minHeight: '1.875rem', padding: '0 0.75rem', fontSize: '0.8125rem', marginLeft: '0.5rem' }}
                          onClick={handleClaim}
                          disabled={submittingAction === 'claim' || isSelfReview}
                          title={isSelfReview ? 'Requesters cannot claim or review their own submissions' : undefined}
                        >
                          {submittingAction === 'claim' ? 'Claiming…' : 'Claim'}
                        </button>
                      </span>
                    )}
                  </dd>
                </div>
                {state.currentReview?.submissionComment && (
                  <div className="approval-review-row">
                    <dt>Submission note</dt>
                    <dd>{state.currentReview.submissionComment}</dd>
                  </div>
                )}
                <div className="approval-review-row">
                  <dt>Status</dt>
                  <dd>
                    <StatusChip status={state.item.status} />
                  </dd>
                </div>
              </dl>
              <div style={{ marginTop: '1.25rem', paddingTop: '1rem', borderTop: '1px solid var(--color-border)', display: 'flex', flexWrap: 'wrap', gap: '0.75rem' }}>
                <Link
                  to={`${routePaths.documents}/${state.item.documentId}`}
                  className="approval-button-secondary"
                  style={{ display: 'inline-flex', alignItems: 'center', gap: '0.4rem', textDecoration: 'none', minHeight: '2rem', padding: '0 0.875rem', fontSize: '0.8125rem' }}
                >
                  <FileText size={15} />
                  <span>View document details →</span>
                </Link>
                {(state.currentReview?.versionId || state.versionDetails?.id || state.item.versionId) && activeOrgId && (
                  <>
                    <a
                      href={getDocumentVersionContentUrl(
                        activeOrgId,
                        state.item.documentId,
                        state.currentReview?.versionId || state.versionDetails?.id || state.item.versionId!,
                        false,
                      )}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="approval-button-secondary"
                      style={{ display: 'inline-flex', alignItems: 'center', gap: '0.4rem', textDecoration: 'none', minHeight: '2rem', padding: '0 0.875rem', fontSize: '0.8125rem' }}
                    >
                      <Eye size={15} />
                      <span>View submitted file</span>
                    </a>
                    <a
                      href={getDocumentVersionContentUrl(
                        activeOrgId,
                        state.item.documentId,
                        state.currentReview?.versionId || state.versionDetails?.id || state.item.versionId!,
                        true,
                      )}
                      download
                      target="_blank"
                      rel="noopener noreferrer"
                      className="approval-button-secondary"
                      style={{ display: 'inline-flex', alignItems: 'center', gap: '0.4rem', textDecoration: 'none', minHeight: '2rem', padding: '0 0.875rem', fontSize: '0.8125rem' }}
                    >
                      <Download size={15} />
                      <span>Download version</span>
                    </a>
                  </>
                )}
              </div>
            </section>

            <section className="foundation-card approval-review-history" aria-labelledby="approval-history-title">
              <div className="stat-card-top">
                <span className="card-index">02</span>
                <p className="eyebrow">Approval history</p>
              </div>
              <h2 id="approval-history-title" className="stat-card-title">Recorded audit events</h2>
              <p className="approval-review-note">
                Immutable governance audit trail for this document version.
              </p>
              {state.item.approvalHistory.length === 0 ? (
                <p className="approval-review-empty">No review events have been recorded.</p>
              ) : (
                <ol className="approval-history-list" aria-label="Approval history">
                  {state.item.approvalHistory.map((event) => (
                    <li key={event.id} className="approval-history-item">
                      <div className="approval-history-head">
                        <p className="approval-history-action">
                          {event.action.replace('_', ' ').toUpperCase()}
                        </p>
                        <p className="approval-history-time">{formatDateTime(event.occurredAt)}</p>
                      </div>
                      <p className="approval-history-actor">{event.actorName}</p>
                      {event.comment && (
                        <p className="approval-history-comment">{`"${event.comment}"`}</p>
                      )}
                    </li>
                  ))}
                </ol>
              )}
            </section>
          </div>

          <section className="foundation-card approval-review-decision" aria-labelledby="approval-decision-title">
            <div className="stat-card-top">
              <span className="card-index">03</span>
              <p className="eyebrow">Review decision</p>
            </div>
            <h2 id="approval-decision-title" className="stat-card-title">Decide on document</h2>

            {isSelfReview ? (
              <div className="collections-notice collections-notice-error" role="alert" style={{ marginTop: 'var(--space-4)' }}>
                <p className="eyebrow">Separation of Duties Enforced</p>
                <p>
                  You submitted this document for governance approval. In accordance with organizational
                  compliance and separation-of-duties rules, requesters cannot claim, approve, reject,
                  or request revisions on their own submissions. Another authorized reviewer must evaluate this document.
                </p>
              </div>
            ) : state.item.status === 'approved' ? (
              <div style={{ marginTop: 'var(--space-4)' }}>
                <p style={{ color: 'var(--color-ink)', fontWeight: 600 }}>
                  This document version has been approved.
                </p>
                <p className="approval-review-note">
                  It meets organization quality requirements. You can publish this version so it
                  becomes active organizational knowledge.
                </p>
                <div className="approval-review-buttons">
                  <button
                    type="button"
                    className="approval-button-primary"
                    onClick={handlePublish}
                    disabled={submittingAction === 'publish'}
                  >
                    {submittingAction === 'publish' ? 'Publishing…' : 'Publish version'}
                  </button>
                </div>
              </div>
            ) : state.item.status === 'published' ? (
              <div style={{ marginTop: 'var(--space-4)' }}>
                <p style={{ color: 'var(--color-brand)', fontWeight: 600 }}>
                  This document version is published and active.
                </p>
                <p className="approval-review-note">
                  Published versions are eligible for organizational knowledge queries and AI processing.
                </p>
              </div>
            ) : state.item.status === 'rejected' ? (
              <div style={{ marginTop: 'var(--space-4)' }}>
                <p style={{ color: 'var(--color-critical)', fontWeight: 600 }}>
                  This document version was rejected.
                </p>
                {state.currentReview?.decisionComment && (
                  <p className="approval-history-comment" style={{ marginTop: 'var(--space-2)' }}>
                    {`Reviewer feedback: "${state.currentReview.decisionComment}"`}
                  </p>
                )}
                <p className="approval-review-note" style={{ marginTop: 'var(--space-3)' }}>
                  A replacement version must be uploaded to address feedback before resubmitting.
                </p>
              </div>
            ) : state.item.status === 'revision_requested' ? (
              <div style={{ marginTop: 'var(--space-4)' }}>
                <p style={{ color: 'var(--color-clay)', fontWeight: 600 }}>
                  Revisions have been requested from the uploader.
                </p>
                {state.currentReview?.decisionComment && (
                  <p className="approval-history-comment" style={{ marginTop: 'var(--space-2)' }}>
                    {`Required changes: "${state.currentReview.decisionComment}"`}
                  </p>
                )}
                <p className="approval-review-note" style={{ marginTop: 'var(--space-3)' }}>
                  The uploader can revise metadata or replace the document file before resubmitting.
                </p>
              </div>
            ) : (
              <>
                <p className="approval-review-note">
                  Approve to permit publication, reject if unsuitable, or request revisions.
                  Rejections and revision requests require an explanatory comment (minimum 5 characters).
                </p>

                <label htmlFor="review-comment-input" className="approval-comment-label">
                  Reviewer comment
                </label>
                <textarea
                  id="review-comment-input"
                  className="approval-comment-textarea"
                  value={decisionComment}
                  onChange={(e) => setDecisionComment(e.target.value)}
                  placeholder="Provide feedback, instructions for revision, or rationale for this decision…"
                  disabled={submittingAction !== null}
                />
                <span className="approval-comment-hint">
                  Required for Reject and Request Revision (minimum 5 characters). Optional for Approve.
                </span>

                <div className="approval-review-buttons">
                  <button
                    type="button"
                    className="approval-button-primary"
                    onClick={() => handleDecision('approve')}
                    disabled={submittingAction !== null}
                    aria-label={`Approve ${state.item.documentName}`}
                  >
                    {submittingAction === 'approve' ? 'Approving…' : 'Approve'}
                  </button>
                  <button
                    type="button"
                    className="approval-button-revision"
                    onClick={() => handleDecision('request_revision')}
                    disabled={submittingAction !== null}
                    aria-label={`Request revision for ${state.item.documentName}`}
                  >
                    {submittingAction === 'request_revision' ? 'Requesting…' : 'Request revision'}
                  </button>
                  <button
                    type="button"
                    className="approval-button-danger"
                    onClick={() => handleDecision('reject')}
                    disabled={submittingAction !== null}
                    aria-label={`Reject ${state.item.documentName}`}
                  >
                    {submittingAction === 'reject' ? 'Rejecting…' : 'Reject'}
                  </button>
                </div>
              </>
            )}
          </section>
        </>
      )}
    </section>
  )
}

export default ApprovalReviewPage
