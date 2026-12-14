import { useCallback, useEffect, useMemo, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import {
  FileText,
  FileCheck2,
  Eye,
  Download,
  ArrowLeft,
  CheckCircle2,
  XCircle,
  RotateCcw,
  ShieldAlert,
  Upload,
  Sparkles,
} from 'lucide-react'
import { routePaths } from '../../app/router/routes'
import { getDocumentVersionContentUrl } from '../../app/documents/documentsApi'
import { useActiveOrg } from '../../app/auth/ActiveOrgContext'
import { useAuth } from '../../app/auth/useAuth'
import {
  claimApprovalReview,
  getApprovalItem,
  publishDocumentVersion,
  submitReviewDecision,
  type ApprovalQueueItem,
  type CurrentReviewDetails,
  type VersionDetails,
} from './approvalQueueApi'
import {
  PageContainer,
  DetailHero,
  Card,
  Button,
  StatusChip,
  Badge,
  Textarea,
  FormField,
  Alert,
  ConfirmationDialog,
  EmptyState,
} from '../../components/ui'
import { useToast } from '../../components/ui/useToast'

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
  if (!iso) return '—'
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
  if (!iso) return '—'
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

function formatBytes(bytes?: number | null): string {
  if (!bytes || bytes <= 0) return '—'
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`
}

export function ApprovalReviewPage() {
  const { documentId } = useParams<{ documentId: string }>()
  const toast = useToast()
  const { activeOrg } = useActiveOrg()
  const { currentUser } = useAuth()

  const [state, setState] = useState<ApprovalReviewRenderState>({ kind: 'loading' })
  const [decisionComment, setDecisionComment] = useState('')
  const [submittingAction, setSubmittingAction] = useState<string | null>(null)

  // Confirmation Dialog state
  const [confirmDialog, setConfirmDialog] = useState<{
    isOpen: boolean
    action: 'approve' | 'reject' | 'request_revision' | 'publish'
    title: string
    message: string
    variant: 'primary' | 'danger' | 'warning'
  } | null>(null)

  const loadItem = useCallback(
    async (docId: string) => {
      setState({ kind: 'loading' })
      const result = await getApprovalItem(docId, activeOrg?.id)

      if (result.kind === 'success') {
        setState({
          kind: 'success',
          item: result.item,
          currentReview: result.currentReview,
          versionDetails: result.versionDetails,
        })
      } else if (result.kind === 'not_found') {
        setState({ kind: 'not_found' })
      } else {
        setState({
          kind: 'error',
          message:
            result.kind === 'forbidden'
              ? result.message || 'You do not have permission to view this review record.'
              : 'message' in result && typeof result.message === 'string'
                ? result.message
                : 'Could not load document review record.',
        })
      }
    },
    [activeOrg?.id],
  )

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

  // Check user permissions
  const userPerms = activeOrg?.permissions ?? []
  const canReview = userPerms.includes('documents.review') || userPerms.includes('documents.manage')
  const canPublish = userPerms.includes('documents.manage')

  // Check separation of duties: is the caller the submitter/requester?
  const isSelfReview = Boolean(
    currentUser &&
      state.kind === 'success' &&
      (state.currentReview?.requesterId === currentUser.id ||
        state.item.requesterId === currentUser.id),
  )

  // Claim review handler
  const handleClaim = async () => {
    if (!documentId) return
    setSubmittingAction('claim')

    const res = await claimApprovalReview(documentId, activeOrg?.id)
    setSubmittingAction(null)

    if (res.kind === 'success') {
      toast.success(res.message)
      void loadItem(documentId)
    } else {
      toast.error(res.message)
    }
  }

  // Pre-confirmation check before showing confirmation dialog
  const promptDecision = (action: 'approve' | 'reject' | 'request_revision') => {
    const trimmed = decisionComment.trim()
    if ((action === 'reject' || action === 'request_revision') && trimmed.length < 5) {
      toast.error(
        'A substantive reason (minimum 5 characters) is required when rejecting or requesting revisions.',
      )
      return
    }

    if (action === 'approve') {
      setConfirmDialog({
        isOpen: true,
        action: 'approve',
        title: 'Confirm Approval',
        message:
          'Are you sure you want to approve this document version? Once approved, the automated processing pipeline (Extract, Chunk, Embed, Index) will initialize.',
        variant: 'primary',
      })
    } else if (action === 'request_revision') {
      setConfirmDialog({
        isOpen: true,
        action: 'request_revision',
        title: 'Confirm Revision Request',
        message:
          'Are you sure you want to request revisions for this document? The submitter will receive your notes and be required to upload an updated version.',
        variant: 'warning',
      })
    } else if (action === 'reject') {
      setConfirmDialog({
        isOpen: true,
        action: 'reject',
        title: 'Confirm Document Rejection',
        message:
          'Are you sure you want to reject this document version? This version will not be permitted to become organizational knowledge.',
        variant: 'danger',
      })
    }
  }

  // Prompt publish confirmation
  const promptPublish = () => {
    setConfirmDialog({
      isOpen: true,
      action: 'publish',
      title: 'Confirm Knowledge Publication',
      message:
        'Publish this approved document version? Once published, it will become active organizational knowledge and eligible for AI Assistant queries.',
      variant: 'primary',
    })
  }

  // Confirmed action execution
  const executeConfirmedAction = async () => {
    if (!documentId || !confirmDialog) return
    const { action } = confirmDialog
    setSubmittingAction(action)

    if (action === 'publish') {
      const res = await publishDocumentVersion(documentId, undefined, activeOrg?.id)
      setSubmittingAction(null)
      setConfirmDialog(null)

      if (res.kind === 'success') {
        toast.success(res.message)
        void loadItem(documentId)
      } else {
        toast.error(res.message)
      }
    } else {
      const trimmed = decisionComment.trim()
      const res = await submitReviewDecision(
        documentId,
        action,
        trimmed || undefined,
        activeOrg?.id,
      )
      setSubmittingAction(null)
      setConfirmDialog(null)

      if (res.kind === 'success') {
        if (action === 'approve') {
          toast.success('Document approved. AI processing has started.')
        } else {
          toast.success(res.message)
        }
        setDecisionComment('')
        void loadItem(documentId)
      } else {
        toast.error(res.message)
      }
    }
  }

  // Retrieval eligibility flag (DESIGN.md / Module 9 invariant)
  const isRetrievalEligible = useMemo(() => {
    if (state.kind !== 'success') return false
    const s = state.item.status
    return s === 'approved' || s === 'published' || s === 'indexed'
  }, [state])

  return (
    <PageContainer className="approval-review-page">
      {/* Breadcrumb Navigation */}
      <nav className="approval-review-back" aria-label="Breadcrumb">
        <Link to={routePaths.approvalQueue}>
          <ArrowLeft size={14} />
          <span>Back to Approval Queue</span>
        </Link>
      </nav>

      {/* Loading State */}
      {state.kind === 'loading' && (
        <div style={{ padding: 'var(--space-8) 0', textAlign: 'center' }}>
          <p style={{ color: 'var(--color-muted)' }}>Loading document governance review…</p>
        </div>
      )}

      {/* Not Found State */}
      {state.kind === 'not_found' && (
        <EmptyState
          title="Document not in approval queue"
          description="This document could not be found in the governance review queue. It may have already been approved, unpublished, or archived."
          action={
            <Link to={routePaths.approvalQueue} style={{ textDecoration: 'none' }}>
              <Button variant="primary">Return to Approval Queue</Button>
            </Link>
          }
        />
      )}

      {/* Error State */}
      {state.kind === 'error' && (
        <Alert tone="error" style={{ marginBottom: 'var(--space-4)' }}>
          {state.message || 'Failed to load document review record.'}
        </Alert>
      )}

      {/* Main Success Workspace */}
      {state.kind === 'success' && (
        <>
          <DetailHero
            icon={<FileCheck2 size={24} />}
            title={state.item.documentName}
            badges={
              <>
                <Badge tone="neutral" size="sm" variant="subtle">
                  {state.item.fileType.toUpperCase()}
                </Badge>
                <Badge tone="brand" size="sm" variant="outline">
                  {state.item.version}
                </Badge>
                <StatusChip status={state.item.status} />
              </>
            }
            description="Evaluate this knowledge asset against organizational governance, accuracy, and compliance standards."
            actions={
              <>
                {/* View Original Doc Record */}
                <Link
                  to={`${routePaths.documents}/${state.item.documentId}`}
                  style={{ textDecoration: 'none' }}
                >
                  <Button variant="secondary" size="md" iconLeft={<FileText size={15} />}>
                    Document Details
                  </Button>
                </Link>

                {/* Publish Button (Only for approved status when permitted) */}
                {state.item.status === 'approved' && canPublish && (
                  <Button
                    variant="primary"
                    size="md"
                    onClick={promptPublish}
                    disabled={submittingAction !== null}
                    iconLeft={<CheckCircle2 size={16} />}
                  >
                    Publish Version
                  </Button>
                )}
              </>
            }
          />

          {/* 65% / 35% Split Layout */}
          <div className="approval-review-workspace">
            {/* LEFT COLUMN: Document Information & File Preview (65%) */}
            <div className="approval-review-main">
              {/* Document Metadata Card */}
              <Card>
                <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
                  <h2 style={{ fontSize: '1.125rem', fontWeight: 600, margin: 0, color: 'var(--color-ink)' }}>
                    Document Identification
                  </h2>
                  <Link
                    to={`${routePaths.collections}/${state.item.collectionId}`}
                    style={{
                      fontSize: 'var(--font-size-metadata)',
                      color: 'var(--color-brand-strong)',
                      textDecoration: 'none',
                      fontWeight: 500,
                    }}
                    className="cc-doc-link"
                  >
                    Collection: {state.item.collectionName}
                  </Link>
                </div>

                <div className="approval-meta-grid">
                  <div className="approval-meta-item">
                    <span className="approval-meta-label">Submitted By</span>
                    <span className="approval-meta-value">{state.item.uploaderName}</span>
                  </div>
                  <div className="approval-meta-item">
                    <span className="approval-meta-label">File Type</span>
                    <span className="approval-meta-value">{state.item.fileType}</span>
                  </div>
                  <div className="approval-meta-item">
                    <span className="approval-meta-label">Version</span>
                    <span className="approval-meta-value">{state.item.version}</span>
                  </div>
                  <div className="approval-meta-item">
                    <span className="approval-meta-label">Upload Date</span>
                    <span className="approval-meta-value">{formatDate(state.item.uploadedAt)}</span>
                  </div>
                  <div className="approval-meta-item">
                    <span className="approval-meta-label">Submitted Date</span>
                    <span className="approval-meta-value">{formatDate(state.item.submittedAt)}</span>
                  </div>
                  <div className="approval-meta-item">
                    <span className="approval-meta-label">Assigned Reviewer</span>
                    <span className="approval-meta-value">
                      {state.item.reviewerName ?? (
                        <span style={{ fontStyle: 'italic', color: 'var(--color-muted)' }}>
                          Unassigned
                          {canReview && !isSelfReview && (
                            <Button
                              variant="ghost"
                              size="sm"
                              onClick={handleClaim}
                              disabled={submittingAction === 'claim'}
                              style={{ marginLeft: 'var(--space-2)' }}
                            >
                              {submittingAction === 'claim' ? 'Claiming…' : 'Claim'}
                            </Button>
                          )}
                        </span>
                      )}
                    </span>
                  </div>
                </div>

                {state.currentReview?.submissionComment && (
                  <div
                    style={{
                      padding: 'var(--space-3)',
                      background: 'var(--color-surface-secondary)',
                      borderRadius: 'var(--radius-card)',
                      border: '1px solid var(--color-border)',
                      marginTop: 'var(--space-2)',
                    }}
                  >
                    <div
                      style={{
                        fontSize: 'var(--font-size-metadata)',
                        fontWeight: 600,
                        color: 'var(--color-muted)',
                        marginBottom: '2px',
                      }}
                    >
                      Submitter's Note:
                    </div>
                    <div style={{ color: 'var(--color-ink)', fontStyle: 'italic' }}>
                      "{state.currentReview.submissionComment}"
                    </div>
                  </div>
                )}
              </Card>

              {/* Document File Preview & Access Card */}
              <Card className="approval-preview-card">
                <div
                  style={{
                    display: 'flex',
                    alignItems: 'center',
                    justifyContent: 'space-between',
                    marginBottom: 'var(--space-3)',
                  }}
                >
                  <h2 style={{ fontSize: '1.125rem', fontWeight: 600, margin: 0, color: 'var(--color-ink)' }}>
                    Asset Verification & File Access
                  </h2>
                  <div style={{ display: 'flex', alignItems: 'center', gap: 'var(--space-2)' }}>
                    {activeOrg?.id &&
                      (state.currentReview?.versionId ||
                        state.versionDetails?.id ||
                        state.item.versionId) && (
                        <>
                          <a
                            href={getDocumentVersionContentUrl(
                              activeOrg.id,
                              state.item.documentId,
                              state.currentReview?.versionId ||
                                state.versionDetails?.id ||
                                state.item.versionId!,
                              false,
                            )}
                            target="_blank"
                            rel="noopener noreferrer"
                            style={{ textDecoration: 'none' }}
                          >
                            <Button variant="secondary" size="sm" iconLeft={<Eye size={14} />}>
                              View in New Tab
                            </Button>
                          </a>
                          <a
                            href={getDocumentVersionContentUrl(
                              activeOrg.id,
                              state.item.documentId,
                              state.currentReview?.versionId ||
                                state.versionDetails?.id ||
                                state.item.versionId!,
                              true,
                            )}
                            download
                            target="_blank"
                            rel="noopener noreferrer"
                            style={{ textDecoration: 'none' }}
                          >
                            <Button variant="secondary" size="sm" iconLeft={<Download size={14} />}>
                              Download
                            </Button>
                          </a>
                        </>
                      )}
                  </div>
                </div>

                <div className="approval-preview-body">
                  <div className="approval-preview-icon" aria-hidden="true">
                    <FileText size={28} />
                  </div>
                  <div>
                    <h3 style={{ margin: '0 0 var(--space-1) 0', fontSize: '1rem', color: 'var(--color-ink)' }}>
                      {state.versionDetails?.fileName || state.item.documentName}
                    </h3>
                    <p style={{ margin: 0, fontSize: 'var(--font-size-metadata)', color: 'var(--color-muted)' }}>
                      Format: {state.item.fileType} · Size:{' '}
                      {formatBytes(state.versionDetails?.fileSizeBytes)}
                      {state.versionDetails?.checksum && (
                        <span style={{ marginLeft: '6px' }}>
                          · SHA:{' '}
                          <code style={{ fontSize: '0.72rem' }}>
                            {state.versionDetails.checksum.slice(0, 8)}
                          </code>
                        </span>
                      )}
                    </p>
                  </div>
                  <p style={{ margin: 0, fontSize: 'var(--font-size-metadata)', color: 'var(--color-text-secondary)', maxWidth: '28rem' }}>
                    Inspect the source document content and structure before issuing an official
                    governance determination.
                  </p>
                </div>
              </Card>
            </div>

            {/* RIGHT COLUMN: Governance Decision Console & Audit History (35%) */}
            <div className="approval-review-sidebar">
              {/* Review Decision Card */}
              <Card>
                <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginBottom: 'var(--space-3)' }}>
                  <h2 style={{ fontSize: '1.125rem', fontWeight: 600, margin: 0, color: 'var(--color-ink)' }}>
                    Review Decision
                  </h2>
                  <StatusChip status={state.item.status} />
                </div>

                {/* Submitter Self-Review Warning */}
                {isSelfReview ? (
                  <Alert tone="warning" icon={<ShieldAlert size={16} />}>
                    Separation of duties enforced. You submitted this document; another authorized
                    reviewer must evaluate it.
                  </Alert>
                ) : state.item.status === 'approved' ? (
                  <div>
                    <p style={{ fontSize: 'var(--font-size-body)', color: 'var(--color-ink)', fontWeight: 600, margin: '0 0 var(--space-2)' }}>
                      Document version approved.
                    </p>
                    <p style={{ fontSize: 'var(--font-size-metadata)', color: 'var(--color-muted)', margin: '0 0 var(--space-4)' }}>
                      This version meets governance quality requirements. It is ready to be
                      published as active organizational knowledge.
                    </p>
                    {canPublish && (
                      <Button
                        variant="primary"
                        size="md"
                        onClick={promptPublish}
                        disabled={submittingAction === 'publish'}
                        style={{ width: '100%' }}
                        iconLeft={<CheckCircle2 size={16} />}
                      >
                        Publish Version
                      </Button>
                    )}
                  </div>
                ) : state.item.status === 'published' ? (
                  <div>
                    <p style={{ fontSize: 'var(--font-size-body)', color: 'var(--color-brand)', fontWeight: 600, margin: '0 0 var(--space-1)' }}>
                      Published & Active Knowledge
                    </p>
                    <p style={{ fontSize: 'var(--font-size-metadata)', color: 'var(--color-muted)', margin: 0 }}>
                      This document version is active organizational knowledge, accessible to
                      authorized team members and AI retrieval.
                    </p>
                  </div>
                ) : state.item.status === 'rejected' ? (
                  <div>
                    <p style={{ fontSize: 'var(--font-size-body)', color: 'var(--color-critical)', fontWeight: 600, margin: '0 0 var(--space-2)' }}>
                      Document rejected.
                    </p>
                    {state.currentReview?.decisionComment && (
                      <div className="approval-audit-comment" style={{ marginBottom: 'var(--space-3)' }}>
                        "{state.currentReview.decisionComment}"
                      </div>
                    )}
                    <p style={{ fontSize: 'var(--font-size-metadata)', color: 'var(--color-muted)', margin: 0 }}>
                      This version did not pass governance standards. A new version must be
                      uploaded addressing feedback.
                    </p>
                  </div>
                ) : state.item.status === 'revision_requested' ? (
                  <div>
                    <p style={{ fontSize: 'var(--font-size-body)', color: 'var(--color-clay)', fontWeight: 600, margin: '0 0 var(--space-2)' }}>
                      Revisions Requested
                    </p>
                    {state.currentReview?.decisionComment && (
                      <div className="approval-audit-comment" style={{ marginBottom: 'var(--space-3)' }}>
                        "{state.currentReview.decisionComment}"
                      </div>
                    )}
                    <p style={{ fontSize: 'var(--font-size-metadata)', color: 'var(--color-muted)', margin: '0 0 var(--space-3)' }}>
                      The submitter has been asked to update this document before resubmission.
                    </p>
                    {isSelfReview && (
                      <Link to={routePaths.documentUpload} style={{ textDecoration: 'none' }}>
                        <Button variant="secondary" size="sm" iconLeft={<Upload size={14} />}>
                          Upload Replacement Version
                        </Button>
                      </Link>
                    )}
                  </div>
                ) : canReview ? (
                  /* Active Review Decision Form for Authorized Reviewer */
                  <div>
                    <p style={{ fontSize: 'var(--font-size-metadata)', color: 'var(--color-muted)', margin: '0 0 var(--space-3)' }}>
                      Issue an official determination. Rejections and revision requests require an
                      explanatory comment (minimum 5 characters).
                    </p>

                    <FormField
                      label="Reviewer Comments & Rationale"
                      hint="Required for Reject and Request Revision (minimum 5 characters)."
                    >
                      <Textarea
                        rows={3}
                        value={decisionComment}
                        onChange={(e) => setDecisionComment(e.target.value)}
                        placeholder="Provide feedback, instructions for revision, or rationale for this decision…"
                        disabled={submittingAction !== null}
                      />
                    </FormField>

                    <div style={{ display: 'flex', flexDirection: 'column', gap: 'var(--space-2)', marginTop: 'var(--space-4)' }}>
                      <Button
                        variant="primary"
                        onClick={() => promptDecision('approve')}
                        disabled={submittingAction !== null}
                        iconLeft={<CheckCircle2 size={16} />}
                      >
                        Approve Document
                      </Button>

                      <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 'var(--space-2)' }}>
                        <Button
                          variant="secondary"
                          onClick={() => promptDecision('request_revision')}
                          disabled={submittingAction !== null}
                          iconLeft={<RotateCcw size={15} />}
                        >
                          Request Revision
                        </Button>
                        <Button
                          variant="danger"
                          onClick={() => promptDecision('reject')}
                          disabled={submittingAction !== null}
                          iconLeft={<XCircle size={15} />}
                        >
                          Reject
                        </Button>
                      </div>
                    </div>
                  </div>
                ) : (
                  <p style={{ fontSize: 'var(--font-size-metadata)', color: 'var(--color-muted)', margin: 0 }}>
                    You do not hold governance review permissions for this document.
                  </p>
                )}
              </Card>

              {/* AI & Retrieval Readiness Card */}
              <Card>
                <div style={{ display: 'flex', alignItems: 'center', gap: 'var(--space-2)', marginBottom: 'var(--space-2)' }}>
                  <Sparkles size={16} style={{ color: isRetrievalEligible ? 'var(--color-brand)' : 'var(--color-muted)' }} />
                  <h3 style={{ fontSize: 'var(--font-size-body)', fontWeight: 600, margin: 0, color: 'var(--color-ink)' }}>
                    Knowledge Retrieval Eligibility
                  </h3>
                </div>
                <p style={{ fontSize: 'var(--font-size-metadata)', color: 'var(--color-muted)', margin: '0 0 var(--space-3)' }}>
                  {isRetrievalEligible
                    ? 'This document version is verified and eligible for AI Assistant answers and semantic vector search.'
                    : 'Unapproved, pending, and rejected documents are strictly quarantined from organizational AI retrieval.'}
                </p>
                <Badge
                  tone={isRetrievalEligible ? 'success' : 'neutral'}
                  variant="subtle"
                  size="md"
                >
                  {isRetrievalEligible ? 'Retrieval Eligible' : 'Retrieval Ineligible'}
                </Badge>
              </Card>

              {/* AI Ingestion Engine Link Card */}
              {(state.item.status === 'approved' || state.item.status === 'published') && (
                <Card>
                  <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginBottom: 'var(--space-2)' }}>
                    <div style={{ display: 'flex', alignItems: 'center', gap: 'var(--space-2)' }}>
                      <Sparkles size={16} style={{ color: 'var(--color-brand)' }} />
                      <h3 style={{ fontSize: 'var(--font-size-body)', fontWeight: 600, margin: 0, color: 'var(--color-ink)' }}>
                        AI Ingestion Engine
                      </h3>
                    </div>
                    <Badge tone="brand" variant="outline" size="sm">
                      Queued / Processing
                    </Badge>
                  </div>
                  <p style={{ fontSize: 'var(--font-size-metadata)', color: 'var(--color-muted)', margin: '0 0 var(--space-3)' }}>
                    Automated extraction, chunking, and vector embedding are processed asynchronously in background workers.
                  </p>
                  <Link to={routePaths.processingJobs} style={{ textDecoration: 'none' }}>
                    <Button variant="secondary" size="sm" style={{ width: '100%' }}>
                      View in Processing Jobs
                    </Button>
                  </Link>
                </Card>
              )}

              {/* Chronological Governance Audit Trail Card */}
              <Card>
                <h3 style={{ fontSize: 'var(--font-size-body)', fontWeight: 600, margin: '0 0 var(--space-3)', color: 'var(--color-ink)' }}>
                  Governance Audit Trail
                </h3>

                {state.item.approvalHistory.length === 0 ? (
                  <p style={{ fontSize: 'var(--font-size-metadata)', color: 'var(--color-muted)', margin: 0 }}>
                    No audit records on file.
                  </p>
                ) : (
                  <ol className="approval-audit-list" aria-label="Governance audit events">
                    {state.item.approvalHistory.map((evt, idx) => (
                      <li key={evt.id} className="approval-audit-item">
                        <div className="approval-audit-marker">
                          <span className="approval-audit-dot" aria-hidden="true" />
                          {idx < state.item.approvalHistory.length - 1 && (
                            <span className="approval-audit-line" aria-hidden="true" />
                          )}
                        </div>
                        <div className="approval-audit-content">
                          <div className="approval-audit-header">
                            <span className="approval-audit-action">{evt.action}</span>
                            <span className="approval-audit-time">
                              {formatDateTime(evt.occurredAt)}
                            </span>
                          </div>
                          <span className="approval-audit-actor">Actor: {evt.actorName}</span>
                          {evt.comment && (
                            <div className="approval-audit-comment">"{evt.comment}"</div>
                          )}
                        </div>
                      </li>
                    ))}
                  </ol>
                )}
              </Card>
            </div>
          </div>

          {/* Decision Confirmation Dialog */}
          {confirmDialog && (
            <ConfirmationDialog
              isOpen={confirmDialog.isOpen}
              onClose={() => setConfirmDialog(null)}
              onConfirm={executeConfirmedAction}
              title={confirmDialog.title}
              message={confirmDialog.message}
              variant={confirmDialog.variant}
              isLoading={submittingAction !== null}
              confirmLabel="Confirm Decision"
            />
          )}
        </>
      )}
    </PageContainer>
  )
}

export default ApprovalReviewPage
