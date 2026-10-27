import { useCallback, useEffect, useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { routePaths } from '../../app/router/routes'
import { useAuth } from '../../app/auth/useAuth'
import { getCollections } from '../../app/collections/collectionsApi'
import {
  Download,
  Eye,
  Pencil,
  RefreshCw,
  Trash2,
  Archive,
  RotateCcw,
  Send,
} from 'lucide-react'
import {
  archiveDocument,
  deleteDocument,
  formatFileSize,
  getDocument,
  getDocumentContentUrl,
  getDocumentVersionContentUrl,
  listDocumentVersions,
  replaceDocumentContent,
  resolveUploadFormat,
  restoreDocument,
  restoreDocumentVersion,
  supportedUploadFormatsLabel,
  updateDocumentMetadata,
  type ApiDocument,
  type ApiDocumentVersion,
} from '../../app/documents/documentsApi'
import {
  getOrganizations,
  getRole,
  resolveActiveOrganization,
} from '../roles-permissions/rolesPermissionsApi'
import {
  getApprovalItem,
  submitDocumentForReview,
  type ApprovalHistoryEvent,
  type CurrentReviewDetails,
} from '../approval-queue/approvalQueueApi'
import { StatusChip } from '../../components/ui/StatusChip'

type DetailRenderState =
  | { kind: 'loading'; documentId: string }
  | {
      kind: 'success'
      document: ApiDocument
      canManage: boolean
      canUpload: boolean
      canDelete: boolean
      canReview: boolean
      canDownload: boolean
      orgId: string
    }
  | { kind: 'missing'; documentId: string }
  | { kind: 'error'; documentId: string; message?: string }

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

export function DocumentDetailPage() {
  const { documentId = '' } = useParams<{ documentId: string }>()
  const navigate = useNavigate()
  const { currentUser } = useAuth()

  const [state, setState] = useState<DetailRenderState>({
    kind: 'loading',
    documentId,
  })

  // Edit metadata modal/panel state
  const [editingMetadata, setEditingMetadata] = useState(false)
  const [editName, setEditName] = useState('')
  const [editDescription, setEditDescription] = useState('')
  const [editTags, setEditTags] = useState('')
  const [editLanguage, setEditLanguage] = useState('')
  const [editExpiry, setEditExpiry] = useState('')
  const [editCollectionId, setEditCollectionId] = useState('')
  const [availableCollections, setAvailableCollections] = useState<{ id: string; name: string }[]>([])
  const [metadataSubmitting, setMetadataSubmitting] = useState(false)
  const [metadataError, setMetadataError] = useState<string | null>(null)

  // Replace content modal/panel state
  const [replacingContent, setReplacingContent] = useState(false)
  const [replacementFile, setReplacementFile] = useState<File | null>(null)
  const [replaceSubmitting, setReplaceSubmitting] = useState(false)
  const [replaceError, setReplaceError] = useState<string | null>(null)

  // Archive, Restore & Delete state
  const [archivingSubmitting, setArchivingSubmitting] = useState(false)
  const [restoringSubmitting, setRestoringSubmitting] = useState(false)
  const [deleting, setDeleting] = useState(false)
  const [deleteSubmitting, setDeleteSubmitting] = useState(false)
  const [actionError, setActionError] = useState<string | null>(null)
  const [actionSuccess, setActionSuccess] = useState<string | null>(null)

  // Submit for review state
  const [submittingForReview, setSubmittingForReview] = useState(false)
  const [reviewNote, setReviewNote] = useState('')
  const [reviewSubmitting, setReviewSubmitting] = useState(false)
  const [reviewError, setReviewError] = useState<string | null>(null)

  // Version history state
  const [versions, setVersions] = useState<ApiDocumentVersion[]>([])
  const [versionsLoading, setVersionsLoading] = useState(false)
  const [versionsError, setVersionsError] = useState<string | null>(null)
  const [restoringVersionId, setRestoringVersionId] = useState<string | null>(null)

  const loadVersions = useCallback(async (orgId?: string) => {
    setVersionsLoading(true)
    setVersionsError(null)
    const res = await listDocumentVersions(documentId, orgId)
    setVersionsLoading(false)
    if (res.kind === 'success') {
      setVersions(res.versions)
    } else if (res.kind === 'forbidden') {
      setVersionsError('Access to version history denied.')
    } else {
      setVersionsError('Could not load version history.')
    }
  }, [documentId])

  // Review & governance details state
  const [reviewDetails, setReviewDetails] = useState<{
    currentReview?: CurrentReviewDetails | null
    approvalHistory: readonly ApprovalHistoryEvent[]
  } | null>(null)
  const [reviewLoading, setReviewLoading] = useState(false)

  const loadReviewDetails = useCallback(async (orgId?: string) => {
    setReviewLoading(true)
    const res = await getApprovalItem(documentId, orgId)
    setReviewLoading(false)
    if (res.kind === 'success') {
      setReviewDetails({
        currentReview: res.currentReview,
        approvalHistory: res.item.approvalHistory || [],
      })
    }
  }, [documentId])

  useEffect(() => {
    let cancelled = false
    void (async () => {
      const orgsRes = await getOrganizations()
      if (cancelled) return
      let canManage = false
      let canUpload = false
      let canDelete = false
      let canReview = false
      let canDownload = false
      let orgId = ''

      if (orgsRes.kind === 'success' && orgsRes.organizations.length > 0) {
        const org = resolveActiveOrganization(orgsRes.organizations)
        if (org) {
          orgId = org.id
          if (org.role_is_system && (org.role_name === 'owner' || org.role_name === 'admin')) {
            canManage = true
            canUpload = true
            canDelete = true
            canReview = true
            canDownload = true
          } else {
            const rolePerms = org.permissions ?? []
            if (rolePerms.length > 0) {
              canManage = rolePerms.includes('documents.manage')
              canUpload = canManage || rolePerms.includes('documents.upload')
              canDelete = canManage || rolePerms.includes('documents.delete')
              canReview = canManage || rolePerms.includes('documents.review') || rolePerms.includes('documents.approve')
              canDownload = canManage || canReview || rolePerms.includes('documents.download')
            } else if (org.role_id) {
              const roleRes = await getRole(orgId, org.role_id)
              if (roleRes.kind === 'success') {
                const perms = roleRes.role.permissions.map((p) => p.name)
                canManage = perms.includes('documents.manage')
                canUpload = canManage || perms.includes('documents.upload')
                canDelete = canManage || perms.includes('documents.delete')
                canReview = canManage || perms.includes('documents.review') || perms.includes('documents.approve')
                canDownload = perms.includes('documents.manage') || perms.includes('documents.review') || perms.includes('documents.approve') || perms.includes('documents.download')
              }
            }
          }
        }
      }

      // Load collections for dropdown
      const collectionsRes = await getCollections(orgId || undefined)
      if (collectionsRes.kind === 'success') {
        setAvailableCollections(collectionsRes.collections.map((c) => ({ id: c.id, name: c.name })))
      }

      const docResult = await getDocument(documentId, orgId || undefined)
      if (cancelled) return

      if (docResult.kind === 'success') {
        const targetOrgId = orgId || docResult.document.organization_id
        setState({
          kind: 'success',
          document: docResult.document,
          canManage,
          canUpload,
          canDelete,
          canReview,
          canDownload,
          orgId: targetOrgId,
        })
        // Pre-fill edit fields
        setEditName(docResult.document.name)
        setEditDescription(docResult.document.description || '')
        setEditTags((docResult.document.tags || []).join(', '))
        setEditLanguage(docResult.document.language || '')
        setEditExpiry(docResult.document.expiry ? docResult.document.expiry.slice(0, 10) : '')
        setEditCollectionId(docResult.document.collection_id)
        void loadVersions(targetOrgId)
        void loadReviewDetails(targetOrgId)
      } else if (docResult.kind === 'not_found') {
        setState({ kind: 'missing', documentId })
      } else {
        setState({
          kind: 'error',
          documentId,
          message: docResult.kind === 'forbidden' ? 'Access denied.' : 'Document could not be loaded.',
        })
      }
    })()

    return () => {
      cancelled = true
    }
  }, [documentId, loadVersions, loadReviewDetails])

  const handleUpdateMetadata = async (e: React.FormEvent) => {
    e.preventDefault()
    if (state.kind !== 'success') return

    setMetadataSubmitting(true)
    setMetadataError(null)

    const tagArray = editTags
      .split(',')
      .map((t) => t.trim())
      .filter((t) => t.length > 0)

    const res = await updateDocumentMetadata(
      documentId,
      {
        name: editName.trim(),
        description: editDescription.trim() || null,
        tags: tagArray,
        language: editLanguage.trim() || undefined,
        expiry: editExpiry ? new Date(editExpiry).toISOString() : null,
        collection_id: editCollectionId || undefined,
      },
      state.orgId,
    )

    setMetadataSubmitting(false)
    if (res.kind === 'success') {
      setState({
        ...state,
        document: res.document,
      })
      setEditingMetadata(false)
      setActionSuccess('Document metadata updated successfully.')
    } else {
      setMetadataError(res.kind === 'validation' ? res.message : 'Failed to update metadata.')
    }
  }

  const handleReplaceContent = async (e: React.FormEvent) => {
    e.preventDefault()
    if (state.kind !== 'success' || !replacementFile) return

    setReplaceSubmitting(true)
    setReplaceError(null)

    const res = await replaceDocumentContent(documentId, replacementFile, state.orgId)
    setReplaceSubmitting(false)

    if (res.kind === 'success') {
      setState({
        ...state,
        document: res.document,
      })
      setReplacingContent(false)
      setReplacementFile(null)
      setActionSuccess(`Document content replaced. Now at Version ${res.document.current_version_number}.`)
      void loadVersions(state.orgId)
      void loadReviewDetails(state.orgId)
    } else {
      setReplaceError(res.kind === 'validation' ? res.message : 'Failed to replace file content.')
    }
  }

  const handleRestoreVersion = async (versionId: string, versionNumber: number) => {
    if (state.kind !== 'success') return
    if (isUnderActiveReview) {
      setActionError(
        `Cannot restore version while document is in an active review cycle (status: ${state.document.approval_status}). Wait for review completion or reject/withdraw first.`
      )
      return
    }
    if (
      !window.confirm(
        `Restore Version ${versionNumber} as the current version? A new auditable version will be created with this content.`,
      )
    ) {
      return
    }

    setRestoringVersionId(versionId)
    setActionError(null)

    const res = await restoreDocumentVersion(documentId, versionId, state.orgId)
    setRestoringVersionId(null)

    if (res.kind === 'success') {
      setState({
        ...state,
        document: res.document,
      })
      setActionSuccess(
        `Restored to Version ${versionNumber}. Now at Version ${res.document.current_version_number}.`,
      )
      void loadVersions(state.orgId)
    } else {
      setActionError('message' in res && res.message ? res.message : 'Failed to restore document version.')
    }
  }


  const handleArchive = async () => {
    if (state.kind !== 'success') return

    setArchivingSubmitting(true)
    setActionError(null)

    const res = await archiveDocument(documentId, state.orgId)
    setArchivingSubmitting(false)

    if (res.kind === 'success') {
      setState({
        ...state,
        document: {
          ...state.document,
          status: 'archived',
        },
      })
      setActionSuccess('Document archived successfully.')
    } else {
      setActionError('Failed to archive document.')
    }
  }

  const handleRestore = async () => {
    if (state.kind !== 'success') return

    setRestoringSubmitting(true)
    setActionError(null)

    const res = await restoreDocument(documentId, state.orgId)
    setRestoringSubmitting(false)

    if (res.kind === 'success') {
      setState({
        ...state,
        document: {
          ...state.document,
          status: 'active',
        },
      })
      setActionSuccess('Document restored to active status.')
    } else {
      const msg = 'message' in res ? res.message : 'Failed to restore document.'
      setActionError(msg)
    }
  }

  const handleDelete = async () => {
    if (state.kind !== 'success') return

    setDeleteSubmitting(true)
    setActionError(null)

    const res = await deleteDocument(documentId, state.orgId)
    setDeleteSubmitting(false)

    if (res.kind === 'success') {
      navigate(routePaths.documents, { replace: true })
    } else {
      const msg = 'message' in res ? res.message : res.kind === 'unauthenticated' ? 'Session expired.' : 'Network error.'
      setActionError(msg || 'Failed to delete document.')
      setDeleting(false)
    }
  }

  const handleSubmitReview = async (e: React.FormEvent) => {
    e.preventDefault()
    if (state.kind !== 'success') return

    setReviewSubmitting(true)
    setReviewError(null)

    const res = await submitDocumentForReview(
      documentId,
      reviewNote,
      state.document.current_version_id || undefined,
      state.orgId,
    )
    setReviewSubmitting(false)

    if (res.kind === 'success') {
      setState({
        ...state,
        document: {
          ...state.document,
          approval_status: 'submitted',
        },
      })
      setSubmittingForReview(false)
      setReviewNote('')
      setActionSuccess('Document submitted for governance review.')
      void loadVersions(state.orgId)
      void loadReviewDetails(state.orgId)
    } else {
      setReviewError(res.message)
    }
  }

  const isOwner = Boolean(
    currentUser && state.kind === 'success' && currentUser.id === state.document.created_by_user_id
  )
  const canEditMetadata = state.kind === 'success' && (state.canManage || (state.canUpload && isOwner))
  const canReplace = state.kind === 'success' && (state.canManage || (state.canUpload && isOwner))
  const canRestoreVersion = state.kind === 'success' && (state.canManage || (state.canUpload && isOwner))
  const canDeleteDoc =
    state.kind === 'success' &&
    (state.canManage || (state.canDelete && isOwner))
  const canReviewOrManage = state.kind === 'success' && (state.canReview || state.canManage)
  const isUnderActiveReview =
    state.kind === 'success' &&
    (state.document.approval_status === 'submitted' || state.document.approval_status === 'under_review')

  return (
    <section className="documents-page document-detail-page" aria-labelledby="document-detail-title">
      <nav className="document-detail-back" aria-label="Breadcrumb">
        <Link to={routePaths.documents}>← All documents</Link>
      </nav>

      {state.kind === 'loading' && (
        <>
          <div className="crest-divider" aria-hidden="true"><span /><span /></div>
          <p className="eyebrow">Knowledge asset</p>
          <h1 id="document-detail-title" className="documents-title">Loading document…</h1>
          <p className="documents-state" role="status" aria-live="polite">Retrieving document and version details.</p>
        </>
      )}

      {state.kind === 'missing' && (
        <>
          <div className="crest-divider" aria-hidden="true"><span /><span /></div>
          <p className="eyebrow">Knowledge asset</p>
          <h1 id="document-detail-title" className="documents-title">Document not found</h1>
          <p className="documents-state" role="alert" aria-live="assertive">
            This document does not exist in the active organization or has been removed. If this document belongs to another organization, switch your active organization in the top navigation bar.
          </p>
        </>
      )}

      {state.kind === 'error' && (
        <>
          <div className="crest-divider" aria-hidden="true"><span /><span /></div>
          <p className="eyebrow">Knowledge asset</p>
          <h1 id="document-detail-title" className="documents-title">Document unavailable</h1>
          <p className="documents-state documents-state-error" role="alert" aria-live="assertive">
            {state.message ?? 'This document could not be loaded.'}
          </p>
        </>
      )}

      {state.kind === 'success' && (
        <>
          <header className="document-detail-header">
            <div className="crest-divider" aria-hidden="true"><span /><span /></div>
            <p className="eyebrow">Knowledge asset</p>
            <div className="document-detail-title-row">
              <span className="document-detail-type-badge">{state.document.file_type.toUpperCase()}</span>
              <h1 id="document-detail-title" className="documents-title document-detail-title">
                {state.document.name}
              </h1>
              <StatusChip status={state.document.status} />
            </div>

            <p className="documents-subheading">
              {state.document.description || 'No description provided.'}
            </p>

            {state.document.tags && state.document.tags.length > 0 && (
              <div className="collection-detail-tags" aria-label="Document tags">
                {state.document.tags.map((tag) => (
                  <span key={tag} className="collection-tag-pill">
                    #{tag}
                  </span>
                ))}
              </div>
            )}
          </header>

          {actionSuccess && (
            <div className="collections-notice collections-notice-success" role="status">
              <p className="eyebrow">Success</p>
              <p>{actionSuccess}</p>
            </div>
          )}

          {actionError && (
            <div className="collections-notice collections-notice-error" role="alert">
              <p className="eyebrow">Error</p>
              <p>{actionError}</p>
            </div>
          )}

          <dl className="document-detail-summary">
            <div className="document-detail-stat">
              <dt>Collection</dt>
              <dd>
                <Link
                  className="documents-collection-link"
                  to={`${routePaths.collections}/${state.document.collection_id}`}
                >
                  {state.document.collection_name || 'Shelf'}
                </Link>
              </dd>
            </div>
            <div className="document-detail-stat">
              <dt>Status</dt>
              <dd style={{ textTransform: 'capitalize' }}>{state.document.status}</dd>
            </div>
            <div className="document-detail-stat">
              <dt>Governance</dt>
              <dd>
                <StatusChip status={state.document.approval_status ?? 'draft'} />
              </dd>
            </div>
            <div className="document-detail-stat">
              <dt>Current Version</dt>
              <dd>{`Version ${state.document.current_version_number}`}</dd>
            </div>
            <div className="document-detail-stat">
              <dt>File Size</dt>
              <dd>{formatFileSize(state.document.current_version?.file_size_bytes || 0)}</dd>
            </div>
            <div className="document-detail-stat">
              <dt>Language</dt>
              <dd>{state.document.language ? state.document.language.toUpperCase() : 'None'}</dd>
            </div>
            <div className="document-detail-stat">
              <dt>Expiry</dt>
              <dd>{formatDate(state.document.expiry)}</dd>
            </div>
            <div className="document-detail-stat">
              <dt>Uploader</dt>
              <dd>{state.document.created_by_name || 'Organization'}</dd>
            </div>
            <div className="document-detail-stat">
              <dt>Last Updated</dt>
              <dd>{formatDate(state.document.updated_at)}</dd>
            </div>
          </dl>

          {/* Current Version Detail Card */}
          {state.document.current_version && (
            <div className="document-version-card">
              <div className="document-version-card-head">
                <span className="eyebrow">Current Version Metadata</span>
                <span className="document-version-number-pill">
                  {`v${state.document.current_version.version_number}`}
                </span>
              </div>
              <div className="document-version-card-body">
                <div className="document-version-field">
                  <span className="document-version-field-label">File Name</span>
                  <span className="document-version-field-value">{state.document.current_version.file_name}</span>
                </div>
                <div className="document-version-field">
                  <span className="document-version-field-label">MIME Type</span>
                  <span className="document-version-field-value">{state.document.current_version.mime_type}</span>
                </div>
                <div className="document-version-field">
                  <span className="document-version-field-label">SHA-256 Checksum</span>
                  <code className="document-version-checksum">{state.document.current_version.checksum}</code>
                </div>
                <div className="document-version-field">
                  <span className="document-version-field-label">Uploaded At</span>
                  <span className="document-version-field-value">
                    {formatDateTime(state.document.current_version.created_at)}
                  </span>
                </div>
              </div>
            </div>
          )}

          {/* Prominent Revision Requested Feedback Callout (Visible to Document Owner or Reviewers) */}
          {state.document.approval_status === 'revision_requested' && (isOwner || canReviewOrManage) && (
            <div
              className="collections-notice"
              style={{
                margin: 'var(--space-5) 0',
                padding: 'var(--space-5)',
                border: '1px solid color-mix(in srgb, var(--color-clay) 40%, var(--color-border))',
                borderRadius: 'var(--radius-card)',
                background: 'color-mix(in srgb, var(--color-clay) 8%, var(--color-surface))',
              }}
              role="alert"
            >
              <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', flexWrap: 'wrap', gap: 'var(--space-2)' }}>
                <p className="eyebrow" style={{ color: 'var(--color-clay)', margin: 0 }}>
                  Revision Requested by Reviewer
                </p>
                {reviewDetails?.currentReview?.decidedAt && (
                  <span style={{ fontSize: 'var(--font-size-metadata)', color: 'var(--color-muted)' }}>
                    {formatDateTime(reviewDetails.currentReview.decidedAt)}
                  </span>
                )}
              </div>
              {reviewDetails?.currentReview?.reviewerName && (
                <p style={{ margin: 'var(--space-2) 0 var(--space-1)', fontWeight: 600, color: 'var(--color-ink)' }}>
                  Reviewer: {reviewDetails.currentReview.reviewerName}
                </p>
              )}
              <div
                style={{
                  marginTop: 'var(--space-3)',
                  padding: 'var(--space-4)',
                  background: 'color-mix(in srgb, var(--color-surface) 90%, var(--color-clay))',
                  borderLeft: '4px solid var(--color-clay)',
                  borderRadius: 'var(--radius-sm)',
                }}
              >
                <p
                  style={{
                    fontSize: 'var(--font-size-metadata)',
                    fontWeight: 600,
                    textTransform: 'uppercase',
                    letterSpacing: '0.06em',
                    color: 'var(--color-clay)',
                    margin: '0 0 var(--space-2)',
                  }}
                >
                  Reviewer Decision Notes / Feedback:
                </p>
                <p style={{ margin: 0, color: 'var(--color-ink)', fontSize: '1rem', lineHeight: 1.6, whiteSpace: 'pre-wrap' }}>
                  {reviewDetails?.currentReview?.decisionComment ||
                    reviewDetails?.approvalHistory?.find((h) => h.action.toLowerCase().includes('revision'))?.comment ||
                    'No specific comment was recorded by the reviewer.'}
                </p>
              </div>
              {isOwner && (
                <p style={{ marginTop: 'var(--space-3)', marginBottom: 0, fontSize: 'var(--font-size-metadata)', color: 'var(--color-muted)' }}>
                  Action required: Address the feedback above using <strong>Replace file</strong> or <strong>Edit metadata</strong>, then click <strong>Resubmit for review</strong>.
                </p>
              )}
            </div>
          )}

          {/* Public / Member status explanation for non-owners without review permission */}
          {state.document.approval_status === 'revision_requested' && !isOwner && !canReviewOrManage && (
            <div className="collections-notice" style={{ margin: 'var(--space-4) 0' }}>
              <p className="eyebrow">Governance Status</p>
              <p>This document is currently awaiting revisions from its author before governance approval.</p>
            </div>
          )}

          {/* Action Buttons */}
          <div className="document-detail-actions">
            {state.canDownload && (
              <a
                className="upload-button-primary document-action-btn"
                href={getDocumentContentUrl(state.orgId, state.document.id, true)}
                download
                target="_blank"
                rel="noopener noreferrer"
                style={{ display: 'inline-flex', alignItems: 'center', gap: '0.4rem' }}
              >
                <Download size={15} />
                <span>Download file</span>
              </a>
            )}

            <a
              className="upload-button-secondary document-action-btn"
              href={getDocumentContentUrl(state.orgId, state.document.id, false)}
              target="_blank"
              rel="noopener noreferrer"
              style={{ display: 'inline-flex', alignItems: 'center', gap: '0.4rem' }}
            >
              <Eye size={15} />
              <span>View file</span>
            </a>

            {state.document.status !== 'archived' && (
              <>
                {(canReplace || state.canManage) &&
                  (state.document.approval_status === 'draft' ||
                    state.document.approval_status === 'revision_requested' ||
                    !state.document.approval_status) && (
                    <button
                      type="button"
                      className="upload-button-primary"
                      onClick={() => {
                        setSubmittingForReview(!submittingForReview)
                        setEditingMetadata(false)
                        setReplacingContent(false)
                        setDeleting(false)
                      }}
                      style={{ display: 'inline-flex', alignItems: 'center', gap: '0.4rem' }}
                    >
                      <Send size={15} />
                      <span>
                        {submittingForReview
                          ? 'Cancel submission'
                          : state.document.approval_status === 'revision_requested'
                            ? 'Resubmit for review'
                            : 'Submit for review'}
                      </span>
                    </button>
                  )}

                {isUnderActiveReview && canReviewOrManage && (
                  <Link
                    className="upload-button-secondary document-action-btn"
                    to={`${routePaths.approvalQueue}/${state.document.id}`}
                    style={{ display: 'inline-flex', alignItems: 'center', gap: '0.4rem' }}
                  >
                    <span>Approval queue →</span>
                  </Link>
                )}

                {canEditMetadata && (
                  <button
                    type="button"
                    className="upload-button-secondary"
                    onClick={() => {
                      setEditingMetadata(!editingMetadata)
                      setReplacingContent(false)
                      setSubmittingForReview(false)
                      setDeleting(false)
                    }}
                    style={{ display: 'inline-flex', alignItems: 'center', gap: '0.4rem' }}
                  >
                    <Pencil size={15} />
                    <span>{editingMetadata ? 'Cancel edit' : 'Edit metadata'}</span>
                  </button>
                )}

                {canReplace && (
                  <button
                    type="button"
                    className="upload-button-secondary"
                    onClick={() => {
                      setReplacingContent(!replacingContent)
                      setEditingMetadata(false)
                      setSubmittingForReview(false)
                      setDeleting(false)
                    }}
                    style={{ display: 'inline-flex', alignItems: 'center', gap: '0.4rem' }}
                  >
                    <RefreshCw size={15} />
                    <span>{replacingContent ? 'Cancel replace' : 'Replace file'}</span>
                  </button>
                )}

                {state.canManage && (
                  <button
                    type="button"
                    className="upload-button-secondary"
                    onClick={handleArchive}
                    disabled={archivingSubmitting}
                    style={{ display: 'inline-flex', alignItems: 'center', gap: '0.4rem' }}
                  >
                    <Archive size={15} />
                    <span>{archivingSubmitting ? 'Archiving…' : 'Archive document'}</span>
                  </button>
                )}
              </>
            )}

            {state.document.status === 'archived' && state.canManage && (
              <button
                type="button"
                className="upload-button-primary"
                onClick={handleRestore}
                disabled={restoringSubmitting}
                style={{ display: 'inline-flex', alignItems: 'center', gap: '0.4rem' }}
              >
                <RotateCcw size={15} />
                <span>{restoringSubmitting ? 'Restoring…' : 'Restore document'}</span>
              </button>
            )}

            {canDeleteDoc && (
              <>
                {!deleting ? (
                  <button
                    type="button"
                    className="upload-button-danger"
                    onClick={() => {
                      if (isUnderActiveReview) {
                        setActionError('Cannot delete document while it is in an active review cycle (submitted or under review). Complete or withdraw the review first.')
                        return
                      }
                      if (
                        (state.document.approval_status === 'approved' || state.document.approval_status === 'published') &&
                        !state.canManage
                      ) {
                        setActionError('Cannot delete an approved knowledge asset. Deletion of approved documents requires document management permissions.')
                        return
                      }
                      setDeleting(true)
                      setEditingMetadata(false)
                      setReplacingContent(false)
                    }}
                    title={
                      isUnderActiveReview
                        ? 'Cannot delete document during active governance review'
                        : (state.document.approval_status === 'approved' || state.document.approval_status === 'published') && !state.canManage
                          ? 'Approved documents require document management permissions to delete'
                          : undefined
                    }
                    style={{ display: 'inline-flex', alignItems: 'center', gap: '0.4rem' }}
                  >
                    <Trash2 size={15} />
                    <span>Delete document</span>
                  </button>
                ) : (
                  <div className="collections-confirm" role="alert" style={{ marginTop: 0 }}>
                    <p className="eyebrow">Delete Document</p>
                    <p>
                      Are you sure you want to permanently delete <strong>{state.document.name}</strong> and all its versions? Storage files will be cleaned up immediately.
                    </p>
                    <div className="collections-confirm-actions">
                      <button
                        type="button"
                        className="upload-button-danger"
                        onClick={handleDelete}
                        disabled={deleteSubmitting}
                      >
                        {deleteSubmitting ? 'Deleting…' : 'Yes, delete'}
                      </button>
                      <button
                        type="button"
                        className="upload-button-secondary"
                        onClick={() => setDeleting(false)}
                        disabled={deleteSubmitting}
                      >
                        Cancel
                      </button>
                    </div>
                  </div>
                )}
              </>
            )}
          </div>

          {/* Edit Metadata Form Panel */}
          {editingMetadata && (
            <div className="collections-panel">
              <h2 className="upload-dropzone-title">Edit Document Metadata</h2>
              <p className="upload-hint">Update the descriptive attributes of this document.</p>

              {metadataError && (
                <div className="upload-form-state-error" role="alert" style={{ marginTop: '1rem' }}>
                  <p className="eyebrow">Validation error</p>
                  <p>{metadataError}</p>
                </div>
              )}

              <form className="collections-form" onSubmit={handleUpdateMetadata}>
                <div className="collections-field">
                  <label className="collections-label" htmlFor="edit-doc-name">
                    Document Name *
                  </label>
                  <input
                    id="edit-doc-name"
                    className="collections-input"
                    type="text"
                    value={editName}
                    onChange={(e) => setEditName(e.target.value)}
                    required
                    maxLength={255}
                  />
                </div>

                {availableCollections.length > 0 && (
                  <div className="collections-field">
                    <label className="collections-label" htmlFor="edit-doc-collection">
                      Collection / Shelf
                    </label>
                    <select
                      id="edit-doc-collection"
                      className="collections-input"
                      value={editCollectionId}
                      onChange={(e) => setEditCollectionId(e.target.value)}
                    >
                      {availableCollections.map((col) => (
                        <option key={col.id} value={col.id}>
                          {col.name}
                        </option>
                      ))}
                    </select>
                  </div>
                )}

                <div className="collections-field">
                  <label className="collections-label" htmlFor="edit-doc-desc">
                    Description
                  </label>
                  <textarea
                    id="edit-doc-desc"
                    className="collections-textarea"
                    value={editDescription}
                    onChange={(e) => setEditDescription(e.target.value)}
                    rows={3}
                    maxLength={2000}
                  />
                </div>

                <div className="collections-form-row">
                  <div className="collections-field">
                    <label className="collections-label" htmlFor="edit-doc-tags">
                      Tags (comma separated)
                    </label>
                    <input
                      id="edit-doc-tags"
                      className="collections-input"
                      type="text"
                      value={editTags}
                      onChange={(e) => setEditTags(e.target.value)}
                      placeholder="policy, legal, draft"
                    />
                  </div>

                  <div className="collections-field">
                    <label className="collections-label" htmlFor="edit-doc-lang">
                      Language Code
                    </label>
                    <input
                      id="edit-doc-lang"
                      className="collections-input"
                      type="text"
                      value={editLanguage}
                      onChange={(e) => setEditLanguage(e.target.value)}
                      placeholder="en"
                      maxLength={10}
                    />
                  </div>

                  <div className="collections-field">
                    <label className="collections-label" htmlFor="edit-doc-expiry">
                      Expiry Date
                    </label>
                    <input
                      id="edit-doc-expiry"
                      className="collections-input"
                      type="date"
                      value={editExpiry}
                      onChange={(e) => setEditExpiry(e.target.value)}
                    />
                  </div>
                </div>

                <div className="collections-form-actions">
                  <button
                    type="submit"
                    className="upload-button-primary"
                    disabled={metadataSubmitting || !editName.trim()}
                  >
                    {metadataSubmitting ? 'Saving…' : 'Save metadata'}
                  </button>
                  <button
                    type="button"
                    className="upload-button-secondary"
                    onClick={() => setEditingMetadata(false)}
                    disabled={metadataSubmitting}
                  >
                    Cancel
                  </button>
                </div>
              </form>
            </div>
          )}

          {/* Replace Content Form Panel */}
          {replacingContent && (
            <div className="collections-panel">
              <h2 className="upload-dropzone-title">Replace Document Content</h2>
              <p className="upload-hint">
                Upload a new version of this file. The version counter will increment to Version{' '}
                {state.document.current_version_number + 1}. Supported formats: {supportedUploadFormatsLabel}.
              </p>

              {replaceError && (
                <div className="upload-form-state-error" role="alert" style={{ marginTop: '1rem' }}>
                  <p className="eyebrow">Replacement error</p>
                  <p>{replaceError}</p>
                </div>
              )}

              <form className="collections-form" onSubmit={handleReplaceContent}>
                <div className="upload-field">
                  <label className="upload-label" htmlFor="replace-file-input">
                    Choose new file
                  </label>
                  <input
                    id="replace-file-input"
                    type="file"
                    className="collections-input"
                    onChange={(e) => {
                      const f = e.target.files?.[0] || null
                      if (f) {
                        const fmt = resolveUploadFormat(f)
                        if (!fmt) {
                          setReplaceError(`Unsupported file format. Accepted: ${supportedUploadFormatsLabel}.`)
                          setReplacementFile(null)
                          return
                        }
                        setReplaceError(null)
                        setReplacementFile(f)
                      }
                    }}
                  />
                  {replacementFile && (
                    <p className="upload-hint">
                      Selected: <strong>{replacementFile.name}</strong> ({formatFileSize(replacementFile.size)})
                    </p>
                  )}
                </div>

                <div className="collections-form-actions">
                  <button
                    type="submit"
                    className="upload-button-primary"
                    disabled={replaceSubmitting || !replacementFile}
                  >
                    {replaceSubmitting ? 'Uploading new version…' : 'Upload new version'}
                  </button>
                  <button
                    type="button"
                    className="upload-button-secondary"
                    onClick={() => {
                      setReplacingContent(false)
                      setReplacementFile(null)
                    }}
                    disabled={replaceSubmitting}
                  >
                    Cancel
                  </button>
                </div>
              </form>
            </div>
          )}

          {/* Submit For Review Form Panel */}
          {submittingForReview && (
            <div className="collections-panel">
              <h2 className="upload-dropzone-title">
                {state.document.approval_status === 'revision_requested'
                  ? 'Resubmit Document for Review'
                  : 'Submit Document for Review'}
              </h2>
              <p className="upload-hint">
                Place this document into the organization governance queue for reviewer evaluation.
              </p>

              {reviewError && (
                <div className="upload-form-state-error" role="alert" style={{ marginTop: '1rem' }}>
                  <p className="eyebrow">Submission error</p>
                  <p>{reviewError}</p>
                </div>
              )}

              <form className="collections-form" onSubmit={handleSubmitReview}>
                <div className="collections-field">
                  <label className="collections-label" htmlFor="submit-review-note">
                    Submission note / context (optional)
                  </label>
                  <textarea
                    id="submit-review-note"
                    className="collections-textarea"
                    value={reviewNote}
                    onChange={(e) => setReviewNote(e.target.value)}
                    rows={3}
                    placeholder="Describe what was changed, compliance notes, or reviewer instructions…"
                  />
                </div>

                <div className="collections-form-actions">
                  <button
                    type="submit"
                    className="upload-button-primary"
                    disabled={reviewSubmitting}
                  >
                    {reviewSubmitting ? 'Submitting…' : 'Submit for review'}
                  </button>
                  <button
                    type="button"
                    className="upload-button-secondary"
                    onClick={() => {
                      setSubmittingForReview(false)
                      setReviewNote('')
                    }}
                    disabled={reviewSubmitting}
                  >
                    Cancel
                  </button>
                </div>
              </form>
            </div>
          )}

          {/* Version History Table / Section */}
          <section className="document-versions-section" aria-labelledby="versions-heading">
            <div className="document-versions-header">
              <div className="document-versions-title-group">
                <h2 id="versions-heading" className="document-versions-title">Version History</h2>
                <span className="document-version-count-badge">
                  {versions.length} {versions.length === 1 ? 'version' : 'versions'}
                </span>
              </div>
              <p className="document-versions-subtitle">
                Auditable and immutable versions of this knowledge asset. Historical versions preserve original files and checksums.
              </p>
            </div>

            {versionsLoading && (
              <p className="documents-state" role="status" aria-live="polite">
                Loading version history…
              </p>
            )}

            {versionsError && (
              <div className="collections-notice collections-notice-error" role="alert">
                <p>{versionsError}</p>
              </div>
            )}

            {!versionsLoading && versions.length === 0 && (
              <div className="documents-empty">
                <p>No historical versions found.</p>
              </div>
            )}

            {!versionsLoading && versions.length > 0 && (
              <div className="document-versions-table-container">
                <table className="documents-table document-versions-table">
                  <thead>
                    <tr>
                      <th>Version</th>
                      <th>File Name</th>
                      <th>Status</th>
                      <th>Size</th>
                      <th>SHA-256 Checksum</th>
                      <th>Uploaded By</th>
                      <th>Date</th>
                      <th>Actions</th>
                    </tr>
                  </thead>
                  <tbody>
                    {versions.map((v) => (
                      <tr key={v.id} className={v.is_current ? 'document-version-row-current' : undefined}>
                        <td data-label="Version">
                          <div className="document-version-num-cell">
                            <span className="document-version-num-pill">{`v${v.version_number}`}</span>
                            {v.is_current && (
                              <span className="document-version-active-badge">Current</span>
                            )}
                          </div>
                        </td>
                        <td data-label="File Name" className="documents-cell-name">
                          {v.file_name}
                        </td>
                        <td data-label="Status">
                          <StatusChip status={v.approval_status ?? 'draft'} />
                        </td>
                        <td data-label="Size">
                          {formatFileSize(v.file_size_bytes)}
                        </td>
                        <td data-label="SHA-256 Checksum">
                          <code className="document-version-checksum" title={v.checksum}>
                            {v.checksum.slice(0, 10)}…{v.checksum.slice(-8)}
                          </code>
                        </td>
                        <td data-label="Uploaded By">
                          {v.uploader_name || 'Organization Member'}
                        </td>
                        <td data-label="Date">
                          {formatDateTime(v.created_at)}
                        </td>
                        <td data-label="Actions">
                          <div className="document-version-row-actions">
                            {state.canDownload && (
                              <a
                                className="document-version-link-btn"
                                href={getDocumentVersionContentUrl(state.orgId, state.document.id, v.id, true)}
                                download
                                target="_blank"
                                rel="noopener noreferrer"
                                title={`Download Version ${v.version_number}`}
                              >
                                Download
                              </a>
                            )}
                            <a
                              className="document-version-link-btn"
                              href={getDocumentVersionContentUrl(state.orgId, state.document.id, v.id, false)}
                              target="_blank"
                              rel="noopener noreferrer"
                              title={`View Version ${v.version_number}`}
                            >
                              View
                            </a>
                            {canRestoreVersion && !v.is_current && state.document.status !== 'archived' && (
                              <button
                                type="button"
                                className="document-version-restore-btn"
                                onClick={() => handleRestoreVersion(v.id, v.version_number)}
                                disabled={restoringVersionId === v.id || isUnderActiveReview}
                                title={
                                  isUnderActiveReview
                                    ? 'Cannot restore version while document is under active review'
                                    : `Restore Version ${v.version_number} as Current`
                                }
                              >
                                {restoringVersionId === v.id ? 'Restoring…' : 'Restore'}
                              </button>
                            )}
                          </div>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>

          {/* Governance & Review History Section */}
          <section className="document-versions-section" aria-labelledby="governance-heading">
            <div className="document-versions-header">
              <div className="document-versions-title-group">
                <h2 id="governance-heading" className="document-versions-title">Governance & Review History</h2>
                <span className="document-version-count-badge">
                  <StatusChip status={state.document.approval_status || 'draft'} />
                </span>
              </div>
              <p className="document-versions-subtitle">
                Immutable audit trail of submission, claims, and governance decisions for this organizational document.
              </p>
            </div>

            {reviewLoading && (
              <p className="documents-state" role="status" aria-live="polite">
                Loading review details…
              </p>
            )}

            {!reviewLoading && (!reviewDetails || reviewDetails.approvalHistory.length === 0) ? (
              <div className="documents-empty">
                <p>
                  {!isOwner && !canReviewOrManage
                    ? 'Review history and decision comments are confidential to document authors and reviewers.'
                    : 'No review records found. This document is currently in draft status and has not yet been submitted for governance review.'}
                </p>
              </div>
            ) : reviewDetails && reviewDetails.approvalHistory.length > 0 ? (
              <div className="foundation-card" style={{ padding: 'var(--space-5)' }}>
                <ol className="approval-history-list" aria-label="Governance review history">
                  {reviewDetails.approvalHistory.map((event) => (
                    <li key={event.id} className="approval-history-item">
                      <div className="approval-history-head">
                        <p className="approval-history-action">
                          {event.action}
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
              </div>
            ) : null}
          </section>
        </>
      )}
    </section>
  )
}

export default DocumentDetailPage
