import { useCallback, useEffect, useMemo, useState, type FormEvent } from 'react'
import { Plus, FolderKanban, RefreshCw } from 'lucide-react'
import { routePaths } from '../../app/router/routes'
import {
  getOrganizations,
  getRole,
  resolveActiveOrganization,
  type OrganizationMembershipSummary,
} from '../roles-permissions/rolesPermissionsApi'
import { getMembers, memberDisplayName, type Member } from '../members/membersApi'
import { getDepartments, type Department } from '../../app/departments/departmentsApi'
import {
  createCollection,
  deleteCollection,
  getCollections,
  updateCollection,
  type CollectionCreateInput,
  type CollectionSummary,
  type CollectionUpdateInput,
} from '../../app/collections/collectionsApi'
import { CollectionCard } from './components/CollectionCard'
import { PageContainer } from '../../components/ui/PageContainer'
import { PageHeader } from '../../components/ui/PageHeader'
import { Button } from '../../components/ui/Button'
import { SearchInput } from '../../components/ui/SearchInput'
import { Modal } from '../../components/ui/Modal'
import { ConfirmationDialog } from '../../components/ui/ConfirmationDialog'
import { EmptyState } from '../../components/ui/EmptyState'
import { Badge } from '../../components/ui/Badge'
import { useToast } from '../../components/ui/useToast'
import { Alert } from '../../components/ui/Alert'
import { KnowledgeFilterBar } from '../../components/ui/KnowledgeFilterBar'
import { SegmentedControl } from '../../components/ui/SegmentedControl'
import { Select } from '../../components/ui/Select'

type CollectionsRenderState =
  | { kind: 'loading' }
  | { kind: 'forbidden'; message: string | null }
  | { kind: 'no_organization' }
  | { kind: 'not_found' }
  | { kind: 'error' }
  | { kind: 'success' }

interface LoadedData {
  organization: OrganizationMembershipSummary
  collections: CollectionSummary[]
  members: Member[]
  departments: Department[]
  assignedDepartments: Department[]
  canManage: boolean
}

const NAME_MAX_LENGTH = 255
const DESCRIPTION_MAX_LENGTH = 2000

function validateName(name: string): string | null {
  const trimmed = name.trim()
  if (trimmed.length === 0) return 'Collection name is required.'
  if (trimmed.length > NAME_MAX_LENGTH) {
    return `Collection name cannot exceed ${NAME_MAX_LENGTH} characters.`
  }
  return null
}

function validateDescription(description: string): string | null {
  if (description.trim().length > DESCRIPTION_MAX_LENGTH) {
    return `Description cannot exceed ${DESCRIPTION_MAX_LENGTH} characters.`
  }
  return null
}

function parseTags(input: string): string[] {
  return input
    .split(',')
    .map((t) => t.trim().replace(/^#+/, ''))
    .filter((t) => t.length > 0)
}

function collectionDetailPath(collectionId: string): string {
  return `${routePaths.collections}/${collectionId}`
}

export function CollectionsPage() {
  const toast = useToast()
  const [state, setState] = useState<CollectionsRenderState>({ kind: 'loading' })
  const [data, setData] = useState<LoadedData | null>(null)

  // Filtering & Search state
  const [searchQuery, setSearchQuery] = useState('')
  const [statusFilter, setStatusFilter] = useState<'all' | 'active' | 'archived'>('all')
  const [departmentFilter, setDepartmentFilter] = useState<string>('all')

  // Create form modal state
  const [isCreateModalOpen, setIsCreateModalOpen] = useState(false)
  const [createName, setCreateName] = useState('')
  const [createDescription, setCreateDescription] = useState('')
  const [createDepartmentId, setCreateDepartmentId] = useState('')
  const [createTags, setCreateTags] = useState('')
  const [createStatus, setCreateStatus] = useState<'active' | 'archived'>('active')
  const [createVisibility, setCreateVisibility] = useState<'private' | 'internal' | 'public'>('internal')
  const [creatingSubmitting, setCreatingSubmitting] = useState(false)
  const [createSubmitted, setCreateSubmitted] = useState(false)

  // Edit form modal state
  const [editingCollection, setEditingCollection] = useState<CollectionSummary | null>(null)
  const [editName, setEditName] = useState('')
  const [editDescription, setEditDescription] = useState('')
  const [editOwnerId, setEditOwnerId] = useState('')
  const [editDepartmentId, setEditDepartmentId] = useState('')
  const [editTags, setEditTags] = useState('')
  const [editStatus, setEditStatus] = useState<'active' | 'archived'>('active')
  const [editVisibility, setEditVisibility] = useState<'private' | 'internal' | 'public'>('internal')
  const [editSubmitting, setEditSubmitting] = useState(false)
  const [editSubmitted, setEditSubmitted] = useState(false)

  // Delete confirm dialog state
  const [deletingCollection, setDeletingCollection] = useState<CollectionSummary | null>(null)
  const [deleteSubmitting, setDeleteSubmitting] = useState(false)

  const activeMembers = useMemo(() => {
    if (!data) return []
    return data.members.filter((m) => m.membership_status === 'active')
  }, [data])

  const loadData = useCallback(async () => {
    const orgsRes = await getOrganizations()
    if (orgsRes.kind !== 'success') {
      setState({ kind: 'error' })
      return
    }

    if (orgsRes.organizations.length === 0) {
      setState({ kind: 'no_organization' })
      return
    }

    const active = resolveActiveOrganization(orgsRes.organizations)
    if (!active) {
      setState({ kind: 'not_found' })
      return
    }

    const orgId = active.id
    const [collectionsRes, membersRes, permittedDeptsRes] = await Promise.all([
      getCollections(orgId),
      getMembers(orgId),
      getDepartments(orgId, true),
    ])

    if (collectionsRes.kind === 'forbidden') {
      setState({ kind: 'forbidden', message: collectionsRes.message ?? null })
      return
    }

    if (collectionsRes.kind !== 'success') {
      setState({ kind: 'error' })
      return
    }

    let canManage = false
    if (active.role_is_system && (active.role_name === 'owner' || active.role_name === 'admin')) {
      canManage = true
    } else if (active.role_id) {
      const roleRes = await getRole(orgId, active.role_id)
      if (roleRes.kind === 'success') {
        canManage = roleRes.role.permissions.some((p) => p.name === 'collections.manage')
      }
    }

    const permittedDepartments = permittedDeptsRes.kind === 'success' ? permittedDeptsRes.departments : []

    setData({
      organization: active,
      collections: collectionsRes.collections,
      members: membersRes.kind === 'success' ? membersRes.members : [],
      departments: permittedDepartments,
      assignedDepartments: permittedDepartments,
      canManage,
    })
    setState({ kind: 'success' })
  }, [])

  useEffect(() => {
    let cancelled = false
    void (async () => {
      if (!cancelled) {
        await loadData()
      }
    })()
    return () => {
      cancelled = true
    }
  }, [loadData])

  const refreshCollections = useCallback(async () => {
    if (!data) return
    const res = await getCollections(data.organization.id)
    if (res.kind === 'success') {
      setData((prev) => (prev ? { ...prev, collections: res.collections } : null))
    }
  }, [data])

  // Filtered collections
  const filteredCollections = useMemo(() => {
    if (!data) return []
    return data.collections.filter((col) => {
      // Search matching
      if (searchQuery.trim()) {
        const query = searchQuery.toLowerCase()
        const matchesName = col.name.toLowerCase().includes(query)
        const matchesDesc = (col.description || '').toLowerCase().includes(query)
        const matchesTag = (col.tags || []).some((t) => t.toLowerCase().includes(query))
        const matchesDept = (col.department?.name || '').toLowerCase().includes(query)
        if (!matchesName && !matchesDesc && !matchesTag && !matchesDept) return false
      }

      // Status filter
      if (statusFilter !== 'all' && col.status !== statusFilter) return false

      // Department filter
      if (departmentFilter !== 'all') {
        if (departmentFilter === 'unassigned' && col.department_id !== null) return false
        if (departmentFilter !== 'unassigned' && col.department_id !== departmentFilter) return false
      }

      return true
    })
  }, [data, searchQuery, statusFilter, departmentFilter])

  // Modal open handlers
  const openCreateModal = () => {
    setCreateName('')
    setCreateDescription('')
    setCreateDepartmentId('')
    setCreateTags('')
    setCreateStatus('active')
    setCreateVisibility('internal')
    setCreateSubmitted(false)
    setIsCreateModalOpen(true)
  }

  const openEditModal = (col: CollectionSummary) => {
    setEditingCollection(col)
    setEditName(col.name)
    setEditDescription(col.description ?? '')
    setEditOwnerId(col.owner_id ?? '')
    setEditDepartmentId(col.department_id ?? '')
    setEditTags(col.tags ? col.tags.join(', ') : '')
    setEditStatus(col.status)
    setEditVisibility(col.visibility)
    setEditSubmitted(false)
  }

  // Create submission
  const handleCreate = async (e: FormEvent) => {
    e.preventDefault()
    setCreateSubmitted(true)
    const nameErr = validateName(createName)
    const descErr = validateDescription(createDescription)
    if (nameErr || descErr) return

    const orgId = data?.organization.id
    if (!orgId) return

    setCreatingSubmitting(true)
    try {
      const payload: CollectionCreateInput = {
        name: createName.trim(),
        description: createDescription.trim() || null,
        owner_id: null,
        department_id: createDepartmentId || null,
        tags: parseTags(createTags),
        status: createStatus,
        visibility: createVisibility,
      }

      const result = await createCollection(orgId, payload)
      if (result.kind === 'success') {
        toast.success(`Collection "${result.collection.name}" created successfully.`)
        setIsCreateModalOpen(false)
        await refreshCollections()
      } else {
        const errorText =
          'message' in result && typeof result.message === 'string'
            ? result.message
            : 'Failed to create collection.'
        toast.error(errorText)
      }
    } finally {
      setCreatingSubmitting(false)
    }
  }

  // Edit submission
  const handleEdit = async (e: FormEvent) => {
    e.preventDefault()
    if (!editingCollection) return
    setEditSubmitted(true)
    const nameErr = validateName(editName)
    const descErr = validateDescription(editDescription)
    if (nameErr || descErr) return

    const orgId = data?.organization.id
    if (!orgId) return

    setEditSubmitting(true)
    try {
      const payload: CollectionUpdateInput = {
        name: editName.trim(),
        description: editDescription.trim() || null,
        owner_id: editOwnerId || null,
        department_id: editDepartmentId || null,
        tags: parseTags(editTags),
        status: editStatus,
        visibility: editVisibility,
      }

      const result = await updateCollection(orgId, editingCollection.id, payload)
      if (result.kind === 'success') {
        toast.success(`Collection "${result.collection.name}" updated successfully.`)
        setEditingCollection(null)
        await refreshCollections()
      } else {
        const errorText =
          'message' in result && typeof result.message === 'string'
            ? result.message
            : 'Failed to update collection.'
        toast.error(errorText)
      }
    } finally {
      setEditSubmitting(false)
    }
  }

  // Delete submission
  const handleDeleteConfirm = async () => {
    if (!deletingCollection) return
    const orgId = data?.organization.id
    if (!orgId) return

    setDeleteSubmitting(true)
    try {
      const result = await deleteCollection(orgId, deletingCollection.id)
      if (result.kind === 'success') {
        toast.success(`Collection "${deletingCollection.name}" deleted successfully.`)
        setDeletingCollection(null)
        await refreshCollections()
      } else {
        const errorText =
          'message' in result && typeof result.message === 'string'
            ? result.message
            : 'Failed to delete collection.'
        toast.error(errorText)
      }
    } finally {
      setDeleteSubmitting(false)
    }
  }

  // Render fallbacks
  if (state.kind === 'loading') {
    return (
      <PageContainer>
        <PageHeader
          title="Collections"
          description="Loading organizational knowledge shelves…"
        />
        <div className="collections-loading-grid">
          {[1, 2, 3, 4, 5, 6].map((i) => (
            <div key={i} className="cc-collection-skeleton" />
          ))}
        </div>
      </PageContainer>
    )
  }

  if (state.kind === 'forbidden') {
    return (
      <PageContainer>
        <PageHeader title="Collections" description="Access Restricted" />
        <Alert
          tone="error"
          title="Not Permitted"
        >
          {state.message ?? 'Your current organization role does not grant permission to view collections (collections.view required).'}
        </Alert>
      </PageContainer>
    )
  }

  if (state.kind === 'no_organization' || state.kind === 'not_found' || state.kind === 'error') {
    return (
      <PageContainer>
        <PageHeader title="Collections" description="Workspace unavailable" />
        <EmptyState
          icon={<FolderKanban size={32} />}
          title="Collections Unavailable"
          description="Could not load collections for the active organization. Please refresh or verify your connection."
          action={
            <Button variant="outline" iconLeft={<RefreshCw size={15} />} onClick={() => void loadData()}>
              Retry
            </Button>
          }
        />
      </PageContainer>
    )
  }

  const totalDocuments = data?.collections.reduce((sum, c) => sum + c.documentCount, 0) ?? 0

  return (
    <PageContainer className="collections-workspace">
      {/* Redesigned Compact Header */}
      <PageHeader
        title="Collections"
        description="Controlled knowledge shelves grouping cleared organizational documents into curated editorial domains."
        contextPill={<Badge tone="brand" size="md">{data?.collections.length ?? 0} shelves</Badge>}
        actions={
          data?.canManage && (
            <Button
              variant="primary"
              iconLeft={<Plus size={16} />}
              onClick={openCreateModal}
            >
              New Collection
            </Button>
          )
        }
      />

      {/* Standardized KnowledgeFilterBar: Search, Status, Department Filter & Counters */}
      <KnowledgeFilterBar
        search={
          <SearchInput
            placeholder="Search shelves by name, tag, or steward…"
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.target.value)}
            onClear={() => setSearchQuery('')}
            aria-label="Search collections"
          />
        }
        statusFilter={
          <SegmentedControl<'all' | 'active' | 'archived'>
            value={statusFilter}
            onChange={setStatusFilter}
            options={[
              { value: 'all', label: 'All' },
              { value: 'active', label: 'Active' },
              { value: 'archived', label: 'Archived' },
            ]}
            ariaLabel="Filter collections by status"
          />
        }
        filter={
          data && data.departments.length > 0 ? (
            <Select
              value={departmentFilter}
              onChange={(e) => setDepartmentFilter(e.target.value)}
              aria-label="Filter by department"
              options={[
                { value: 'all', label: 'All Departments' },
                { value: 'unassigned', label: 'Organization-wide (General)' },
                ...data.departments.map((dept) => ({ value: dept.id, label: dept.name })),
              ]}
            />
          ) : undefined
        }
        actions={
          (searchQuery || statusFilter !== 'all' || departmentFilter !== 'all') ? (
            <Button
              variant="ghost"
              size="sm"
              onClick={() => {
                setSearchQuery('')
                setStatusFilter('all')
                setDepartmentFilter('all')
              }}
            >
              Clear filters
            </Button>
          ) : undefined
        }
        count={
          <span className="collections-count-stat">
            Showing <strong>{filteredCollections.length}</strong> of <strong>{data?.collections.length}</strong> shelves
            <span className="collections-dot-sep">·</span>
            <strong>{totalDocuments}</strong> total documents
          </span>
        }
      />

      {/* Collections Grid Layout */}
      {filteredCollections.length === 0 ? (
        <EmptyState
          icon={<FolderKanban size={36} />}
          title={searchQuery ? 'No matching collections found' : 'No collections yet'}
          description={
            searchQuery
              ? `No collections match "${searchQuery}". Try adjusting your search query or status filter.`
              : 'Create your first organizational knowledge shelf to start cataloging verified documents.'
          }
          action={
            data?.canManage && !searchQuery ? (
              <Button variant="primary" iconLeft={<Plus size={16} />} onClick={openCreateModal}>
                Create first collection
              </Button>
            ) : searchQuery ? (
              <Button variant="outline" onClick={() => { setSearchQuery(''); setStatusFilter('all'); setDepartmentFilter('all') }}>
                Clear filters
              </Button>
            ) : undefined
          }
        />
      ) : (
        <div className="collections-card-grid">
          {filteredCollections.map((col, index) => (
            <CollectionCard
              key={col.id}
              collection={col}
              cardIndex={String(index + 1).padStart(2, '0')}
              detailPath={collectionDetailPath(col.id)}
              canManage={data?.canManage}
              onEdit={openEditModal}
              onDelete={setDeletingCollection}
            />
          ))}
        </div>
      )}

      {/* Create Collection Modal */}
      <Modal
        isOpen={isCreateModalOpen}
        onClose={() => !creatingSubmitting && setIsCreateModalOpen(false)}
        title="Create New Knowledge Shelf"
        subtitle="Organize documents into a dedicated collection with designated stewards and departmental affiliation."
        size="md"
        footer={
          <>
            <Button
              variant="outline"
              onClick={() => setIsCreateModalOpen(false)}
              disabled={creatingSubmitting}
            >
              Cancel
            </Button>
            <Button
              variant="primary"
              type="submit"
              form="create-collection-form"
              isLoading={creatingSubmitting}
            >
              Create Collection
            </Button>
          </>
        }
      >
        <form id="create-collection-form" onSubmit={handleCreate} className="cc-modal-form" noValidate>
          <div className="cc-form-group">
            <label className="cc-form-label" htmlFor="create-col-name">
              Collection Name <span className="cc-required">*</span>
            </label>
            <input
              id="create-col-name"
              type="text"
              className={`cc-input ${createSubmitted && validateName(createName) ? 'has-error' : ''}`}
              value={createName}
              onChange={(e) => setCreateName(e.target.value)}
              placeholder="e.g. Engineering Architecture & Standards"
              maxLength={NAME_MAX_LENGTH}
              required
              autoFocus
            />
            {createSubmitted && validateName(createName) && (
              <p className="cc-field-error" role="alert">{validateName(createName)}</p>
            )}
          </div>

          <div className="cc-form-group">
            <label className="cc-form-label" htmlFor="create-col-desc">
              Description
            </label>
            <textarea
              id="create-col-desc"
              className={`cc-textarea ${createSubmitted && validateDescription(createDescription) ? 'has-error' : ''}`}
              value={createDescription}
              onChange={(e) => setCreateDescription(e.target.value)}
              placeholder="Provide context on what knowledge belongs in this collection…"
              rows={3}
              maxLength={DESCRIPTION_MAX_LENGTH}
            />
            {createSubmitted && validateDescription(createDescription) && (
              <p className="cc-field-error" role="alert">{validateDescription(createDescription)}</p>
            )}
          </div>

          <div className="cc-form-group">
            <label className="cc-form-label" htmlFor="create-col-dept">
              Affiliated Department
            </label>
            <select
              id="create-col-dept"
              className="cc-select"
              value={createDepartmentId}
              onChange={(e) => setCreateDepartmentId(e.target.value)}
            >
              <option value="">Organization-wide (General)</option>
              {data?.departments.map((d) => (
                <option key={d.id} value={d.id}>{d.name}</option>
              ))}
            </select>
          </div>

          <div className="cc-form-grid-2">
            <div className="cc-form-group">
              <label className="cc-form-label" htmlFor="create-col-visibility">
                Visibility
              </label>
              <select
                id="create-col-visibility"
                className="cc-select"
                value={createVisibility}
                onChange={(e) => setCreateVisibility(e.target.value as 'private' | 'internal' | 'public')}
              >
                <option value="internal">Internal (All Organization Members)</option>
                <option value="private">Private (Department & Stewards Only)</option>
                <option value="public">Public (Shared Across Workspaces)</option>
              </select>
            </div>

            <div className="cc-form-group">
              <label className="cc-form-label" htmlFor="create-col-status">
                Lifecycle Status
              </label>
              <select
                id="create-col-status"
                className="cc-select"
                value={createStatus}
                onChange={(e) => setCreateStatus(e.target.value as 'active' | 'archived')}
              >
                <option value="active">Active (Receiving Documents)</option>
                <option value="archived">Archived (Read-only Shelf)</option>
              </select>
            </div>
          </div>

          <div className="cc-form-group">
            <label className="cc-form-label" htmlFor="create-col-tags">
              Topic Tags (comma-separated)
            </label>
            <input
              id="create-col-tags"
              type="text"
              className="cc-input"
              value={createTags}
              onChange={(e) => setCreateTags(e.target.value)}
              placeholder="e.g. backend, architecture, security, guidelines"
            />
          </div>
        </form>
      </Modal>

      {/* Edit Collection Modal */}
      <Modal
        isOpen={Boolean(editingCollection)}
        onClose={() => !editSubmitting && setEditingCollection(null)}
        title="Edit Knowledge Shelf"
        subtitle="Update collection attributes, stewardship, and visibility boundaries."
        size="md"
        footer={
          <>
            <Button
              variant="outline"
              onClick={() => setEditingCollection(null)}
              disabled={editSubmitting}
            >
              Cancel
            </Button>
            <Button
              variant="primary"
              type="submit"
              form="edit-collection-form"
              isLoading={editSubmitting}
            >
              Save Changes
            </Button>
          </>
        }
      >
        <form id="edit-collection-form" onSubmit={handleEdit} className="cc-modal-form" noValidate>
          <div className="cc-form-group">
            <label className="cc-form-label" htmlFor="edit-col-name">
              Collection Name <span className="cc-required">*</span>
            </label>
            <input
              id="edit-col-name"
              type="text"
              className={`cc-input ${editSubmitted && validateName(editName) ? 'has-error' : ''}`}
              value={editName}
              onChange={(e) => setEditName(e.target.value)}
              maxLength={NAME_MAX_LENGTH}
              required
            />
            {editSubmitted && validateName(editName) && (
              <p className="cc-field-error" role="alert">{validateName(editName)}</p>
            )}
          </div>

          <div className="cc-form-group">
            <label className="cc-form-label" htmlFor="edit-col-desc">
              Description
            </label>
            <textarea
              id="edit-col-desc"
              className={`cc-textarea ${editSubmitted && validateDescription(editDescription) ? 'has-error' : ''}`}
              value={editDescription}
              onChange={(e) => setEditDescription(e.target.value)}
              rows={3}
              maxLength={DESCRIPTION_MAX_LENGTH}
            />
            {editSubmitted && validateDescription(editDescription) && (
              <p className="cc-field-error" role="alert">{validateDescription(editDescription)}</p>
            )}
          </div>

          <div className="cc-form-grid-2">
            <div className="cc-form-group">
              <label className="cc-form-label" htmlFor="edit-col-dept">
                Affiliated Department
              </label>
              <select
                id="edit-col-dept"
                className="cc-select"
                value={editDepartmentId}
                onChange={(e) => setEditDepartmentId(e.target.value)}
              >
                <option value="">Organization-wide (General)</option>
                {data?.departments.map((d) => (
                  <option key={d.id} value={d.id}>{d.name}</option>
                ))}
              </select>
            </div>

            <div className="cc-form-group">
              <label className="cc-form-label" htmlFor="edit-col-owner">
                Lead Steward
              </label>
              <select
                id="edit-col-owner"
                className="cc-select"
                value={editOwnerId}
                onChange={(e) => setEditOwnerId(e.target.value)}
              >
                {activeMembers.map((m) => (
                  <option key={m.id} value={m.id}>{memberDisplayName(m)}</option>
                ))}
              </select>
            </div>
          </div>

          <div className="cc-form-grid-2">
            <div className="cc-form-group">
              <label className="cc-form-label" htmlFor="edit-col-visibility">
                Visibility
              </label>
              <select
                id="edit-col-visibility"
                className="cc-select"
                value={editVisibility}
                onChange={(e) => setEditVisibility(e.target.value as 'private' | 'internal' | 'public')}
              >
                <option value="internal">Internal (All Organization Members)</option>
                <option value="private">Private (Department & Stewards Only)</option>
                <option value="public">Public (Shared Across Workspaces)</option>
              </select>
            </div>

            <div className="cc-form-group">
              <label className="cc-form-label" htmlFor="edit-col-status">
                Lifecycle Status
              </label>
              <select
                id="edit-col-status"
                className="cc-select"
                value={editStatus}
                onChange={(e) => setEditStatus(e.target.value as 'active' | 'archived')}
              >
                <option value="active">Active (Receiving Documents)</option>
                <option value="archived">Archived (Read-only Shelf)</option>
              </select>
            </div>
          </div>

          <div className="cc-form-group">
            <label className="cc-form-label" htmlFor="edit-col-tags">
              Topic Tags (comma-separated)
            </label>
            <input
              id="edit-col-tags"
              type="text"
              className="cc-input"
              value={editTags}
              onChange={(e) => setEditTags(e.target.value)}
            />
          </div>
        </form>
      </Modal>

      {/* Delete Collection Confirmation Dialog */}
      <ConfirmationDialog
        isOpen={Boolean(deletingCollection)}
        title="Delete Collection Shelf?"
        message={`Are you sure you want to delete "${deletingCollection?.name}"? Any documents contained within this shelf will be orphaned or detached. This action cannot be undone.`}
        confirmLabel={deleteSubmitting ? 'Deleting…' : 'Delete Collection'}
        variant="danger"
        isLoading={deleteSubmitting}
        onConfirm={() => void handleDeleteConfirm()}
        onClose={() => !deleteSubmitting && setDeletingCollection(null)}
      />
    </PageContainer>
  )
}
export default CollectionsPage
