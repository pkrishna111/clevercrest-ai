import { useEffect, useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import { Plus, FileText } from 'lucide-react'
import { getCollections } from '../../app/collections/collectionsApi'
import {
  getDocuments,
  getMySubmissions,
  type DocumentListEntry,
} from '../../app/documents/documentsApi'
import {
  getOrganizations,
  getRole,
  resolveActiveOrganization,
} from '../roles-permissions/rolesPermissionsApi'
import { routePaths } from '../../app/router/routes'
import { PageContainer } from '../../components/ui/PageContainer'
import { PageHeader } from '../../components/ui/PageHeader'
import { Tabs, type TabItem } from '../../components/ui/Tabs'
import { SearchInput } from '../../components/ui/SearchInput'
import { Button } from '../../components/ui/Button'
import { EmptyState } from '../../components/ui/EmptyState'
import { Select } from '../../components/ui/Select'
import { SegmentedControl } from '../../components/ui/SegmentedControl'
import { KnowledgeFilterBar } from '../../components/ui/KnowledgeFilterBar'
import { DocumentTable } from './components/DocumentTable'

type ViewTab = 'all' | 'mine'
type StatusFilter = 'all' | 'active' | 'archived'

type DocumentsRenderState =
  | { kind: 'loading' }
  | {
      kind: 'success'
      allDocuments: DocumentListEntry[]
      mySubmissions: DocumentListEntry[]
      canManage: boolean
      orgName: string
      orgId: string
    }
  | { kind: 'error' }

export function DocumentsPage() {
  const [state, setState] = useState<DocumentsRenderState>({ kind: 'loading' })
  const [viewTab, setViewTab] = useState<ViewTab>('all')
  const [statusFilter, setStatusFilter] = useState<StatusFilter>('all')
  const [searchQuery, setSearchQuery] = useState('')
  const [selectedCollection, setSelectedCollection] = useState<string>('all')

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

      const [documentsResult, mySubmissionsResult] = await Promise.all([
        getDocuments(collectionsResult.collections, activeOrg.id),
        getMySubmissions(activeOrg.id),
      ])
      if (cancelled) return

      if (documentsResult.kind === 'success') {
        setState({
          kind: 'success',
          allDocuments: documentsResult.documents,
          mySubmissions: mySubmissionsResult.kind === 'success' ? mySubmissionsResult.documents : [],
          canManage,
          orgName: activeOrg.name,
          orgId: activeOrg.id,
        })
        return
      }
      setState({ kind: 'error' })
    })()

    return () => {
      cancelled = true
    }
  }, [])

  const currentList = useMemo(() => {
    if (state.kind !== 'success') return []
    return viewTab === 'all' ? state.allDocuments : state.mySubmissions
  }, [state, viewTab])

  // Extract unique collections from current list for filtering
  const availableCollections = useMemo(() => {
    if (state.kind !== 'success') return []
    const map = new Map<string, string>()
    for (const d of state.allDocuments) {
      if (!map.has(d.collectionId)) {
        map.set(d.collectionId, d.collectionName)
      }
    }
    return Array.from(map.entries()).map(([id, name]) => ({ id, name }))
  }, [state])

  const filteredDocuments = useMemo(() => {
    let list = currentList

    // Status filter
    if (statusFilter !== 'all') {
      list = list.filter(
        (entry) => (entry.raw?.status || entry.document.status).toLowerCase() === statusFilter,
      )
    }

    // Collection filter
    if (selectedCollection !== 'all') {
      list = list.filter((entry) => entry.collectionId === selectedCollection)
    }

    // Search query filter
    if (searchQuery.trim()) {
      const q = searchQuery.toLowerCase().trim()
      list = list.filter(
        (entry) =>
          entry.document.name.toLowerCase().includes(q) ||
          entry.collectionName.toLowerCase().includes(q) ||
          entry.document.uploaderName.toLowerCase().includes(q) ||
          entry.document.fileType.toLowerCase().includes(q) ||
          (entry.raw?.tags && entry.raw.tags.some((t) => t.toLowerCase().includes(q))),
      )
    }

    return list
  }, [currentList, statusFilter, selectedCollection, searchQuery])

  const tabItems: TabItem[] = useMemo(() => {
    const allCount = state.kind === 'success' ? state.allDocuments.length : 0
    const mineCount = state.kind === 'success' ? state.mySubmissions.length : 0
    return [
      {
        id: 'all',
        label: 'All Published Knowledge',
        count: allCount,
      },
      {
        id: 'mine',
        label: 'My Submissions',
        count: mineCount,
      },
    ]
  }, [state])

  return (
    <PageContainer>
      <PageHeader
        title="Documents"
        contextPill={state.kind === 'success' ? `Knowledge · ${state.orgName}` : 'Organization Knowledge'}
        description={`Controlled knowledge assets with version, status, and approval history in ${
          state.kind === 'success' ? state.orgName : 'your organization'
        }. Every document belongs to a shelf and carries its own review state.`}
        actions={
          state.kind === 'success' && state.canManage ? (
            <Link to={routePaths.documentUpload} style={{ textDecoration: 'none' }}>
              <Button variant="primary" iconLeft={<Plus size={16} />}>
                Add knowledge
              </Button>
            </Link>
          ) : undefined
        }
      />

      {state.kind === 'loading' && (
        <div style={{ padding: 'var(--space-8) 0', textAlign: 'center' }}>
          <p style={{ color: 'var(--color-muted)', fontSize: 'var(--font-size-body)' }}>
            Loading organization documents…
          </p>
        </div>
      )}

      {state.kind === 'error' && (
        <EmptyState
          title="Documents Unavailable"
          description="Documents could not be loaded for your organization. Please ensure your active organization is selected or refresh."
          showCrestMark
        />
      )}

      {state.kind === 'success' && (
        <div style={{ display: 'grid', gap: 'var(--space-5)' }}>
          {/* Main Navigation Tabs: All Knowledge vs My Submissions */}
          <Tabs
            tabs={tabItems}
            activeTab={viewTab}
            onChange={(tabId) => {
              setViewTab(tabId as ViewTab)
              setStatusFilter('all')
            }}
          />

          {/* Controls bar: KnowledgeFilterBar with standard 2-row layout */}
          <KnowledgeFilterBar
            search={
              <SearchInput
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.target.value)}
                onClear={() => setSearchQuery('')}
                placeholder="Search documents by name, tag, or uploader…"
                aria-label="Search documents"
              />
            }
            statusFilter={
              <SegmentedControl<StatusFilter>
                value={statusFilter}
                onChange={setStatusFilter}
                options={[
                  { value: 'all', label: 'All' },
                  { value: 'active', label: 'Active' },
                  { value: 'archived', label: 'Archived' },
                ]}
                ariaLabel="Filter documents by status"
              />
            }
            filter={
              availableCollections.length > 1 ? (
                <Select
                  value={selectedCollection}
                  onChange={(e) => setSelectedCollection(e.target.value)}
                  aria-label="Filter by collection"
                  options={[
                    { value: 'all', label: 'All collections' },
                    ...availableCollections.map((col) => ({ value: col.id, label: col.name })),
                  ]}
                />
              ) : undefined
            }
            actions={
              (searchQuery || selectedCollection !== 'all' || statusFilter !== 'all') ? (
                <Button
                  variant="ghost"
                  size="sm"
                  onClick={() => {
                    setSearchQuery('')
                    setSelectedCollection('all')
                    setStatusFilter('all')
                  }}
                >
                  Clear filters
                </Button>
              ) : undefined
            }
            count={
              <span>
                Showing {filteredDocuments.length} of {currentList.length} documents
              </span>
            }
          />

          {/* Results Summary & Document Table */}
          {filteredDocuments.length === 0 ? (
            <EmptyState
              title={
                searchQuery || selectedCollection !== 'all' || statusFilter !== 'all'
                  ? 'No matching documents'
                  : viewTab === 'mine'
                    ? 'No submissions yet'
                    : 'No documents in organization'
              }
              description={
                searchQuery || selectedCollection !== 'all' || statusFilter !== 'all'
                  ? 'Try adjusting your filters or search keywords.'
                  : viewTab === 'mine'
                    ? 'You have not submitted any documents to this organization yet.'
                    : 'Add documents to collections to build your organization knowledge base.'
              }
              icon={<FileText size={36} style={{ color: 'var(--color-muted)' }} />}
              action={
                state.canManage ? (
                  <Link to={routePaths.documentUpload} style={{ textDecoration: 'none' }}>
                    <Button variant="primary" iconLeft={<Plus size={16} />}>
                      Add knowledge
                    </Button>
                  </Link>
                ) : undefined
              }
            />
          ) : (
            <div style={{ display: 'grid', gap: 'var(--space-2)' }}>
              <DocumentTable
                documents={filteredDocuments}
                orgId={state.orgId}
                canDownload={true}
              />
            </div>
          )}

          <footer
            style={{
              paddingTop: 'var(--space-4)',
              borderTop: '1px solid var(--color-border)',
              color: 'var(--color-muted)',
              fontSize: 'var(--font-size-metadata)',
              lineHeight: 1.55,
            }}
          >
            Documents are persisted securely with tenant isolation, SHA-256 checksum verification, and version tracking. Access is governed by your organization role and permissions.
          </footer>
        </div>
      )}
    </PageContainer>
  )
}

export default DocumentsPage
