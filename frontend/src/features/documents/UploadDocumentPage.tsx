import { useEffect, useMemo, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { ArrowLeft, CheckCircle2, AlertTriangle, FileText, FolderKanban } from 'lucide-react'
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
import { PageContainer } from '../../components/ui/PageContainer'
import { PageHeader } from '../../components/ui/PageHeader'
import { StatusChip } from '../../components/ui/StatusChip'
import { Card } from '../../components/ui/Card'
import { Button } from '../../components/ui/Button'
import { FileSelection } from './components/FileSelection'
import { UploadDropzone } from './components/UploadDropzone'
import { UploadLifecycle } from './components/UploadLifecycle'
import { useToast } from '../../components/ui/useToast'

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
  const toast = useToast()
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
      toast.success(`Document "${result.document.name}" uploaded successfully.`)
      setSubmitState({
        kind: 'success',
        document: result.document,
        collectionName: result.collectionName,
      })
      setDraft(EMPTY_DRAFT)
      setActualFile(null)
      if (fileInputRef.current) fileInputRef.current.value = ''
      return
    }

    if (result.kind === 'simulated') {
      toast.info('Document upload simulated.')
      setSubmitState({
        kind: 'simulated',
        receiptId: result.receiptId,
        collectionName: result.collectionName,
      })
      return
    }

    const failureMsg = describeSubmitFailure(result)
    toast.error(failureMsg)
    setSubmitState({ kind: 'failed', message: failureMsg })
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
    <PageContainer maxWidth="54rem">
      <nav aria-label="Breadcrumb" style={{ marginBottom: 'var(--space-4)' }}>
        <Link
          to={routePaths.documents}
          style={{
            display: 'inline-flex',
            alignItems: 'center',
            gap: 'var(--space-2)',
            color: 'var(--color-brand-strong)',
            fontSize: 'var(--font-size-metadata)',
            fontWeight: 600,
            textDecoration: 'none',
          }}
        >
          <ArrowLeft size={16} />
          <span>All documents</span>
        </Link>
      </nav>

      <PageHeader
        title="Add knowledge"
        contextPill={activeOrg ? `Knowledge · ${activeOrg.name}` : 'Knowledge Intake'}
        description={`Controlled knowledge intake for ${activeOrg?.name || 'your organization'}. Select an asset file, assign it to a designated shelf, and submit for persistent storage and verification.`}
      />

      {activeOrg && !activeOrg.canManage && (
        <Card
          variant="default"
          style={{
            marginBottom: 'var(--space-5)',
            borderLeft: '4px solid var(--color-warning, #d97706)',
            background: 'color-mix(in srgb, var(--color-warning, #d97706) 8%, var(--color-surface))',
          }}
        >
          <div style={{ display: 'flex', alignItems: 'flex-start', gap: 'var(--space-3)' }}>
            <AlertTriangle size={20} style={{ color: 'var(--color-warning, #d97706)', flexShrink: 0, marginTop: '2px' }} />
            <div>
              <p style={{ fontWeight: 600, margin: '0 0 var(--space-1)', color: 'var(--color-ink)' }}>
                Permission restricted
              </p>
              <p style={{ margin: 0, color: 'var(--color-muted)', fontSize: 'var(--font-size-metadata)' }}>
                You are acting with role <strong>{activeOrg.roleName}</strong> in <strong>{activeOrg.name}</strong>, which does not grant document upload permissions (<code>documents.upload</code> or <code>documents.manage</code>). Uploading is disabled.
              </p>
            </div>
          </div>
        </Card>
      )}

      {/* Success Notification View */}
      {submitState.kind === 'success' && (
        <Card
          variant="elevated"
          style={{
            marginBottom: 'var(--space-6)',
            borderLeft: '4px solid var(--color-success, #16a34a)',
            padding: 'var(--space-6)',
          }}
        >
          <div style={{ display: 'flex', alignItems: 'center', gap: 'var(--space-3)', marginBottom: 'var(--space-3)' }}>
            <CheckCircle2 size={24} style={{ color: 'var(--color-success, #16a34a)' }} />
            <h2 style={{ margin: 0, fontSize: '1.25rem', fontWeight: 600 }}>Document uploaded successfully</h2>
            <span style={{ marginLeft: 'auto' }}>
              <StatusChip status="approved" label="Active" />
            </span>
          </div>

          <p style={{ color: 'var(--color-muted)', fontSize: 'var(--font-size-body)', marginBottom: 'var(--space-4)' }}>
            Your document has been verified, stored in the organization document repository, and registered under <strong>{submitState.collectionName}</strong>.
          </p>

          <dl className="upload-simulation-summary" style={{ margin: 'var(--space-4) 0', padding: 'var(--space-4) 0', borderTop: '1px solid var(--color-border)', borderBottom: '1px solid var(--color-border)' }}>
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

          <div style={{ display: 'flex', alignItems: 'center', gap: 'var(--space-3)', flexWrap: 'wrap' }}>
            <Link to={`/app/documents/${submitState.document.id}`}>
              <Button variant="primary" iconLeft={<FileText size={16} />}>
                View document details
              </Button>
            </Link>
            <Button variant="secondary" onClick={handleStartAnother}>
              Upload another document
            </Button>
            <Link
              to={routePaths.documents}
              style={{
                marginLeft: 'auto',
                color: 'var(--color-brand-strong)',
                fontSize: 'var(--font-size-metadata)',
                fontWeight: 600,
                textDecoration: 'none',
              }}
            >
              Back to Documents
            </Link>
          </div>
        </Card>
      )}

      {/* Upload lifecycle info banner */}
      <UploadLifecycle note={LIFECYCLE_NOTE} />

      {/* Main Intake Form */}
      <form noValidate onSubmit={handleSubmit} style={{ marginTop: 'var(--space-6)' }}>
        <div style={{ display: 'grid', gap: 'var(--space-6)' }}>
          {/* Section 01: File Intake */}
          <Card variant="default" style={{ padding: 'var(--space-5)' }}>
            <div style={{ display: 'flex', alignItems: 'center', gap: 'var(--space-3)', marginBottom: 'var(--space-4)' }}>
              <span className="card-index" style={{ fontWeight: 700, color: 'var(--color-brand)' }}>01</span>
              <div>
                <h3 style={{ margin: 0, fontSize: '1rem', fontWeight: 600, color: 'var(--color-ink)' }}>
                  Document file <span style={{ color: 'var(--color-clay)' }}>*</span>
                </h3>
                <p style={{ margin: '2px 0 0', fontSize: 'var(--font-size-metadata)', color: 'var(--color-muted)' }}>
                  Select a document from your computer. Accepted formats: PDF, DOCX, XLSX, PPTX, Images.
                </p>
              </div>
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
              <p className="upload-field-error" role="alert" style={{ marginTop: 'var(--space-2)' }}>
                {localNotice}
              </p>
            )}

            {fileIssue && (
              <p className="upload-field-error" id="upload-file-error" style={{ marginTop: 'var(--space-2)' }}>
                {fileIssue}
              </p>
            )}

            {draft.file && (
              <div style={{ marginTop: 'var(--space-4)' }}>
                <FileSelection
                  file={draft.file}
                  onRemove={handleRemoveFile}
                  onReplace={handleReplaceFile}
                />
              </div>
            )}
          </Card>

          {/* Section 02: Knowledge Shelf / Collection */}
          <Card variant="default" style={{ padding: 'var(--space-5)' }}>
            <div style={{ display: 'flex', alignItems: 'center', gap: 'var(--space-3)', marginBottom: 'var(--space-4)' }}>
              <span className="card-index" style={{ fontWeight: 700, color: 'var(--color-brand)' }}>02</span>
              <div>
                <h3 style={{ margin: 0, fontSize: '1rem', fontWeight: 600, color: 'var(--color-ink)' }}>
                  Knowledge shelf <span style={{ color: 'var(--color-clay)' }}>*</span>
                </h3>
                <p style={{ margin: '2px 0 0', fontSize: 'var(--font-size-metadata)', color: 'var(--color-muted)' }}>
                  Select the target collection in {activeOrg?.name || 'your organization'}.
                </p>
              </div>
            </div>

            <div className="upload-field">
              <label className="upload-label" htmlFor="upload-collection">
                Target collection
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
              {collectionIssue && (
                <p className="upload-field-error" id="upload-collection-error">
                  {collectionIssue}
                </p>
              )}
            </div>
          </Card>

          {/* Section 03: Metadata & Tags */}
          <Card variant="default" style={{ padding: 'var(--space-5)' }}>
            <div style={{ display: 'flex', alignItems: 'center', gap: 'var(--space-3)', marginBottom: 'var(--space-4)' }}>
              <span className="card-index" style={{ fontWeight: 700, color: 'var(--color-brand)' }}>03</span>
              <div>
                <h3 style={{ margin: 0, fontSize: '1rem', fontWeight: 600, color: 'var(--color-ink)' }}>
                  Document metadata & governance
                </h3>
                <p style={{ margin: '2px 0 0', fontSize: 'var(--font-size-metadata)', color: 'var(--color-muted)' }}>
                  Optional descriptive tags and parameters for cataloging and search.
                </p>
              </div>
            </div>

            <div style={{ display: 'grid', gap: 'var(--space-4)' }}>
              <div className="upload-field">
                <label className="upload-label" htmlFor="upload-name">
                  Display name <span className="upload-optional">(optional, defaults to file name)</span>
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
                  placeholder="e.g. Q3 Financial Review and Projections"
                  disabled={isSubmitting || (activeOrg !== null && !activeOrg.canManage)}
                />
              </div>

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
                  disabled={isSubmitting || (activeOrg !== null && !activeOrg.canManage)}
                />
              </div>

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
                  placeholder="finance, quarterly, audit"
                  disabled={isSubmitting || (activeOrg !== null && !activeOrg.canManage)}
                />
              </div>

              <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(14rem, 1fr))', gap: 'var(--space-4)' }}>
                <div className="upload-field">
                  <label className="upload-label" htmlFor="upload-language">
                    Language code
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
          </Card>

          {/* Form Actions */}
          <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 'var(--space-4)', flexWrap: 'wrap', paddingTop: 'var(--space-2)' }}>
            <Button
              type="submit"
              variant="primary"
              disabled={isBlocked}
              isLoading={isSubmitting}
              iconLeft={<FolderKanban size={16} />}
            >
              {isSubmitting ? 'Uploading document…' : 'Upload document'}
            </Button>

            <span style={{ color: 'var(--color-muted)', fontSize: 'var(--font-size-metadata)' }}>
              {isBlocked
                ? activeOrg && !activeOrg.canManage
                  ? 'Your role does not allow uploading documents.'
                  : 'Choose a supported document and target collection to continue.'
                : 'Uploads are validated for integrity and stored in isolated organization storage.'}
            </span>
          </div>
        </div>
      </form>
    </PageContainer>
  )
}

export default UploadDocumentPage