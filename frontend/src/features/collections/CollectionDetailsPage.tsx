import { useEffect, useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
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
import { CollectionMark } from './components/CollectionMark'

type DetailRenderState =
  | { kind: 'loading'; collectionId: string }
  | { kind: 'success'; collectionId: string; detail: CollectionDetail; canManage: boolean; orgId: string }
  | { kind: 'missing'; collectionId: string }
  | { kind: 'error'; collectionId: string; message?: string }

function formatDate(iso: string): string {
  return new Date(iso).toLocaleDateString(undefined, {
    day: 'numeric',
    month: 'short',
    year: 'numeric',
  })
}

function documentStatusLabel(status: KnowledgeDocumentStatus): string {
  return status.charAt(0).toUpperCase() + status.slice(1)
}

function CollectionDocumentList({ detail }: { detail: CollectionDetail }) {
  const { collection, documents } = detail

  if (documents.length === 0) {
    return <p className="collection-detail-empty">This shelf does not hold any documents yet.</p>
  }

  return (
    <ul className="collection-document-list" aria-label={`Documents in ${collection.name}`}>
      {documents.map((document) => (
        <li key={document.id} className="collection-document-item">
          <div className="collection-document-head">
            <span className="collection-document-type">{document.fileType}</span>
            <StatusChip
              status={document.status}
              label={documentStatusLabel(document.status)}
              ariaLabel={`Status: ${documentStatusLabel(document.status)}`}
            />
          </div>
          <p className="collection-document-name">
            <Link
              className="documents-title-link"
              to={`${routePaths.documents}/${document.id}`}
            >
              {document.name}
            </Link>
          </p>
          <p className="collection-document-metadata">
            {document.version}
            {' · '}
            {document.uploaderName}
            {' · Updated '}
            {formatDate(document.updatedAt)}
          </p>
        </li>
      ))}
    </ul>
  )
}

export function CollectionDetailsPage() {
  const { collectionId = '' } = useParams()
  const navigate = useNavigate()
  const [state, setState] = useState<DetailRenderState>({
    kind: 'loading',
    collectionId: '',
  })
  const [deleting, setDeleting] = useState(false)
  const [deleteSubmitting, setDeleteSubmitting] = useState(false)
  const [errorMessage, setErrorMessage] = useState<string | null>(null)

  useEffect(() => {
    let cancelled = false
    void (async () => {
      const orgsRes = await getOrganizations()
      if (cancelled) return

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
      if (cancelled) return

      if (result.kind === 'success') {
        setState({
          kind: 'success',
          collectionId,
          detail: result.detail,
          canManage,
          orgId: orgId || result.detail.collection.organization_id,
        })
        return
      }

      setState({
        kind: result.kind === 'not_found' ? 'missing' : 'error',
        collectionId,
        message: 'message' in result ? result.message : undefined,
      })
    })()

    return () => {
      cancelled = true
    }
  }, [collectionId])

  const view: DetailRenderState =
    state.collectionId === collectionId ? state : { kind: 'loading', collectionId }

  const handleDelete = async () => {
    if (view.kind !== 'success') return
    setDeleteSubmitting(true)
    setErrorMessage(null)

    try {
      const result = await deleteCollection(view.orgId, collectionId)
      if (result.kind === 'success') {
        navigate(routePaths.collections)
      } else {
        const errorText =
          'message' in result && typeof result.message === 'string'
            ? result.message
            : 'Failed to delete collection.'
        setErrorMessage(errorText)
      }
    } finally {
      setDeleteSubmitting(false)
    }
  }

  return (
    <section className="collections-page collection-detail-page" aria-labelledby="collection-detail-title">
      <nav className="collection-detail-back" aria-label="Breadcrumb">
        <Link to={routePaths.collections}>← All collections</Link>
      </nav>

      {view.kind === 'loading' && (
        <>
          <div className="crest-divider" aria-hidden="true"><span /><span /></div>
          <p className="eyebrow">Knowledge</p>
          <h1 id="collection-detail-title" className="collections-title">Loading collection…</h1>
          <p className="collections-state" role="status" aria-live="polite">Preparing this knowledge shelf.</p>
        </>
      )}

      {view.kind === 'missing' && (
        <>
          <div className="crest-divider" aria-hidden="true"><span /><span /></div>
          <p className="eyebrow">Knowledge</p>
          <h1 id="collection-detail-title" className="collections-title">Collection not found</h1>
          <p className="collections-state" role="alert" aria-live="assertive">
            This collection does not exist or is no longer available. Return to Collections to choose another shelf.
          </p>
        </>
      )}

      {view.kind === 'error' && (
        <>
          <div className="crest-divider" aria-hidden="true"><span /><span /></div>
          <p className="eyebrow">Knowledge</p>
          <h1 id="collection-detail-title" className="collections-title">Collection unavailable</h1>
          <p className="collections-state collections-state-error" role="alert" aria-live="assertive">
            {view.message ?? 'This collection could not be loaded. Return shortly or sign out if the issue continues.'}
          </p>
        </>
      )}

      {view.kind === 'success' && (
        <>
          <header className="collection-detail-header">
            <div className="crest-divider" aria-hidden="true"><span /><span /></div>
            <p className="eyebrow">Knowledge shelf</p>
            <div className="collection-detail-title-row">
              <CollectionMark variant={view.detail.collection.mark} />
              <h1 id="collection-detail-title" className="collections-title collection-detail-title">
                {view.detail.collection.name}
              </h1>
            </div>
            {view.detail.collection.description && (
              <p className="collections-subheading">{view.detail.collection.description}</p>
            )}

            {view.detail.collection.tags && view.detail.collection.tags.length > 0 && (
              <div className="collection-detail-tags" aria-label="Collection tags">
                {view.detail.collection.tags.map((tag) => (
                  <span key={tag} className="collection-tag-pill">
                    #{tag}
                  </span>
                ))}
              </div>
            )}
          </header>

          <dl className="collection-detail-summary">
            <div className="collection-detail-stat">
              <dt>Documents</dt>
              <dd>{view.detail.collection.documentCount}</dd>
            </div>
            <div className="collection-detail-stat">
              <dt>Status</dt>
              <dd style={{ textTransform: 'capitalize' }}>{view.detail.collection.status}</dd>
            </div>
            <div className="collection-detail-stat">
              <dt>Visibility</dt>
              <dd style={{ textTransform: 'capitalize' }}>{view.detail.collection.visibility}</dd>
            </div>
            <div className="collection-detail-stat">
              <dt>Updated</dt>
              <dd>{formatDate(view.detail.collection.updatedAt)}</dd>
            </div>
          </dl>

          <p className="collection-detail-steward">
            <span className="eyebrow">Steward</span>
            <span className="collection-detail-steward-value">
              {view.detail.collection.stewardGroup}
              {view.detail.collection.owner && (
                <> ({view.detail.collection.owner.email})</>
              )}
            </span>
          </p>

          <p className="collection-detail-access">
            Documents in this shelf are controlled knowledge. Access is decided by
            your role and permissions, not by the collection itself.
          </p>

          {view.canManage && (
            <div className="collection-detail-actions">
              {!deleting ? (
                <button
                  type="button"
                  className="collections-button-danger"
                  onClick={() => setDeleting(true)}
                >
                  Delete collection
                </button>
              ) : (
                <div className="collections-confirm" role="alert" style={{ marginTop: 0 }}>
                  <p className="eyebrow">Delete shelf</p>
                  <p>Are you sure you want to permanently delete this collection?</p>
                  {errorMessage && <p className="collections-field-error">{errorMessage}</p>}
                  <div className="collections-confirm-actions">
                    <button
                      type="button"
                      className="collections-button-danger"
                      onClick={handleDelete}
                      disabled={deleteSubmitting}
                    >
                      {deleteSubmitting ? 'Deleting…' : 'Yes, delete'}
                    </button>
                    <button
                      type="button"
                      className="collections-button-secondary"
                      onClick={() => setDeleting(false)}
                      disabled={deleteSubmitting}
                    >
                      Cancel
                    </button>
                  </div>
                </div>
              )}
            </div>
          )}

          <section className="collection-detail-documents" aria-labelledby="collection-documents-title">
            <div className="collection-detail-documents-head">
              <h2 id="collection-documents-title" className="collection-detail-documents-title">
                Documents
              </h2>
              <p className="eyebrow">
                {`${view.detail.documents.length.toString()} shown · Metadata only`}
              </p>
            </div>
            <CollectionDocumentList detail={view.detail} />
          </section>
        </>
      )}
    </section>
  )
}

export default CollectionDetailsPage
