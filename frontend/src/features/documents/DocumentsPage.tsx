import { useEffect, useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import { getCollections } from '../../app/collections/collectionsApi'
import {
  getDocuments,
  type DocumentListEntry,
} from '../../app/documents/documentsApi'
import {
  getOrganizations,
  getRole,
  resolveActiveOrganization,
} from '../roles-permissions/rolesPermissionsApi'
import { routePaths } from '../../app/router/routes'
import { DocumentTable } from './components/DocumentTable'

type StatusFilter = 'all' | 'active' | 'archived'

type DocumentsRenderState =
  | { kind: 'loading' }
  | {
      kind: 'success'
      documents: DocumentListEntry[]
      canManage: boolean
      orgName: string
    }
  | { kind: 'error' }

export function DocumentsPage() {
  const [state, setState] = useState<DocumentsRenderState>({ kind: 'loading' })
  const [statusFilter, setStatusFilter] = useState<StatusFilter>('all')

  useEffect(() => {
    let cancelled = false
    void (async () => {
      const orgsRes = await getOrganizations()
      if (cancelled) return
      if (orgsRes.kind !== 'success' || orgsRes.organizations.length === 0) {
        setState({ kind: 'error' })
        return
      }

      const activeOrg = resolveActiveOrganization(orgsRes.organizations)
      if (!activeOrg) {
        setState({ kind: 'error' })
        return
      }

      let canManage = false
      if (activeOrg.role_is_system && (activeOrg.role_name === 'owner' || activeOrg.role_name === 'admin')) {
        canManage = true
      } else if (activeOrg.role_id) {
        const roleRes = await getRole(activeOrg.id, activeOrg.role_id)
        if (roleRes.kind === 'success') {
          canManage = roleRes.role.permissions.some(
            (p) => p.name === 'documents.upload' || p.name === 'documents.manage',
          )
        }
      }

      const collectionsResult = await getCollections(activeOrg.id)
      if (cancelled) return
      if (collectionsResult.kind !== 'success') {
        setState({ kind: 'error' })
        return
      }

      const documentsResult = await getDocuments(collectionsResult.collections, activeOrg.id)
      if (cancelled) return

      if (documentsResult.kind === 'success') {
        setState({
          kind: 'success',
          documents: documentsResult.documents,
          canManage,
          orgName: activeOrg.name,
        })
        return
      }
      setState({ kind: 'error' })
    })()

    return () => {
      cancelled = true
    }
  }, [])

  const filteredDocuments = useMemo(() => {
    if (state.kind !== 'success') return []
    if (statusFilter === 'all') return state.documents
    return state.documents.filter(
      (entry) => entry.document.status.toLowerCase() === statusFilter,
    )
  }, [state, statusFilter])

  return (
    <section className="documents-page" aria-labelledby="documents-title">
      <header className="documents-header">
        <div className="crest-divider" aria-hidden="true"><span /><span /></div>
        <p className="eyebrow">
          Knowledge {state.kind === 'success' ? `· ${state.orgName}` : ''}
        </p>
        <h1 id="documents-title" className="documents-title">Documents</h1>
        <p className="documents-subheading">
          Controlled knowledge assets with version, status, and approval history in{' '}
          <strong>{state.kind === 'success' ? state.orgName : 'your organization'}</strong>.
          Every document belongs to a collection and carries its own review state.
        </p>
      </header>

      {state.kind === 'loading' && (
        <p className="documents-state" role="status" aria-live="polite">
          Loading documents…
        </p>
      )}

      {state.kind === 'error' && (
        <div className="documents-state documents-state-error" role="alert" aria-live="assertive">
          <p className="eyebrow">Unavailable</p>
          <p>Documents could not be loaded. Return shortly or sign out if the issue continues.</p>
        </div>
      )}

      {state.kind === 'success' && (
        <>
          <div className="documents-controls" style={{ flexWrap: 'wrap', gap: 'var(--space-3)' }}>
            <div style={{ display: 'flex', alignItems: 'center', gap: 'var(--space-3)' }}>
              <p className="eyebrow documents-summary">
                {`${filteredDocuments.length} of ${state.documents.length} documents`}
              </p>
              {/* Lifecycle status filter tabs */}
              <div
                role="group"
                aria-label="Filter documents by status"
                style={{
                  display: 'inline-flex',
                  background: 'var(--color-surface, #1e1e24)',
                  padding: '2px',
                  borderRadius: '6px',
                  border: '1px solid var(--color-border, #333)',
                }}
              >
                {(['all', 'active', 'archived'] as const).map((filter) => (
                  <button
                    key={filter}
                    type="button"
                    onClick={() => setStatusFilter(filter)}
                    style={{
                      padding: '0.2rem 0.6rem',
                      fontSize: '0.75rem',
                      textTransform: 'capitalize',
                      fontWeight: statusFilter === filter ? 600 : 400,
                      background: statusFilter === filter ? 'var(--color-brand, #2563eb)' : 'transparent',
                      color: statusFilter === filter ? '#fff' : 'var(--color-muted, #888)',
                      border: 'none',
                      borderRadius: '4px',
                      cursor: 'pointer',
                    }}
                  >
                    {filter}
                  </button>
                ))}
              </div>
            </div>

            {state.canManage && (
              <Link className="documents-action" to={routePaths.documentUpload}>
                Add knowledge
              </Link>
            )}
          </div>

          {filteredDocuments.length === 0 ? (
            <div className="documents-empty">
              <p>
                {statusFilter === 'all'
                  ? 'No documents have been added to this organization yet.'
                  : `No ${statusFilter} documents found in this organization.`}
              </p>
              {state.canManage && statusFilter === 'all' && (
                <Link className="documents-action" to={routePaths.documentUpload}>
                  Add knowledge
                </Link>
              )}
            </div>
          ) : (
            <DocumentTable documents={filteredDocuments} />
          )}

          <p className="documents-footnote">
            Documents are persisted securely with tenant isolation, checksum verification, and version tracking. Access is governed by your organization role and permissions.
          </p>
        </>
      )}
    </section>
  )
}

export default DocumentsPage
