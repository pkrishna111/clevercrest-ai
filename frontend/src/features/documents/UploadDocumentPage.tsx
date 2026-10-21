import { useEffect, useMemo, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { getCollections } from '../../app/collections/collectionsApi'
import type { CollectionSummary } from '../../app/collections/collectionsApi'
import { routePaths } from '../../app/router/routes'
import {
  MAX_DESCRIPTION_LENGTH,
  findIssueForField,
  resolveUploadFormat,
  submitDocumentUpload,
  supportedUploadFormatsLabel,
  validateDocumentUploadDraft,
  type DocumentUploadDraft,
  type SelectedDocumentFile,
  type SubmitDocumentUploadResult,
  type UploadField,
  type ApiDocument,
} from '../../app/documents/documentsApi'
import {
  getOrganizations,
  getRole,
  resolveActiveOrganization,
} from '../roles-permissions/rolesPermissionsApi'
import { StatusChip } from '../../components/ui/StatusChip'
import { FileSelection } from './components/FileSelection'
import { UploadDropzone } from './components/UploadDropzone'
import { UploadLifecycle } from './components/UploadLifecycle'

type CollectionsState =
  | { kind: 'loading' }
  | { kind: 'success'; collections: CollectionSummary[] }
  | { kind: 'error' }

type SubmitState =
  | { kind: 'idle' }
  | { kind: 'submitting' }
  | { kind: 'success'; document: ApiDocument; collectionName: string }
  | { kind: 'simulated'; receiptId: string; collectionName: string }
  | { kind: 'failed'; message: string }

const EMPTY_DRAFT: DocumentUploadDraft = {
  file: null,
  collectionId: '',
  name: '',
  description: '',
  tags: '',
  language: 'en',
  expiry: '',
}

const LIFECYCLE_NOTE =
  'Documents are ingested into secure storage, verified with SHA-256 checksums, and cataloged into their designated knowledge shelf.'

function describeSubmitFailure(result: SubmitDocumentUploadResult): string {
  if (result.kind === 'unauthenticated') {
    return 'Your session has ended. Sign in again to continue.'
  }
  if (result.kind === 'forbidden') {
    return 'You do not have permission to add knowledge to this organization (documents.upload or documents.manage required).'
  }
  if (result.kind === 'network') {
    return 'The document service could not be reached. Check your connection and try again.'
  }
  if ('message' in result && typeof result.message === 'string') {
    return result.message
  }
  return 'This document could not be uploaded. Try again shortly.'
}

export function UploadDocumentPage() {
  const [activeOrg, setActiveOrg] = useState<{
    id: string
    name: string
    roleName: string
    canManage: boolean
  } | null>(null)

  const [collectionsState, setCollectionsState] = useState<CollectionsState>({
    kind: 'loading',
  })
  const [draft, setDraft] = useState<DocumentUploadDraft>(EMPTY_DRAFT)
  const [actualFile, setActualFile] = useState<File | null>(null)
  const [touchedFields, setTouchedFields] = useState<ReadonlySet<UploadField>>(
    () => new Set<UploadField>(),
  )
  const [submitState, setSubmitState] = useState<SubmitState>({ kind: 'idle' })
  const [localNotice, setLocalNotice] = useState<string | null>(null)

  const fileInputRef = useRef<HTMLInputElement>(null)
  const collectionSelectRef = useRef<HTMLSelectElement>(null)

  useEffect(() => {
    let cancelled = false
    void (async () => {
      const orgsRes = await getOrganizations()
      if (cancelled) return
      if (orgsRes.kind !== 'success' || orgsRes.organizations.length === 0) {
        setCollectionsState({ kind: 'error' })
        return
      }

      const org = resolveActiveOrganization(orgsRes.organizations)
      if (!org) {
        setCollectionsState({ kind: 'error' })
        return
      }

      let canManage = false
      if (org.role_is_system && (org.role_name === 'owner' || org.role_name === 'admin')) {
        canManage = true
      } else if (org.role_id) {
        const roleRes = await getRole(org.id, org.role_id)
        if (roleRes.kind === 'success') {
          canManage = roleRes.role.permissions.some(
            (p) => p.name === 'documents.upload' || p.name === 'documents.manage',
          )
        }
      }

      setActiveOrg({
        id: org.id,
        name: org.name,
        roleName: org.role_name,
        canManage,
      })

      // Fetch collections for this specific active organization only
      const result = await getCollections(org.id)
      if (cancelled) return
      if (result.kind === 'success') {
        setCollectionsState({ kind: 'success', collections: result.collections })
        return
      }
      setCollectionsState({ kind: 'error' })
    })()

    return () => {
      cancelled = true
    }
  }, [])

  const collections = useMemo(
    () => (collectionsState.kind === 'success' ? collectionsState.collections : []),
    [collectionsState],
  )
  const collectionIds = useMemo(
    () => collections.map((entry) => entry.id),
    [collections],
  )

  const issues = useMemo(
    () => validateDocumentUploadDraft(draft, collectionIds),
    [draft, collectionIds],
  )

  const isSubmitting = submitState.kind === 'submitting'
  const isBlocked =
    issues.length > 0 ||
    isSubmitting ||
    collectionsState.kind !== 'success' ||
    (activeOrg !== null && !activeOrg.canManage)

  const visibleIssue = (field: UploadField): string | null => {
    if (!touchedFields.has(field)) return null
    return findIssueForField(issues, field)
  }

  const markTouched = (field: UploadField) => {
    setTouchedFields((previous) => {
      if (previous.has(field)) return previous
      const next = new Set(previous)
      next.add(field)
      return next
    })
  }

  const handleSelectFile = (file: File) => {
    const format = resolveUploadFormat(file)
    if (!format) {
      setLocalNotice(
        `That file type is not supported. Choose one of: ${supportedUploadFormatsLabel}.`,
      )
      markTouched('file')
      return
    }
    const selected: SelectedDocumentFile = {
      name: file.name,
      sizeBytes: file.size,
      formatId: format.id,
      formatLabel: format.label,
    }
    setLocalNotice(null)
    setActualFile(file)
    setDraft((previous) => ({
      ...previous,
      file: selected,
      name: previous.name || file.name,
    }))
    markTouched('file')
  }

  const handleRemoveFile = () => {
    setLocalNotice(null)
    setActualFile(null)
    setDraft((previous) => ({ ...previous, file: null }))
    if (fileInputRef.current) fileInputRef.current.value = ''
    fileInputRef.current?.focus()
  }

  const handleReplaceFile = () => {
    fileInputRef.current?.click()
  }

  const handleSubmit = async (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    if (isBlocked) {
      setTouchedFields(new Set<UploadField>(['file', 'collection']))
      if (issues.length > 0) {
        const firstField = issues[0].field
        if (firstField === 'file') fileInputRef.current?.focus()
        else collectionSelectRef.current?.focus()
      }
      return
    }

    setLocalNotice(null)
    setSubmitState({ kind: 'submitting' })

    const collectionName =
      collections.find((entry) => entry.id === draft.collectionId)?.name ?? ''
    const result = await submitDocumentUpload(draft, collectionName, actualFile, activeOrg?.id)

    if (result.kind === 'success') {
      setSubmitState({
        kind: 'success',
        document: result.document,
        collectionName: result.collectionName,
      })
      // Clear form inputs
      setDraft(EMPTY_DRAFT)
      setActualFile(null)
      if (fileInputRef.current) fileInputRef.current.value = ''
      return
    }

    if (result.kind === 'simulated') {
      setSubmitState({
        kind: 'simulated',
        receiptId: result.receiptId,
        collectionName: result.collectionName,
      })
      return
    }

    setSubmitState({ kind: 'failed', message: describeSubmitFailure(result) })
  }

  const handleStartAnother = () => {
    setDraft(EMPTY_DRAFT)
    setActualFile(null)
    setTouchedFields(new Set<UploadField>())
    setLocalNotice(null)
    setSubmitState({ kind: 'idle' })
    if (fileInputRef.current) fileInputRef.current.value = ''
    fileInputRef.current?.focus()
  }

  const fileIssue = visibleIssue('file')
  const collectionIssue = visibleIssue('collection')

  return (
    <section className="upload-page" aria-labelledby="upload-title">
      <nav className="upload-back" aria-label="Breadcrumb">
        <Link to={routePaths.documents}>← All documents</Link>
      </nav>

      <header className="upload-header">
        <div className="crest-divider" aria-hidden="true"><span /><span /></div>
        <p className="eyebrow">
          Knowledge {activeOrg ? `· ${activeOrg.name}` : ''}
        </p>
        <h1 className="upload-title" id="upload-title">Add knowledge</h1>
        <p className="upload-subheading">
          Adding a document is a controlled intake step. Choose the knowledge shelf
          the document belongs to in <strong>{activeOrg?.name || 'your organization'}</strong>,
          fill in metadata, and submit it for persistent storage.
        </p>
      </header>

      {activeOrg && !activeOrg.canManage && (
        <div className="collections-notice collections-notice-error" role="alert" style={{ marginBottom: '1.5rem' }}>
          <p className="eyebrow">Permission restricted</p>
          <p>
            You are acting with role <strong>{activeOrg.roleName}</strong> in <strong>{activeOrg.name}</strong>,
            which does not grant document upload permissions (<code>documents.upload</code> or <code>documents.manage</code>).
            Uploading is restricted to authorized roles.
          </p>
        </div>
      )}

      <UploadLifecycle note={LIFECYCLE_NOTE} />

      <form className="foundation-card upload-form" noValidate onSubmit={handleSubmit}>
        {collectionsState.kind === 'loading' && (
          <p className="upload-form-state" role="status" aria-live="polite">
            Loading collections for {activeOrg?.name || 'organization'}…
          </p>
        )}

        {collectionsState.kind === 'error' && (
          <div className="upload-form-state upload-form-state-error" role="alert" aria-live="assertive">
            <p className="eyebrow">Unavailable</p>
            <p>Collections could not be loaded, so a shelf cannot be chosen yet. Return shortly or sign out if the issue continues.</p>
          </div>
        )}

        {/* Section 01: File Intake */}
        <div className="upload-form-section">
          <div className="upload-form-section-head">
            <span className="card-index">01</span>
            <span className="eyebrow">Document file *</span>
          </div>

          <UploadDropzone
            inputRef={fileInputRef}
            hasFile={draft.file !== null}
            isInvalid={Boolean(fileIssue) || Boolean(localNotice)}
            formatsLabel={supportedUploadFormatsLabel}
            onSelect={handleSelectFile}
            onMultipleFiles={() =>
              setLocalNotice('Add one document at a time. Choose a single file.')
            }
          />

          {localNotice && (
            <p className="upload-field-error" role="alert">{localNotice}</p>
          )}

          {fileIssue && (
            <p className="upload-field-error" id="upload-file-error">{fileIssue}</p>
          )}

          {draft.file && (
            <FileSelection
              file={draft.file}
              onRemove={handleRemoveFile}
              onReplace={handleReplaceFile}
            />
          )}
        </div>

        {/* Section 02: Knowledge Shelf / Collection */}
        <div className="upload-form-section">
          <div className="upload-form-section-head">
            <span className="card-index">02</span>
            <span className="eyebrow">Knowledge shelf *</span>
          </div>

          <div className="upload-field">
            <label className="upload-label" htmlFor="upload-collection">
              Target collection <span className="upload-optional">(in {activeOrg?.name || 'active organization'})</span>
            </label>
            <select
              ref={collectionSelectRef}
              id="upload-collection"
              className="upload-select"
              value={draft.collectionId}
              onChange={(event) => {
                setLocalNotice(null)
                setDraft((previous) => ({
                  ...previous,
                  collectionId: event.target.value,
                }))
                markTouched('collection')
              }}
              onBlur={() => markTouched('collection')}
              disabled={collectionsState.kind !== 'success' || (activeOrg !== null && !activeOrg.canManage)}
              required
              aria-invalid={Boolean(collectionIssue)}
              aria-describedby={
                collectionIssue
                  ? 'upload-collection-error upload-collection-hint'
                  : 'upload-collection-hint'
              }
            >
              <option value="">Select a collection…</option>
              {collections.map((collection) => (
                <option key={collection.id} value={collection.id}>
                  {collection.name}
                </option>
              ))}
            </select>
            <p className="upload-hint" id="upload-collection-hint">
              A collection groups related knowledge within this organization.
            </p>
            {collectionIssue && (
              <p className="upload-field-error" id="upload-collection-error">{collectionIssue}</p>
            )}
          </div>
        </div>

        {/* Section 03: Metadata & Governance */}
        <div className="upload-form-section">
          <div className="upload-form-section-head">
            <span className="card-index">03</span>
            <span className="eyebrow">Document metadata</span>
          </div>

          {/* Custom display name */}
          <div className="upload-field">
            <label className="upload-label" htmlFor="upload-name">
              Display name <span className="upload-optional">(optional, defaults to filename)</span>
            </label>
            <input
              type="text"
              id="upload-name"
              className="upload-input"
              value={draft.name}
              onChange={(event) =>
                setDraft((previous) => ({
                  ...previous,
                  name: event.target.value,
                }))
              }
              maxLength={255}
              placeholder="e.g. Q3 Comprehensive Financial Review"
              disabled={isSubmitting || (activeOrg !== null && !activeOrg.canManage)}
            />
          </div>

          {/* Description */}
          <div className="upload-field">
            <label className="upload-label" htmlFor="upload-description">
              Description <span className="upload-optional">(optional)</span>
            </label>
            <textarea
              id="upload-description"
              className="upload-textarea"
              value={draft.description}
              onChange={(event) =>
                setDraft((previous) => ({
                  ...previous,
                  description: event.target.value,
                }))
              }
              maxLength={MAX_DESCRIPTION_LENGTH}
              rows={3}
              placeholder="Briefly describe what this document contains and who should rely on it."
              aria-describedby="upload-description-hint"
              disabled={isSubmitting || (activeOrg !== null && !activeOrg.canManage)}
            />
            <p className="upload-hint" id="upload-description-hint">
              A short description helps members understand the purpose and scope of this asset.
            </p>
          </div>

          {/* Tags */}
          <div className="upload-field">
            <label className="upload-label" htmlFor="upload-tags">
              Tags <span className="upload-optional">(optional, comma-separated)</span>
            </label>
            <input
              type="text"
              id="upload-tags"
              className="upload-input"
              value={draft.tags}
              onChange={(event) =>
                setDraft((previous) => ({
                  ...previous,
                  tags: event.target.value,
                }))
              }
              placeholder="e.g. finance, quarterly, audit"
              disabled={isSubmitting || (activeOrg !== null && !activeOrg.canManage)}
            />
          </div>

          {/* Language & Expiry grid */}
          <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 'var(--space-4)' }}>
            <div className="upload-field">
              <label className="upload-label" htmlFor="upload-language">
                Language <span className="upload-optional">(code)</span>
              </label>
              <input
                type="text"
                id="upload-language"
                className="upload-input"
                value={draft.language}
                onChange={(event) =>
                  setDraft((previous) => ({
                    ...previous,
                    language: event.target.value,
                  }))
                }
                maxLength={10}
                placeholder="en"
                disabled={isSubmitting || (activeOrg !== null && !activeOrg.canManage)}
              />
            </div>

            <div className="upload-field">
              <label className="upload-label" htmlFor="upload-expiry">
                Expiry date <span className="upload-optional">(optional)</span>
              </label>
              <input
                type="date"
                id="upload-expiry"
                className="upload-input"
                value={draft.expiry}
                onChange={(event) =>
                  setDraft((previous) => ({
                    ...previous,
                    expiry: event.target.value,
                  }))
                }
                disabled={isSubmitting || (activeOrg !== null && !activeOrg.canManage)}
              />
            </div>
          </div>
        </div>

        {/* Form Actions */}
        <div className="upload-form-actions">
          <button
            type="submit"
            className="upload-button-primary"
            disabled={isBlocked}
          >
            {isSubmitting ? 'Uploading document…' : 'Upload document'}
          </button>
          <p className="upload-submit-note">
            {isBlocked
              ? activeOrg && !activeOrg.canManage
                ? 'Your role does not allow uploading documents.'
                : 'Choose a supported document and target collection to continue.'
              : 'Uploads are validated for integrity and stored in isolated organization storage.'}
          </p>
        </div>
      </form>

      {/* Success Notification Card */}
      {submitState.kind === 'success' && (
        <div className="foundation-card upload-simulation" role="status" aria-live="polite">
          <div className="upload-simulation-head">
            <p className="eyebrow">Persisted to Storage</p>
            <StatusChip
              status="approved"
              label="Active"
              ariaLabel="Active document"
            />
          </div>
          <h2 className="upload-simulation-title">Document uploaded successfully</h2>
          <p className="upload-simulation-text">
            Your document has been verified, stored in the organization document repository,
            and registered under <strong>{submitState.collectionName}</strong>.
          </p>
          <dl className="upload-simulation-summary">
            <div className="upload-simulation-row">
              <dt>Document</dt>
              <dd>{submitState.document.name}</dd>
            </div>
            <div className="upload-simulation-row">
              <dt>Collection</dt>
              <dd>{submitState.collectionName}</dd>
            </div>
            <div className="upload-simulation-row">
              <dt>Version</dt>
              <dd>Version {submitState.document.current_version_number}</dd>
            </div>
            <div className="upload-simulation-row">
              <dt>File type</dt>
              <dd>{submitState.document.file_type.toUpperCase()}</dd>
            </div>
          </dl>
          <div className="upload-simulation-actions">
            <Link className="upload-button-primary" to={`/app/documents/${submitState.document.id}`}>
              View details
            </Link>
            <button type="button" className="upload-button-secondary" onClick={handleStartAnother}>
              Upload another
            </button>
            <Link className="upload-simulation-link" to={routePaths.documents}>
              Back to Documents
            </Link>
          </div>
        </div>
      )}

      {/* Failure Notification Card */}
      {submitState.kind === 'failed' && (
        <div
          className="collections-notice collections-notice-error"
          role="alert"
          aria-live="assertive"
          style={{ marginTop: '1.5rem' }}
        >
          <p className="eyebrow">Upload failed</p>
          <p>{submitState.message}</p>
        </div>
      )}
    </section>
  )
}

export default UploadDocumentPage
