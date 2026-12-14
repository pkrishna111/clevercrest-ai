import { useCallback, useEffect, useMemo, useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import {
  ArrowLeft,
  Download,
  Eye,
  Pencil,
  RefreshCw,
  Trash2,
  Archive,
  RotateCcw,
  Send,
  FileText,
  Clock,
  ShieldCheck,
  FolderKanban,
  Copy,
  Check,
  AlertCircle,
} from 'lucide-react'
import { routePaths } from '../../app/router/routes'
import { useAuth } from '../../app/auth/useAuth'
import { getCollections } from '../../app/collections/collectionsApi'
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
import { PageContainer } from '../../components/ui/PageContainer'
import { StatusChip } from '../../components/ui/StatusChip'
import { Badge } from '../../components/ui/Badge'
import { Card } from '../../components/ui/Card'
import { Button } from '../../components/ui/Button'
import { Tabs, type TabItem } from '../../components/ui/Tabs'
import { Modal } from '../../components/ui/Modal'
import { ConfirmationDialog } from '../../components/ui/ConfirmationDialog'
import { EmptyState } from '../../components/ui/EmptyState'
import { DataTable, type ColumnDef } from '../../components/ui/DataTable'
import { DetailHero } from '../../components/ui/DetailHero'
import { useToast } from '../../components/ui/useToast'

type DetailTab = 'overview' | 'versions' | 'governance' | 'settings'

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
  const toast = useToast()

  const [state, setState] = useState<DetailRenderState>({
    kind: 'loading',
    documentId,
  })
  const [activeTab, setActiveTab] = useState<DetailTab>('overview')
  const [copiedChecksum, setCopiedChecksum] = useState(false)

  // Edit metadata modal state
  const [editingMetadata, setEditingMetadata] = useState(false)
  const [editName, setEditName] = useState('')
  const [editDescription, setEditDescription] = useState('')
  const [editTags, setEditTags] = useState('')
  const [editLanguage, setEditLanguage] = useState('')
  const [editExpiry, setEditExpiry] = useState('')
  const [editCollectionId, setEditCollectionId] = useState('')
  const [availableCollections, setAvailableCollections] = useState<{ id: string; name: string }[]>([])
  const [metadataSubmitting, setMetadataSubmitting] = useState(false)

  // Replace content modal state
  const [replacingContent, setReplacingContent] = useState(false)
  const [replacementFile, setReplacementFile] = useState<File | null>(null)
  const [replaceSubmitting, setReplaceSubmitting] = useState(false)
  const [replaceError, setReplaceError] = useState<string | null>(null)

  // Lifecycle & Delete confirmation dialog state
  const [archivingSubmitting, setArchivingSubmitting] = useState(false)
  const [restoringSubmitting, setRestoringSubmitting] = useState(false)
  const [deleteConfirmOpen, setDeleteConfirmOpen] = useState(false)
  const [deleteSubmitting, setDeleteSubmitting] = useState(false)

  // Version restore dialog state
  const [restoreVersionTarget, setRestoreVersionTarget] = useState<ApiDocumentVersion | null>(null)
  const [restoringVersionSubmitting, setRestoringVersionSubmitting] = useState(false)

  // Submit for review state
  const [submittingForReview, setSubmittingForReview] = useState(false)
  const [reviewNote, setReviewNote] = useState('')
  const [reviewSubmitting, setReviewSubmitting] = useState(false)

  // Version history state
  const [versions, setVersions] = useState<ApiDocumentVersion[]>([])
  const [versionsLoading, setVersionsLoading] = useState(false)
  const [versionsError, setVersionsError] = useState<string | null>(null)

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

  const handleCopyChecksum = (checksum: string) => {
    void navigator.clipboard.writeText(checksum)
    setCopiedChecksum(true)
    toast.success('SHA-256 checksum copied to clipboard.')
    setTimeout(() => setCopiedChecksum(false), 2000)
  }

  const handleUpdateMetadata = async (e: React.FormEvent) => {
    e.preventDefault()
    if (state.kind !== 'success') return

    setMetadataSubmitting(true)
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
      toast.success('Document metadata updated successfully.')
    } else {
      const err = res.kind === 'validation' ? res.message : 'Failed to update metadata.'
      toast.error(err)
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
      toast.success(`Document replaced. Now at Version ${res.document.current_version_number}.`)
      void loadVersions(state.orgId)
      void loadReviewDetails(state.orgId)
    } else {
      const err = res.kind === 'validation' ? res.message : 'Failed to replace file content.'
      setReplaceError(err)
      toast.error(err)
    }
  }

  const handleRestoreVersionConfirm = async () => {
    if (state.kind !== 'success' || !restoreVersionTarget) return

    setRestoringVersionSubmitting(true)
    const res = await restoreDocumentVersion(documentId, restoreVersionTarget.id, state.orgId)
    setRestoringVersionSubmitting(false)

    if (res.kind === 'success') {
      setState({
        ...state,
        document: res.document,
      })
      toast.success(`Restored to Version ${restoreVersionTarget.version_number}. Now at Version ${res.document.current_version_number}.`)
      setRestoreVersionTarget(null)
      void loadVersions(state.orgId)
    } else {
      const msg = 'message' in res && res.message ? res.message : 'Failed to restore document version.'
      toast.error(msg)
    }
  }

  const handleArchive = async () => {
    if (state.kind !== 'success') return

    setArchivingSubmitting(true)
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
      toast.success('Document archived successfully.')
    } else {
      toast.error('Failed to archive document.')
    }
  }

  const handleRestore = async () => {
    if (state.kind !== 'success') return

    setRestoringSubmitting(true)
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
      toast.success('Document restored to active status.')
    } else {
      const msg = 'message' in res ? res.message : 'Failed to restore document.'
      toast.error(msg)
    }
  }

  const handleDelete = async () => {
    if (state.kind !== 'success') return

    setDeleteSubmitting(true)
    const res = await deleteDocument(documentId, state.orgId)
    setDeleteSubmitting(false)

    if (res.kind === 'success') {
      toast.success('Document deleted successfully.')
      navigate(routePaths.documents, { replace: true })
    } else {
      const msg = 'message' in res ? res.message : res.kind === 'unauthenticated' ? 'Session expired.' : 'Network error.'
      toast.error(msg || 'Failed to delete document.')
      setDeleteConfirmOpen(false)
    }
  }

  const handleSubmitReview = async (e: React.FormEvent) => {
    e.preventDefault()
    if (state.kind !== 'success') return

    setReviewSubmitting(true)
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
      toast.success('Document submitted for governance review.')
      void loadVersions(state.orgId)
      void loadReviewDetails(state.orgId)
    } else {
      toast.error(res.message)
    }
  }

  const isOwner = Boolean(
    currentUser && state.kind === 'success' && currentUser.id === state.document.created_by_user_id,
  )
  const canEditMetadata = state.kind === 'success' && (state.canManage || (state.canUpload && isOwner))
  const canReplace = state.kind === 'success' && (state.canManage || (state.canUpload && isOwner))
  const canRestoreVersion = state.kind === 'success' && (state.canManage || (state.canUpload && isOwner))
  const canDeleteDoc = state.kind === 'success' && (state.canManage || (state.canDelete && isOwner))
  const canReviewOrManage = state.kind === 'success' && (state.canReview || state.canManage)
  const isUnderActiveReview =
    state.kind === 'success' &&
    (state.document.approval_status === 'submitted' || state.document.approval_status === 'under_review')

  const isUploader = state.kind === 'success' && Boolean(currentUser?.id && currentUser.id === state.document.created_by_user_id)
  const canSeeGovernance = state.kind === 'success' && (state.canReview || state.canManage || isUploader)
  const canSeeSettings = state.kind === 'success' && (state.canManage || isUploader)

  const tabItems: TabItem[] = useMemo(() => {
    const items: TabItem[] = [
      { id: 'overview', label: 'Overview & Preview' },
      { id: 'versions', label: 'Version History', count: versions.length },
    ]
    if (canSeeGovernance) {
      items.push({
        id: 'governance',
        label: 'Governance & Review',
        count: reviewDetails?.approvalHistory?.length || undefined,
      })
    }
    if (canSeeSettings) {
      items.push({ id: 'settings', label: 'Settings & Lifecycle' })
    }
    return items
  }, [versions.length, reviewDetails?.approvalHistory?.length, canSeeGovernance, canSeeSettings])

  // Derived effective tab respecting permission boundaries without cascading effect renders
  const effectiveActiveTab: DetailTab =
    (activeTab === 'governance' && !canSeeGovernance) || (activeTab === 'settings' && !canSeeSettings)
      ? 'overview'
      : activeTab

  // Version table columns
  const versionColumns: ColumnDef<ApiDocumentVersion>[] = [
    {
      key: 'version_number',
      header: 'Version',
      width: '6.5rem',
      cell: (v) => (
        <div style={{ display: 'inline-flex', alignItems: 'center', gap: 'var(--space-2)' }}>
          <Badge tone={v.is_current ? 'brand' : 'neutral'} size="sm">
            {`v${v.version_number}`}
          </Badge>
          {v.is_current && (
            <Badge variant="outline" size="sm" style={{ borderColor: 'var(--color-brand)', color: 'var(--color-brand-strong)' }}>
              Current
            </Badge>
          )}
        </div>
      ),
    },
    {
      key: 'file_name',
      header: 'File Name',
      cell: (v) => <span style={{ fontWeight: 600, color: 'var(--color-ink)' }}>{v.file_name}</span>,
    },
    {
      key: 'approval_status',
      header: 'Status',
      cell: (v) => <StatusChip status={v.approval_status ?? 'draft'} />,
    },
    {
      key: 'file_size_bytes',
      header: 'Size',
      cell: (v) => formatFileSize(v.file_size_bytes),
    },
    {
      key: 'checksum',
      header: 'SHA-256 Checksum',
      cell: (v) => (
        <code
          title={v.checksum}
          style={{
            fontSize: '0.75rem',
            padding: '2px 6px',
            background: 'var(--color-surface-muted)',
            borderRadius: '4px',
            fontFamily: 'monospace',
          }}
        >
          {v.checksum.slice(0, 8)}…{v.checksum.slice(-6)}
        </code>
      ),
    },
    {
      key: 'created_at',
      header: 'Date',
      cell: (v) => formatDateTime(v.created_at),
    },
    {
      key: 'actions',
      header: 'Actions',
      align: 'right',
      cell: (v) => {
        if (state.kind !== 'success') return null
        return (
          <div style={{ display: 'inline-flex', alignItems: 'center', gap: 'var(--space-2)', justifyContent: 'flex-end' }}>
            {state.canDownload && (
              <a
                href={getDocumentVersionContentUrl(state.orgId, state.document.id, v.id, true)}
                download
                target="_blank"
                rel="noopener noreferrer"
                title={`Download Version ${v.version_number}`}
                style={{ textDecoration: 'none' }}
              >
                <Button variant="ghost" size="sm" iconLeft={<Download size={14} />}>
                  Download
                </Button>
              </a>
            )}
            <a
              href={getDocumentVersionContentUrl(state.orgId, state.document.id, v.id, false)}
              target="_blank"
              rel="noopener noreferrer"
              title={`View Version ${v.version_number}`}
              style={{ textDecoration: 'none' }}
            >
              <Button variant="ghost" size="sm" iconLeft={<Eye size={14} />}>
                View
              </Button>
            </a>
            {canRestoreVersion && !v.is_current && state.document.status !== 'archived' && (
              <Button
                variant="secondary"
                size="sm"
                disabled={isUnderActiveReview}
                onClick={() => setRestoreVersionTarget(v)}
                title={
                  isUnderActiveReview
                    ? 'Cannot restore version while document is under active review'
                    : `Restore Version ${v.version_number} as Current`
                }
              >
                Restore
              </Button>
            )}
          </div>
        )
      },
    },
  ]

  return (
    <PageContainer>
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

      {state.kind === 'loading' && (
        <div style={{ padding: 'var(--space-8) 0', textAlign: 'center' }}>
          <p style={{ color: 'var(--color-muted)', fontSize: 'var(--font-size-body)' }}>
            Retrieving document and version details…
          </p>
        </div>
      )}

      {state.kind === 'missing' && (
        <EmptyState
          title="Document Not Found"
          description="This document does not exist in the active organization or has been removed. Switch organizations or return to the documents catalog."
          icon={<FileText size={40} />}
          action={
            <Link to={routePaths.documents} style={{ textDecoration: 'none' }}>
              <Button variant="primary">Return to Documents</Button>
            </Link>
          }
        />
      )}

      {state.kind === 'error' && (
        <EmptyState
          title="Document Unavailable"
          description={state.message ?? 'This document could not be loaded.'}
          icon={<AlertCircle size={40} style={{ color: 'var(--color-critical)' }} />}
          action={
            <Link to={routePaths.documents} style={{ textDecoration: 'none' }}>
              <Button variant="secondary">Return to Documents</Button>
            </Link>
          }
        />
      )}

      {state.kind === 'success' && (
        <div style={{ display: 'grid', gap: 'var(--space-6)' }}>
          {/* Card-Style Document Detail Header via shared DetailHero */}
          <DetailHero
            icon={<FileText size={24} />}
            title={state.document.name}
            badges={
              <>
                <Badge size="sm" tone="brand" variant="subtle">
                  {state.document.file_type.toUpperCase()}
                </Badge>
                {state.document.status === 'archived' ? (
                  <StatusChip status="inactive" label="Archived" ariaLabel="Status: Archived" />
                ) : (
                  <StatusChip
                    status={state.document.approval_status ?? 'draft'}
                  />
                )}
                <Badge size="sm" tone="neutral" variant="outline">
                  v{state.document.current_version_number}
                </Badge>
              </>
            }
            description={state.document.description || 'No description provided.'}
            actions={
              <>
                {state.canDownload && (
                  <a
                    href={getDocumentContentUrl(state.orgId, state.document.id, true)}
                    download
                    target="_blank"
                    rel="noopener noreferrer"
                    style={{ textDecoration: 'none' }}
                  >
                    <Button variant="secondary" iconLeft={<Download size={15} />}>
                      Download
                    </Button>
                  </a>
                )}

                <a
                  href={getDocumentContentUrl(state.orgId, state.document.id, false)}
                  target="_blank"
                  rel="noopener noreferrer"
                  style={{ textDecoration: 'none' }}
                >
                  <Button variant="secondary" iconLeft={<Eye size={15} />}>
                    View file
                  </Button>
                </a>

                {state.document.status !== 'archived' && (
                  <>
                    {(state.document.approval_status === 'draft' ||
                      state.document.approval_status === 'revision_requested' ||
                      !state.document.approval_status) && (
                      <Button
                        variant="primary"
                        iconLeft={<Send size={15} />}
                        onClick={() => {
                          setSubmittingForReview(true)
                          setActiveTab('governance')
                        }}
                      >
                        {state.document.approval_status === 'revision_requested'
                          ? 'Resubmit for review'
                          : 'Submit for review'}
                      </Button>
                    )}

                    {isUnderActiveReview && canReviewOrManage && (
                      <Link
                        to={`${routePaths.approvalQueue}/${state.document.id}`}
                        style={{ textDecoration: 'none' }}
                      >
                        <Button variant="primary" iconLeft={<ShieldCheck size={15} />}>
                          Approval queue →
                        </Button>
                      </Link>
                    )}
                  </>
                )}
              </>
            }
          />

          {/* Tags list if present */}
          {state.document.tags && state.document.tags.length > 0 && (
            <div style={{ display: 'flex', alignItems: 'center', gap: 'var(--space-2)', flexWrap: 'wrap', marginTop: '-0.5rem' }}>
              {state.document.tags.map((tag) => (
                <span
                  key={tag}
                  style={{
                    display: 'inline-flex',
                    alignItems: 'center',
                    padding: '0.15rem 0.5rem',
                    borderRadius: '9999px',
                    fontSize: '0.75rem',
                    fontWeight: 500,
                    background: 'var(--color-surface-muted)',
                    color: 'var(--color-muted)',
                    border: '1px solid var(--color-border)',
                  }}
                >
                  #{tag}
                </span>
              ))}
            </div>
          )}

          {/* High-level KPI / Stat Strip */}
          <div
            style={{
              display: 'grid',
              gridTemplateColumns: 'repeat(auto-fit, minmax(10.5rem, 1fr))',
              gap: 'var(--space-3)',
            }}
          >
            <Card variant="default" style={{ padding: 'var(--space-4)' }}>
              <span style={{ fontSize: '0.72rem', textTransform: 'uppercase', letterSpacing: '0.06em', color: 'var(--color-muted)', fontWeight: 600 }}>
                Target Shelf
              </span>
              <div style={{ marginTop: 'var(--space-1)' }}>
                <Link
                  to={`${routePaths.collections}/${state.document.collection_id}`}
                  style={{
                    color: 'var(--color-brand-strong)',
                    fontWeight: 600,
                    textDecoration: 'none',
                    display: 'inline-flex',
                    alignItems: 'center',
                    gap: '4px',
                  }}
                >
                  <FolderKanban size={14} />
                  <span>{state.document.collection_name || 'Shelf'}</span>
                </Link>
              </div>
            </Card>

            <Card variant="default" style={{ padding: 'var(--space-4)' }}>
              <span style={{ fontSize: '0.72rem', textTransform: 'uppercase', letterSpacing: '0.06em', color: 'var(--color-muted)', fontWeight: 600 }}>
                Lifecycle
              </span>
              <div style={{ marginTop: 'var(--space-1)' }}>
                <StatusChip status={state.document.status} />
              </div>
            </Card>

            <Card variant="default" style={{ padding: 'var(--space-4)' }}>
              <span style={{ fontSize: '0.72rem', textTransform: 'uppercase', letterSpacing: '0.06em', color: 'var(--color-muted)', fontWeight: 600 }}>
                Governance
              </span>
              <div style={{ marginTop: 'var(--space-1)' }}>
                <StatusChip status={state.document.approval_status ?? 'draft'} />
              </div>
            </Card>

            <Card variant="default" style={{ padding: 'var(--space-4)' }}>
              <span style={{ fontSize: '0.72rem', textTransform: 'uppercase', letterSpacing: '0.06em', color: 'var(--color-muted)', fontWeight: 600 }}>
                Current Version
              </span>
              <p style={{ margin: 'var(--space-1) 0 0', fontWeight: 600, color: 'var(--color-ink)' }}>
                {`Version ${state.document.current_version_number}`}
              </p>
            </Card>

            <Card variant="default" style={{ padding: 'var(--space-4)' }}>
              <span style={{ fontSize: '0.72rem', textTransform: 'uppercase', letterSpacing: '0.06em', color: 'var(--color-muted)', fontWeight: 600 }}>
                File Size
              </span>
              <p style={{ margin: 'var(--space-1) 0 0', fontWeight: 600, color: 'var(--color-ink)' }}>
                {formatFileSize(state.document.current_version?.file_size_bytes || 0)}
              </p>
            </Card>

            <Card variant="default" style={{ padding: 'var(--space-4)' }}>
              <span style={{ fontSize: '0.72rem', textTransform: 'uppercase', letterSpacing: '0.06em', color: 'var(--color-muted)', fontWeight: 600 }}>
                Last Updated
              </span>
              <p style={{ margin: 'var(--space-1) 0 0', fontWeight: 600, color: 'var(--color-ink)' }}>
                {formatDate(state.document.updated_at)}
              </p>
            </Card>
          </div>

          {/* Prominent Revision Requested Notice */}
          {state.document.approval_status === 'revision_requested' && (isOwner || canReviewOrManage) && (
            <Card
              variant="default"
              style={{
                borderLeft: '4px solid var(--color-warning, #d97706)',
                background: 'color-mix(in srgb, var(--color-warning, #d97706) 8%, var(--color-surface))',
                padding: 'var(--space-5)',
              }}
            >
              <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', flexWrap: 'wrap', gap: 'var(--space-2)' }}>
                <div style={{ display: 'flex', alignItems: 'center', gap: 'var(--space-2)' }}>
                  <AlertCircle size={20} style={{ color: 'var(--color-warning, #d97706)' }} />
                  <span style={{ fontWeight: 700, color: 'var(--color-warning, #d97706)', textTransform: 'uppercase', fontSize: '0.78rem', letterSpacing: '0.06em' }}>
                    Revision Requested by Governance Reviewer
                  </span>
                </div>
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
                  background: 'var(--color-surface)',
                  borderLeft: '3px solid var(--color-warning, #d97706)',
                  borderRadius: 'var(--radius-sm)',
                }}
              >
                <p style={{ fontSize: '0.75rem', fontWeight: 600, textTransform: 'uppercase', letterSpacing: '0.06em', color: 'var(--color-muted)', margin: '0 0 var(--space-2)' }}>
                  Reviewer Feedback / Decision Notes:
                </p>
                <p style={{ margin: 0, color: 'var(--color-ink)', fontSize: '0.95rem', lineHeight: 1.6, whiteSpace: 'pre-wrap' }}>
                  {reviewDetails?.currentReview?.decisionComment ||
                    reviewDetails?.approvalHistory?.find((h) => h.action.toLowerCase().includes('revision'))?.comment ||
                    'No specific comments were recorded by the reviewer.'}
                </p>
              </div>

              {isOwner && (
                <div style={{ marginTop: 'var(--space-4)', display: 'flex', alignItems: 'center', gap: 'var(--space-3)' }}>
                  <Button variant="primary" size="sm" onClick={() => setReplacingContent(true)}>
                    Replace file
                  </Button>
                  <Button variant="secondary" size="sm" onClick={() => setEditingMetadata(true)}>
                    Edit metadata
                  </Button>
                  <Button
                    variant="secondary"
                    size="sm"
                    onClick={() => {
                      setSubmittingForReview(true)
                      setActiveTab('governance')
                    }}
                  >
                    Resubmit for review
                  </Button>
                </div>
              )}
            </Card>
          )}

          {/* Main Tabbed Interface */}
          <Tabs
            tabs={tabItems}
            activeTab={effectiveActiveTab}
            onChange={(id) => setActiveTab(id as DetailTab)}
          />

          {/* Tab 1: Overview & Content */}
          {effectiveActiveTab === 'overview' && (
            <div style={{ display: 'grid', gap: 'var(--space-5)' }}>
              {/* Current Version Technical Specification Card */}
              {state.document.current_version && (
                <Card variant="default" style={{ padding: 'var(--space-5)' }}>
                  <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginBottom: 'var(--space-4)', borderBottom: '1px solid var(--color-border)', paddingBottom: 'var(--space-3)' }}>
                    <h3 style={{ margin: 0, fontSize: '1rem', fontWeight: 600, color: 'var(--color-ink)' }}>
                      Current Version Technical Details
                    </h3>
                    <Badge tone="brand">
                      {`v${state.document.current_version.version_number}`}
                    </Badge>
                  </div>

                  <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(18rem, 1fr))', gap: 'var(--space-4)' }}>
                    <div>
                      <span style={{ fontSize: 'var(--font-size-metadata)', color: 'var(--color-muted)' }}>File Name</span>
                      <p style={{ margin: '2px 0 0', fontWeight: 600, color: 'var(--color-ink)', overflowWrap: 'anywhere' }}>
                        {state.document.current_version.file_name}
                      </p>
                    </div>

                    <div>
                      <span style={{ fontSize: 'var(--font-size-metadata)', color: 'var(--color-muted)' }}>MIME Type</span>
                      <p style={{ margin: '2px 0 0', fontWeight: 600, color: 'var(--color-ink)' }}>
                        {state.document.current_version.mime_type}
                      </p>
                    </div>

                    <div>
                      <span style={{ fontSize: 'var(--font-size-metadata)', color: 'var(--color-muted)' }}>Uploaded Timestamp</span>
                      <p style={{ margin: '2px 0 0', fontWeight: 600, color: 'var(--color-ink)' }}>
                        {formatDateTime(state.document.current_version.created_at)}
                      </p>
                    </div>

                    <div>
                      <span style={{ fontSize: 'var(--font-size-metadata)', color: 'var(--color-muted)' }}>Uploader</span>
                      <p style={{ margin: '2px 0 0', fontWeight: 600, color: 'var(--color-ink)' }}>
                        {state.document.created_by_name || 'Organization Member'}
                      </p>
                    </div>

                    <div style={{ gridColumn: '1 / -1' }}>
                      <span style={{ fontSize: 'var(--font-size-metadata)', color: 'var(--color-muted)' }}>SHA-256 Checksum</span>
                      <div style={{ display: 'flex', alignItems: 'center', gap: 'var(--space-2)', marginTop: '4px' }}>
                        <code
                          style={{
                            padding: 'var(--space-2) var(--space-3)',
                            background: 'var(--color-surface-muted)',
                            borderRadius: 'var(--radius-button)',
                            color: 'var(--color-ink)',
                            fontFamily: 'monospace',
                            fontSize: '0.84rem',
                            flex: 1,
                            overflowWrap: 'anywhere',
                            border: '1px solid var(--color-border)',
                          }}
                        >
                          {state.document.current_version.checksum}
                        </code>
                        <Button
                          variant="secondary"
                          size="sm"
                          iconLeft={copiedChecksum ? <Check size={14} /> : <Copy size={14} />}
                          onClick={() => handleCopyChecksum(state.document.current_version!.checksum)}
                        >
                          {copiedChecksum ? 'Copied' : 'Copy'}
                        </Button>
                      </div>
                    </div>
                  </div>
                </Card>
              )}

              {/* Asset Metadata & Parameters */}
              <Card variant="default" style={{ padding: 'var(--space-5)' }}>
                <h3 style={{ margin: '0 0 var(--space-4)', fontSize: '1rem', fontWeight: 600, color: 'var(--color-ink)' }}>
                  Governance & Asset Parameters
                </h3>
                <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(14rem, 1fr))', gap: 'var(--space-4)' }}>
                  <div>
                    <span style={{ fontSize: 'var(--font-size-metadata)', color: 'var(--color-muted)' }}>Language</span>
                    <p style={{ margin: '2px 0 0', fontWeight: 600, color: 'var(--color-ink)' }}>
                      {state.document.language ? state.document.language.toUpperCase() : 'None (System Default)'}
                    </p>
                  </div>

                  <div>
                    <span style={{ fontSize: 'var(--font-size-metadata)', color: 'var(--color-muted)' }}>Expiry Date</span>
                    <p style={{ margin: '2px 0 0', fontWeight: 600, color: 'var(--color-ink)' }}>
                      {formatDate(state.document.expiry)}
                    </p>
                  </div>

                  <div>
                    <span style={{ fontSize: 'var(--font-size-metadata)', color: 'var(--color-muted)' }}>Created Date</span>
                    <p style={{ margin: '2px 0 0', fontWeight: 600, color: 'var(--color-ink)' }}>
                      {formatDate(state.document.created_at)}
                    </p>
                  </div>

                  {state.canManage && (
                    <div>
                      <span style={{ fontSize: 'var(--font-size-metadata)', color: 'var(--color-muted)' }}>Tenant Scope</span>
                      <p style={{ margin: '2px 0 0', fontWeight: 500, fontFamily: 'monospace', fontSize: '0.82rem', color: 'var(--color-muted)' }}>
                        {state.orgId}
                      </p>
                    </div>
                  )}
                </div>
              </Card>
            </div>
          )}

          {/* Tab 2: Version History */}
          {effectiveActiveTab === 'versions' && (
            <div style={{ display: 'grid', gap: 'var(--space-4)' }}>
              <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', flexWrap: 'wrap', gap: 'var(--space-2)' }}>
                <div>
                  <h3 style={{ margin: 0, fontSize: '1.1rem', fontWeight: 600 }}>Version History</h3>
                  <p style={{ margin: '2px 0 0', fontSize: 'var(--font-size-metadata)', color: 'var(--color-muted)' }}>
                    Auditable, immutable history of document uploads. Each version preserves original checksums.
                  </p>
                </div>
                {canReplace && (
                  <Button variant="secondary" iconLeft={<RefreshCw size={15} />} onClick={() => setReplacingContent(true)}>
                    Replace with new version
                  </Button>
                )}
              </div>

              {versionsError && (
                <Card variant="default" style={{ borderLeft: '4px solid var(--color-critical)', padding: 'var(--space-4)' }}>
                  <p style={{ margin: 0, color: 'var(--color-critical)' }}>{versionsError}</p>
                </Card>
              )}

              <DataTable
                columns={versionColumns}
                data={versions}
                keyExtractor={(v) => v.id}
                isLoading={versionsLoading}
                emptyTitle="No historical versions"
                emptyDescription="This document has no recorded versions yet."
                ariaLabel="Document versions"
              />
            </div>
          )}

          {/* Tab 3: Governance & Review */}
          {effectiveActiveTab === 'governance' && (
            <div style={{ display: 'grid', gap: 'var(--space-5)' }}>
              {/* Submission Form Card (when in draft or revision requested) */}
              {(submittingForReview || state.document.approval_status === 'draft' || state.document.approval_status === 'revision_requested') && (
                <Card variant="default" style={{ padding: 'var(--space-5)' }}>
                  <h3 style={{ margin: '0 0 var(--space-2)', fontSize: '1rem', fontWeight: 600, color: 'var(--color-ink)' }}>
                    {state.document.approval_status === 'revision_requested'
                      ? 'Resubmit Document for Review'
                      : 'Submit Document to Governance Queue'}
                  </h3>
                  <p style={{ margin: '0 0 var(--space-4)', fontSize: 'var(--font-size-metadata)', color: 'var(--color-muted)' }}>
                    Place this document into the organizational review queue for governance approval.
                  </p>

                  <form onSubmit={handleSubmitReview} style={{ display: 'grid', gap: 'var(--space-3)' }}>
                    <div>
                      <label htmlFor="submit-review-note" style={{ display: 'block', fontSize: 'var(--font-size-metadata)', fontWeight: 600, color: 'var(--color-ink)', marginBottom: 'var(--space-1)' }}>
                        Reviewer submission note / context (optional)
                      </label>
                      <textarea
                        id="submit-review-note"
                        value={reviewNote}
                        onChange={(e) => setReviewNote(e.target.value)}
                        rows={3}
                        placeholder="Describe what was changed, compliance notes, or reviewer instructions…"
                        style={{
                          width: '100%',
                          padding: 'var(--space-3)',
                          borderRadius: 'var(--radius-button)',
                          border: '1px solid var(--color-border)',
                          background: 'var(--color-surface)',
                          color: 'var(--color-text)',
                          fontSize: 'var(--font-size-body)',
                        }}
                      />
                    </div>

                    <div style={{ display: 'flex', alignItems: 'center', gap: 'var(--space-2)' }}>
                      <Button
                        type="submit"
                        variant="primary"
                        isLoading={reviewSubmitting}
                        iconLeft={<Send size={15} />}
                      >
                        {reviewSubmitting ? 'Submitting…' : 'Submit for review'}
                      </Button>
                      {submittingForReview && (
                        <Button
                          type="button"
                          variant="ghost"
                          onClick={() => setSubmittingForReview(false)}
                        >
                          Cancel
                        </Button>
                      )}
                    </div>
                  </form>
                </Card>
              )}

              {/* Approval History Audit Trail */}
              <Card variant="default" style={{ padding: 'var(--space-5)' }}>
                <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginBottom: 'var(--space-4)' }}>
                  <div>
                    <h3 style={{ margin: 0, fontSize: '1rem', fontWeight: 600, color: 'var(--color-ink)' }}>
                      Governance Audit History
                    </h3>
                    <p style={{ margin: '2px 0 0', fontSize: 'var(--font-size-metadata)', color: 'var(--color-muted)' }}>
                      Immutable record of claims, status changes, and reviewer decisions.
                    </p>
                  </div>
                  <StatusChip status={state.document.approval_status || 'draft'} />
                </div>

                {reviewLoading && (
                  <p style={{ color: 'var(--color-muted)', fontSize: 'var(--font-size-metadata)' }}>
                    Loading review history…
                  </p>
                )}

                {!reviewLoading && (!reviewDetails || reviewDetails.approvalHistory.length === 0) ? (
                  <EmptyState
                    title="No review records"
                    description={
                      !isOwner && !canReviewOrManage
                        ? 'Review history and decision comments are confidential to document authors and reviewers.'
                        : 'No review records found. This document has not yet completed a governance cycle.'
                    }
                    icon={<Clock size={36} />}
                  />
                ) : reviewDetails && reviewDetails.approvalHistory.length > 0 ? (
                  <ol className="approval-history-list" aria-label="Governance review history" style={{ margin: 0, padding: 0, listStyle: 'none', display: 'grid', gap: 'var(--space-3)' }}>
                    {reviewDetails.approvalHistory.map((event) => (
                      <li
                        key={event.id}
                        style={{
                          padding: 'var(--space-3) var(--space-4)',
                          background: 'var(--color-surface-muted)',
                          borderRadius: 'var(--radius-button)',
                          border: '1px solid var(--color-border)',
                        }}
                      >
                        <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', flexWrap: 'wrap', gap: 'var(--space-2)' }}>
                          <span style={{ fontWeight: 600, color: 'var(--color-ink)', textTransform: 'capitalize' }}>
                            {event.action}
                          </span>
                          <span style={{ fontSize: 'var(--font-size-metadata)', color: 'var(--color-muted)' }}>
                            {formatDateTime(event.occurredAt)}
                          </span>
                        </div>
                        <p style={{ margin: 'var(--space-1) 0 0', fontSize: 'var(--font-size-metadata)', color: 'var(--color-text)' }}>
                          Actor: <strong>{event.actorName}</strong>
                        </p>
                        {event.comment && (
                          <div
                            style={{
                              marginTop: 'var(--space-2)',
                              padding: 'var(--space-2) var(--space-3)',
                              background: 'var(--color-surface)',
                              borderLeft: '3px solid var(--color-brand)',
                              borderRadius: 'var(--radius-sm)',
                              fontStyle: 'italic',
                              color: 'var(--color-ink)',
                              fontSize: 'var(--font-size-metadata)',
                            }}
                          >
                            "{event.comment}"
                          </div>
                        )}
                      </li>
                    ))}
                  </ol>
                ) : null}
              </Card>
            </div>
          )}

          {/* Tab 4: Settings & Lifecycle */}
          {effectiveActiveTab === 'settings' && (
            <div style={{ display: 'grid', gap: 'var(--space-5)' }}>
              {/* Management Controls Card */}
              <Card variant="default" style={{ padding: 'var(--space-5)' }}>
                <h3 style={{ margin: '0 0 var(--space-2)', fontSize: '1rem', fontWeight: 600, color: 'var(--color-ink)' }}>
                  Document Operations
                </h3>
                <p style={{ margin: '0 0 var(--space-4)', fontSize: 'var(--font-size-metadata)', color: 'var(--color-muted)' }}>
                  Manage asset metadata, replace document binary files, or adjust lifecycle states.
                </p>

                <div style={{ display: 'flex', alignItems: 'center', gap: 'var(--space-3)', flexWrap: 'wrap' }}>
                  {canEditMetadata && (
                    <Button
                      variant="secondary"
                      iconLeft={<Pencil size={15} />}
                      onClick={() => setEditingMetadata(true)}
                    >
                      Edit metadata
                    </Button>
                  )}

                  {canReplace && (
                    <Button
                      variant="secondary"
                      iconLeft={<RefreshCw size={15} />}
                      onClick={() => setReplacingContent(true)}
                    >
                      Replace file content
                    </Button>
                  )}

                  {state.canManage && state.document.status !== 'archived' && (
                    <Button
                      variant="secondary"
                      iconLeft={<Archive size={15} />}
                      isLoading={archivingSubmitting}
                      onClick={handleArchive}
                    >
                      Archive document
                    </Button>
                  )}

                  {state.canManage && state.document.status === 'archived' && (
                    <Button
                      variant="primary"
                      iconLeft={<RotateCcw size={15} />}
                      isLoading={restoringSubmitting}
                      onClick={handleRestore}
                    >
                      Restore to active
                    </Button>
                  )}
                </div>
              </Card>

              {/* Danger Zone */}
              {canDeleteDoc && (
                <Card
                  variant="default"
                  style={{
                    padding: 'var(--space-5)',
                    borderLeft: '4px solid var(--color-critical)',
                  }}
                >
                  <h3 style={{ margin: '0 0 var(--space-2)', fontSize: '1rem', fontWeight: 600, color: 'var(--color-critical)' }}>
                    Danger Zone
                  </h3>
                  <p style={{ margin: '0 0 var(--space-4)', fontSize: 'var(--font-size-metadata)', color: 'var(--color-muted)' }}>
                    Permanently delete this document and all historical versions. This action is irreversible and immediately purges storage binaries.
                  </p>

                  <Button
                    variant="danger"
                    iconLeft={<Trash2 size={15} />}
                    onClick={() => {
                      if (isUnderActiveReview) {
                        toast.error('Cannot delete document while it is in an active review cycle (submitted or under review). Complete or withdraw the review first.')
                        return
                      }
                      if (
                        (state.document.approval_status === 'approved' || state.document.approval_status === 'published') &&
                        !state.canManage
                      ) {
                        toast.error('Cannot delete an approved knowledge asset. Deletion of approved documents requires document management permissions.')
                        return
                      }
                      setDeleteConfirmOpen(true)
                    }}
                  >
                    Delete document
                  </Button>
                </Card>
              )}
            </div>
          )}

          {/* Modal: Edit Metadata */}
          <Modal
            isOpen={editingMetadata}
            onClose={() => setEditingMetadata(false)}
            title="Edit Document Metadata"
            subtitle="Update descriptive parameters, tags, or assign to a different collection."
            size="md"
          >
            <form onSubmit={handleUpdateMetadata} style={{ display: 'grid', gap: 'var(--space-4)' }}>
              <div>
                <label htmlFor="modal-edit-doc-name" style={{ display: 'block', fontSize: 'var(--font-size-metadata)', fontWeight: 600, marginBottom: 'var(--space-1)' }}>
                  Document Name *
                </label>
                <input
                  id="modal-edit-doc-name"
                  type="text"
                  value={editName}
                  onChange={(e) => setEditName(e.target.value)}
                  required
                  maxLength={255}
                  style={{
                    width: '100%',
                    padding: '0 var(--space-3)',
                    height: '2.5rem',
                    borderRadius: 'var(--radius-button)',
                    border: '1px solid var(--color-border)',
                    background: 'var(--color-surface)',
                    color: 'var(--color-text)',
                  }}
                />
              </div>

              {availableCollections.length > 0 && (
                <div>
                  <label htmlFor="modal-edit-doc-collection" style={{ display: 'block', fontSize: 'var(--font-size-metadata)', fontWeight: 600, marginBottom: 'var(--space-1)' }}>
                    Target Collection
                  </label>
                  <select
                    id="modal-edit-doc-collection"
                    value={editCollectionId}
                    onChange={(e) => setEditCollectionId(e.target.value)}
                    style={{
                      width: '100%',
                      padding: '0 var(--space-3)',
                      height: '2.5rem',
                      borderRadius: 'var(--radius-button)',
                      border: '1px solid var(--color-border)',
                      background: 'var(--color-surface)',
                      color: 'var(--color-text)',
                    }}
                  >
                    {availableCollections.map((col) => (
                      <option key={col.id} value={col.id}>
                        {col.name}
                      </option>
                    ))}
                  </select>
                </div>
              )}

              <div>
                <label htmlFor="modal-edit-doc-desc" style={{ display: 'block', fontSize: 'var(--font-size-metadata)', fontWeight: 600, marginBottom: 'var(--space-1)' }}>
                  Description
                </label>
                <textarea
                  id="modal-edit-doc-desc"
                  value={editDescription}
                  onChange={(e) => setEditDescription(e.target.value)}
                  rows={3}
                  maxLength={2000}
                  style={{
                    width: '100%',
                    padding: 'var(--space-2) var(--space-3)',
                    borderRadius: 'var(--radius-button)',
                    border: '1px solid var(--color-border)',
                    background: 'var(--color-surface)',
                    color: 'var(--color-text)',
                  }}
                />
              </div>

              <div>
                <label htmlFor="modal-edit-doc-tags" style={{ display: 'block', fontSize: 'var(--font-size-metadata)', fontWeight: 600, marginBottom: 'var(--space-1)' }}>
                  Tags (comma-separated)
                </label>
                <input
                  id="modal-edit-doc-tags"
                  type="text"
                  value={editTags}
                  onChange={(e) => setEditTags(e.target.value)}
                  placeholder="finance, policy, legal"
                  style={{
                    width: '100%',
                    padding: '0 var(--space-3)',
                    height: '2.5rem',
                    borderRadius: 'var(--radius-button)',
                    border: '1px solid var(--color-border)',
                    background: 'var(--color-surface)',
                    color: 'var(--color-text)',
                  }}
                />
              </div>

              <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 'var(--space-3)' }}>
                <div>
                  <label htmlFor="modal-edit-doc-lang" style={{ display: 'block', fontSize: 'var(--font-size-metadata)', fontWeight: 600, marginBottom: 'var(--space-1)' }}>
                    Language Code
                  </label>
                  <input
                    id="modal-edit-doc-lang"
                    type="text"
                    value={editLanguage}
                    onChange={(e) => setEditLanguage(e.target.value)}
                    placeholder="en"
                    maxLength={10}
                    style={{
                      width: '100%',
                      padding: '0 var(--space-3)',
                      height: '2.5rem',
                      borderRadius: 'var(--radius-button)',
                      border: '1px solid var(--color-border)',
                      background: 'var(--color-surface)',
                      color: 'var(--color-text)',
                    }}
                  />
                </div>

                <div>
                  <label htmlFor="modal-edit-doc-expiry" style={{ display: 'block', fontSize: 'var(--font-size-metadata)', fontWeight: 600, marginBottom: 'var(--space-1)' }}>
                    Expiry Date
                  </label>
                  <input
                    id="modal-edit-doc-expiry"
                    type="date"
                    value={editExpiry}
                    onChange={(e) => setEditExpiry(e.target.value)}
                    style={{
                      width: '100%',
                      padding: '0 var(--space-3)',
                      height: '2.5rem',
                      borderRadius: 'var(--radius-button)',
                      border: '1px solid var(--color-border)',
                      background: 'var(--color-surface)',
                      color: 'var(--color-text)',
                    }}
                  />
                </div>
              </div>

              <div style={{ display: 'flex', justifyContent: 'flex-end', gap: 'var(--space-2)', marginTop: 'var(--space-3)' }}>
                <Button type="button" variant="secondary" onClick={() => setEditingMetadata(false)}>
                  Cancel
                </Button>
                <Button type="submit" variant="primary" isLoading={metadataSubmitting} disabled={!editName.trim()}>
                  Save metadata
                </Button>
              </div>
            </form>
          </Modal>

          {/* Modal: Replace Content */}
          <Modal
            isOpen={replacingContent}
            onClose={() => {
              setReplacingContent(false)
              setReplacementFile(null)
            }}
            title="Replace Document Content"
            subtitle={`Upload a new file version. Version counter will increment to v${state.document.current_version_number + 1}.`}
            size="md"
          >
            <form onSubmit={handleReplaceContent} style={{ display: 'grid', gap: 'var(--space-4)' }}>
              <div>
                <label htmlFor="modal-replace-file-input" style={{ display: 'block', fontSize: 'var(--font-size-metadata)', fontWeight: 600, marginBottom: 'var(--space-1)' }}>
                  Choose replacement file
                </label>
                <input
                  id="modal-replace-file-input"
                  type="file"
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
                  style={{
                    width: '100%',
                    padding: 'var(--space-2)',
                    borderRadius: 'var(--radius-button)',
                    border: '1px solid var(--color-border)',
                    background: 'var(--color-surface)',
                  }}
                />
                {replaceError && (
                  <p style={{ color: 'var(--color-critical)', fontSize: 'var(--font-size-metadata)', marginTop: '4px' }}>
                    {replaceError}
                  </p>
                )}
                {replacementFile && (
                  <p style={{ fontSize: 'var(--font-size-metadata)', color: 'var(--color-muted)', marginTop: '4px' }}>
                    Selected: <strong>{replacementFile.name}</strong> ({formatFileSize(replacementFile.size)})
                  </p>
                )}
              </div>

              <div style={{ display: 'flex', justifyContent: 'flex-end', gap: 'var(--space-2)', marginTop: 'var(--space-3)' }}>
                <Button
                  type="button"
                  variant="secondary"
                  onClick={() => {
                    setReplacingContent(false)
                    setReplacementFile(null)
                  }}
                >
                  Cancel
                </Button>
                <Button
                  type="submit"
                  variant="primary"
                  isLoading={replaceSubmitting}
                  disabled={!replacementFile || Boolean(replaceError)}
                >
                  Upload new version
                </Button>
              </div>
            </form>
          </Modal>

          {/* Confirmation: Restore Version */}
          <ConfirmationDialog
            isOpen={Boolean(restoreVersionTarget)}
            onClose={() => setRestoreVersionTarget(null)}
            onConfirm={handleRestoreVersionConfirm}
            title="Restore Document Version"
            message={`Restore Version ${restoreVersionTarget?.version_number} (${restoreVersionTarget?.file_name}) as the current version? A new auditable version will be created with this content.`}
            confirmLabel="Restore version"
            variant="primary"
            isLoading={restoringVersionSubmitting}
          />

          {/* Confirmation: Delete Document */}
          <ConfirmationDialog
            isOpen={deleteConfirmOpen}
            onClose={() => setDeleteConfirmOpen(false)}
            onConfirm={handleDelete}
            title="Delete Document"
            message={`Are you sure you want to permanently delete "${state.document.name}" and all historical versions? Storage files will be purged immediately.`}
            confirmLabel="Yes, delete document"
            variant="danger"
            isLoading={deleteSubmitting}
          />
        </div>
      )}
    </PageContainer>
  )
}

export default DocumentDetailPage
