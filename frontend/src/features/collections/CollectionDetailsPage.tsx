import { useCallback, useEffect, useMemo, useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import {
  ArrowLeft,
  Files,
  Building2,
  Trash2,
  Upload,
  Calendar,
  User,
  Shield,
  Plus,
  Eye,
} from 'lucide-react'
import { routePaths } from '../../app/router/routes'
import {
  deleteCollection,
  getCollectionDetail,
  type CollectionDetail,
  type GetCollectionDetailResult,
  type KnowledgeDocumentStatus,
} from '../../app/collections/collectionsApi'
import {
  getOrganizations,
  resolveActiveOrganization,
} from '../roles-permissions/rolesPermissionsApi'
import { StatusChip } from '../../components/ui/StatusChip'
import { Badge } from '../../components/ui/Badge'
import { PageContainer } from '../../components/ui/PageContainer'
import { Button } from '../../components/ui/Button'
import { DetailHero } from '../../components/ui/DetailHero'
import { Tabs, type TabItem } from '../../components/ui/Tabs'
import { Card } from '../../components/ui/Card'
import { ConfirmationDialog } from '../../components/ui/ConfirmationDialog'
import { EmptyState } from '../../components/ui/EmptyState'
import { SearchInput } from '../../components/ui/SearchInput'
import { useToast } from '../../components/ui/useToast'
import { CollectionMark } from './components/CollectionMark'

type DetailRenderState =
  | { kind: 'loading'; collectionId: string }
  | { kind: 'success'; collectionId: string; detail: CollectionDetail; canManage: boolean; orgId: string }
  | { kind: 'missing'; collectionId: string }
  | { kind: 'error'; collectionId: string; message?: string }

function formatDate(iso: string): string {
  try {
    return new Date(iso).toLocaleDateString(undefined, {
      month: 'short',
      day: 'numeric',
      year: 'numeric',
    })
  } catch {
    return iso
  }
}

function documentStatusLabel(status: KnowledgeDocumentStatus): string {
  return status.charAt(0).toUpperCase() + status.slice(1)
}

export function CollectionDetailsPage() {
  const { collectionId = '' } = useParams<{ collectionId: string }>()
  const navigate = useNavigate()
  const toast = useToast()

  const [state, setState] = useState<DetailRenderState>({
    kind: 'loading',
    collectionId,
  })

  // Tabs state: 'documents' | 'sharing' | 'settings'
  const [activeTab, setActiveTab] = useState('documents')

  // Documents search within collection
  const [docSearch, setDocSearch] = useState('')

  // Delete collection confirmation
  const [isDeleteDialogOpen, setIsDeleteDialogOpen] = useState(false)
  const [deleteSubmitting, setDeleteSubmitting] = useState(false)

  const loadDetail = useCallback(async () => {
    setState({ kind: 'loading', collectionId })
    const orgsRes = await getOrganizations()

    let canManage = false
    let orgId = ''
    if (orgsRes.kind === 'success' && orgsRes.organizations.length > 0) {
      const organization = resolveActiveOrganization(orgsRes.organizations)
      if (organization) {
        orgId = organization.id
        canManage =
          organization.role_is_system &&
          (organization.role_name === 'owner' || organization.role_name === 'admin')
      }
    }

    const result: GetCollectionDetailResult = await getCollectionDetail(collectionId, orgId || undefined)

    if (result.kind === 'success') {
      const effectiveOrgId = orgId || result.detail.collection.organization_id
      setState({
        kind: 'success',
        collectionId,
        detail: result.detail,
        canManage,
        orgId: effectiveOrgId,
      })
      return
    }

    setState({
      kind: result.kind === 'not_found' ? 'missing' : 'error',
      collectionId,
      message: 'message' in result ? result.message : undefined,
    })
  }, [collectionId])

  useEffect(() => {
    let cancelled = false
    void (async () => {
      if (!cancelled) {
        await loadDetail()
      }
    })()
    return () => {
      cancelled = true
    }
  }, [loadDetail])

  const view: DetailRenderState = useMemo(() => (
    state.collectionId === collectionId ? state : { kind: 'loading', collectionId }
  ), [state, collectionId])

  // Delete collection handler
  const handleDeleteConfirm = async () => {
    if (view.kind !== 'success') return
    setDeleteSubmitting(true)

    try {
      const result = await deleteCollection(view.orgId, collectionId)
      if (result.kind === 'success') {
        toast.success('Collection shelf deleted.')
        navigate(routePaths.collections, { replace: true })
      } else {
        const errorText =
          result.kind === 'forbidden' || result.kind === 'not_found'
            ? result.message
            : 'Failed to delete collection.'
        toast.error(errorText)
      }
    } finally {
      setDeleteSubmitting(false)
    }
  }

  // Filtered documents
  const filteredDocuments = useMemo(() => {
    if (view.kind !== 'success') return []
    const docs = view.detail.documents
    if (!docSearch.trim()) return docs
    const q = docSearch.toLowerCase()
    return docs.filter(
      (d) =>
        d.name.toLowerCase().includes(q) ||
        (d.uploaderName && d.uploaderName.toLowerCase().includes(q)) ||
        d.fileType.toLowerCase().includes(q),
    )
  }, [view, docSearch])

  // Fallback states
  if (view.kind === 'loading') {
    return (
      <PageContainer className="collection-detail-workspace">
        <div className="collection-detail-back-bar">
          <Link to={routePaths.collections} className="cc-breadcrumb-back">
            <ArrowLeft size={16} />
            <span>Back to Collections</span>
          </Link>
        </div>
        <div className="cc-collection-detail-skeleton">
          <div className="skeleton-title-box" />
          <div className="skeleton-tabs-box" />
          <div className="skeleton-content-box" />
        </div>
      </PageContainer>
    )
  }

  if (view.kind === 'missing' || view.kind === 'error') {
    return (
      <PageContainer className="collection-detail-workspace">
        <div className="collection-detail-back-bar">
          <Link to={routePaths.collections} className="cc-breadcrumb-back">
            <ArrowLeft size={16} />
            <span>Back to Collections</span>
          </Link>
        </div>
        <EmptyState
          icon={<Building2 size={36} />}
          title={view.kind === 'missing' ? 'Collection Not Found' : 'Shelf Unavailable'}
          description={
            view.kind === 'missing'
              ? 'This collection does not exist or has been removed from your organization.'
              : view.message || 'Could not load this collection shelf at this time.'
          }
          action={
            <Button variant="outline" onClick={() => navigate(routePaths.collections)}>
              Return to Collections
            </Button>
          }
        />
      </PageContainer>
    )
  }

  const { collection } = view.detail
  const isEmpty = collection.documentCount === 0

  const tabs: TabItem[] = [
    {
      id: 'documents',
      label: `Documents (${view.detail.documents.length})`,
      icon: <Files size={15} />,
    },
    {
      id: 'settings',
      label: 'Shelf Information',
      icon: <Building2 size={15} />,
    },
  ]

  return (
    <PageContainer className="collection-detail-workspace">
      {/* Breadcrumb Back Link */}
      <div className="collection-detail-back-bar">
        <Link to={routePaths.collections} className="cc-breadcrumb-back">
          <ArrowLeft size={15} />
          <span>Collections</span>
        </Link>
        <span className="cc-breadcrumb-separator">/</span>
        <span className="cc-breadcrumb-current">{collection.name}</span>
      </div>

      {/* Redesigned Collection Detail Header via shared DetailHero */}
      <DetailHero
        icon={<CollectionMark size="lg" />}
        title={collection.name}
        badges={
          <>
            {collection.status === 'archived' ? (
              <StatusChip status="inactive" label="Archived" ariaLabel="Status: Archived" />
            ) : isEmpty ? (
              <Badge size="sm" tone="neutral" variant="subtle">Empty shelf</Badge>
            ) : (
              <StatusChip
                status={collection.knowledgeStatus ?? 'pending'}
                label={
                  collection.knowledgeStatus === 'approved'
                    ? 'Approved'
                    : collection.knowledgeStatus === 'pending'
                      ? 'Awaiting Approval'
                      : 'Processing'
                }
              />
            )}
            <Badge
              size="sm"
              tone={collection.visibility === 'public' ? 'info' : collection.visibility === 'internal' ? 'brand' : 'neutral'}
              variant="subtle"
            >
              {collection.visibility}
            </Badge>
          </>
        }
        description={collection.description || 'No detailed description specified for this knowledge shelf.'}
        actions={
          view.canManage && (
            <Link to={routePaths.documentUpload}>
              <Button variant="primary" size="sm" iconLeft={<Upload size={15} />}>
                Upload Document
              </Button>
            </Link>
          )
        }
      />

      {/* KPI Stats Strip */}
      <div className="cc-collection-kpi-grid">
        <div className="cc-collection-kpi-card">
          <span className="kpi-label">Total Documents</span>
          <span className="kpi-value">{collection.documentCount}</span>
        </div>
        <div className="cc-collection-kpi-card">
          <span className="kpi-label">Approved Knowledge</span>
          <span className="kpi-value is-success">{collection.approvedCount}</span>
        </div>
        <div className="cc-collection-kpi-card">
          <span className="kpi-label">Awaiting Review</span>
          <span className="kpi-value is-warning">{collection.awaitingApprovalCount}</span>
        </div>
      </div>

      {/* Section Tabs Navigation */}
      <div className="cc-collection-tabs-wrap">
        <Tabs tabs={tabs} activeTab={activeTab} onChange={setActiveTab} variant="pill" />
      </div>

      {/* Tab 1: Documents in Collection */}
      {activeTab === 'documents' && (
        <section className="cc-collection-tab-pane" aria-labelledby="shelf-documents-heading">
          <div className="cc-collection-docs-toolbar">
            <SearchInput
              placeholder="Search documents in this collection…"
              value={docSearch}
              onChange={(e) => setDocSearch(e.target.value)}
              className="cc-collection-doc-search"
            />
            {view.canManage && (
              <Link to={routePaths.documentUpload}>
                <Button variant="primary" size="sm" iconLeft={<Plus size={15} />}>
                  Add Document
                </Button>
              </Link>
            )}
          </div>

          {filteredDocuments.length === 0 ? (
            <EmptyState
              icon={<Files size={32} />}
              title={docSearch ? 'No matching documents' : 'Shelf is empty'}
              description={
                docSearch
                  ? `No documents match "${docSearch}" in this collection.`
                  : 'No documents have been uploaded to this knowledge shelf yet.'
              }
              action={
                view.canManage && !docSearch ? (
                  <Link to={routePaths.documentUpload}>
                    <Button variant="primary" iconLeft={<Upload size={15} />}>
                      Upload first document
                    </Button>
                  </Link>
                ) : undefined
              }
            />
          ) : (
            <div className="cc-collection-docs-list" role="list">
              {filteredDocuments.map((doc) => (
                <div key={doc.id} className="cc-collection-doc-row" role="listitem">
                  <div className="cc-doc-row-left">
                    <span className="cc-doc-format-pill">{doc.fileType.toUpperCase()}</span>
                    <div className="cc-doc-row-details">
                      <Link to={`${routePaths.documents}/${doc.id}`} className="cc-doc-row-name">
                        {doc.name}
                      </Link>
                      <div className="cc-doc-row-meta">
                        <span>Version {doc.version}</span>
                        <span className="cc-meta-dot">·</span>
                        <span>Uploaded by {doc.uploaderName || 'Staff'}</span>
                        <span className="cc-meta-dot">·</span>
                        <span>Updated {formatDate(doc.updatedAt)}</span>
                      </div>
                    </div>
                  </div>

                  <div className="cc-doc-row-right">
                    <StatusChip status={doc.status} label={documentStatusLabel(doc.status)} />
                    <Link to={`${routePaths.documents}/${doc.id}`} className="cc-doc-row-view-btn">
                      <Eye size={15} />
                      <span>View</span>
                    </Link>
                  </div>
                </div>
              ))}
            </div>
          )}
        </section>
      )}

      {/* Shelf Information & Details */}
      {/* Tab 2: Shelf Information & Management */}
      {activeTab === 'settings' && (
        <section className="cc-collection-tab-pane" aria-labelledby="shelf-info-heading">
          <div className="cc-shelf-info-grid">
            <Card title="Shelf Specifications" className="cc-info-card">
              <dl className="cc-spec-list">
                <div className="cc-spec-row">
                  <dt><Building2 size={15} /> Primary Department</dt>
                  <dd>{collection.department?.name || 'Organization-wide (General)'}</dd>
                </div>
                <div className="cc-spec-row">
                  <dt><User size={15} /> Lead Steward</dt>
                  <dd>{collection.stewardGroup}</dd>
                </div>
                <div className="cc-spec-row">
                  <dt><Shield size={15} /> Visibility Level</dt>
                  <dd style={{ textTransform: 'capitalize' }}>{collection.visibility}</dd>
                </div>
                <div className="cc-spec-row">
                  <dt><Calendar size={15} /> Created At</dt>
                  <dd>{formatDate(collection.createdAt)}</dd>
                </div>
                <div className="cc-spec-row">
                  <dt><Calendar size={15} /> Last Updated</dt>
                  <dd>{formatDate(collection.updatedAt)}</dd>
                </div>
              </dl>
            </Card>

            <Card title="Topic Tags" className="cc-info-card">
              {collection.tags && collection.tags.length > 0 ? (
                <div className="cc-shelf-tag-cloud">
                  {collection.tags.map((tag) => (
                    <Badge key={tag} tone="brand" variant="subtle" size="md">
                      #{tag}
                    </Badge>
                  ))}
                </div>
              ) : (
                <p className="cc-muted-text">No topic tags assigned to this collection.</p>
              )}
            </Card>
          </div>

          {view.canManage && (
            <div className="cc-danger-zone-card">
              <div className="cc-danger-info">
                <h3>Delete Collection Shelf</h3>
                <p>
                  Permanently delete this collection. Any documents residing in this shelf will become
                  unassigned. This action cannot be reversed.
                </p>
              </div>
              <Button
                variant="danger"
                iconLeft={<Trash2 size={16} />}
                onClick={() => setIsDeleteDialogOpen(true)}
              >
                Delete Shelf
              </Button>
            </div>
          )}
        </section>
      )}

      {/* Delete Collection Confirmation Dialog */}
      <ConfirmationDialog
        isOpen={isDeleteDialogOpen}
        title="Delete Knowledge Shelf?"
        message={`Are you sure you want to permanently delete "${collection.name}"? Documents in this collection will not be destroyed, but their shelf organization will be removed.`}
        confirmLabel={deleteSubmitting ? 'Deleting…' : 'Delete Collection'}
        variant="danger"
        isLoading={deleteSubmitting}
        onConfirm={() => void handleDeleteConfirm()}
        onClose={() => !deleteSubmitting && setIsDeleteDialogOpen(false)}
      />
    </PageContainer>
  )
}
export default CollectionDetailsPage
