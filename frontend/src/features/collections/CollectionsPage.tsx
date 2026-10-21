import { useCallback, useEffect, useMemo, useState, type FormEvent } from 'react'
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
  canManage: boolean
}

type Notice = { tone: 'success' | 'error'; text: string }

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
  const [state, setState] = useState<CollectionsRenderState>({ kind: 'loading' })
  const [data, setData] = useState<LoadedData | null>(null)
  const [notice, setNotice] = useState<Notice | null>(null)

  // Create form
  const [creating, setCreating] = useState(false)
  const [createName, setCreateName] = useState('')
  const [createDescription, setCreateDescription] = useState('')
  const [createOwnerId, setCreateOwnerId] = useState('')
  const [createDepartmentId, setCreateDepartmentId] = useState('')
  const [createTags, setCreateTags] = useState('')
  const [createStatus, setCreateStatus] = useState<'active' | 'archived'>('active')
  const [createVisibility, setCreateVisibility] = useState<'private' | 'internal' | 'public'>('internal')
  const [creatingSubmitting, setCreatingSubmitting] = useState(false)
  const [createSubmitted, setCreateSubmitted] = useState(false)

  // Edit form
  const [editing, setEditing] = useState<CollectionSummary | null>(null)
  const [editName, setEditName] = useState('')
  const [editDescription, setEditDescription] = useState('')
  const [editOwnerId, setEditOwnerId] = useState('')
  const [editDepartmentId, setEditDepartmentId] = useState('')
  const [editTags, setEditTags] = useState('')
  const [editStatus, setEditStatus] = useState<'active' | 'archived'>('active')
  const [editVisibility, setEditVisibility] = useState<'private' | 'internal' | 'public'>('internal')
  const [editSubmitting, setEditSubmitting] = useState(false)
  const [editSubmitted, setEditSubmitted] = useState(false)

  // Delete confirm
  const [deleting, setDeleting] = useState<CollectionSummary | null>(null)
  const [deleteSubmitting, setDeleteSubmitting] = useState(false)

  useEffect(() => {
    let cancelled = false

    void (async () => {
      const orgsResult = await getOrganizations()
      if (cancelled) return

      if (orgsResult.kind === 'unauthenticated') {
        setState({ kind: 'loading' })
        return
      }

      if (orgsResult.kind !== 'success') {
        setState({ kind: 'error' })
        return
      }

      if (orgsResult.organizations.length === 0) {
        setState({ kind: 'no_organization' })
        return
      }

      const organization = resolveActiveOrganization(orgsResult.organizations)
      if (!organization) {
        setState({ kind: 'no_organization' })
        return
      }
      const [roleResult, collectionsResult, membersResult, departmentsResult] =
        await Promise.all([
          getRole(organization.id, organization.role_id),
          getCollections(organization.id),
          getMembers(organization.id),
          getDepartments(organization.id),
        ])

      if (cancelled) return

      if (collectionsResult.kind === 'forbidden') {
        setState({ kind: 'forbidden', message: collectionsResult.message ?? null })
        return
      }

      if (collectionsResult.kind !== 'success') {
        setState({ kind: 'error' })
        return
      }

      const rolePermissions = roleResult.kind === 'success' ? roleResult.role.permissions : null
      const canManage =
        rolePermissions !== null
          ? rolePermissions.some((p) => p.name === 'collections.manage')
          : organization.role_is_system &&
            (organization.role_name === 'owner' || organization.role_name === 'admin')

      const members = membersResult.kind === 'success' ? membersResult.members : []
      const departments = departmentsResult.kind === 'success' ? departmentsResult.departments : []

      setData({
        organization,
        collections: collectionsResult.collections,
        members,
        departments,
        canManage,
      })
      setState({ kind: 'success' })
    })()

    return () => {
      cancelled = true
    }
  }, [])

  const refreshCollections = useCallback(async () => {
    const orgId = data?.organization.id
    if (!orgId) return

    const collectionsResult = await getCollections(orgId)
    if (collectionsResult.kind === 'success') {
      setData((curr) => (curr ? { ...curr, collections: collectionsResult.collections } : curr))
    }
  }, [data?.organization.id])

  const activeMembers = useMemo(() => {
    return (data?.members ?? []).filter((m) => m.membership_status === 'active')
  }, [data?.members])

  const openCreate = () => {
    setCreating(true)
    setEditing(null)
    setDeleting(null)
    setCreateName('')
    setCreateDescription('')
    setCreateOwnerId(activeMembers[0]?.user_id ?? '')
    setCreateDepartmentId('')
    setCreateTags('')
    setCreateStatus('active')
    setCreateVisibility('internal')
    setCreateSubmitted(false)
    setNotice(null)
  }

  const openEdit = (collection: CollectionSummary) => {
    setEditing(collection)
    setCreating(false)
    setDeleting(null)
    setEditName(collection.name)
    setEditDescription(collection.description ?? '')
    setEditOwnerId(collection.owner_id)
    setEditDepartmentId(collection.department_id ?? '')
    setEditTags(collection.tags ? collection.tags.join(', ') : '')
    setEditStatus(collection.status)
    setEditVisibility(collection.visibility)
    setEditSubmitted(false)
    setNotice(null)
  }

  const handleCreate = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    setCreateSubmitted(true)

    const nameError = validateName(createName)
    const descError = validateDescription(createDescription)
    if (nameError || descError) return

    const orgId = data?.organization.id
    if (!orgId) return

    setCreatingSubmitting(true)
    setNotice(null)

    const payload: CollectionCreateInput = {
      name: createName.trim(),
      description: createDescription.trim() || null,
      owner_id: createOwnerId || undefined,
      department_id: createDepartmentId || null,
      tags: parseTags(createTags),
      status: createStatus,
      visibility: createVisibility,
    }

    try {
      const result = await createCollection(orgId, payload)
      if (result.kind === 'success') {
        setNotice({ tone: 'success', text: `Collection '${result.collection.name}' created.` })
        setCreating(false)
        await refreshCollections()
      } else {
        const errorText = 'message' in result && typeof result.message === 'string' ? result.message : 'Failed to create collection.'
        setNotice({ tone: 'error', text: errorText })
      }
    } finally {
      setCreatingSubmitting(false)
    }
  }

  const handleEdit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    if (!editing) return
    setEditSubmitted(true)

    const nameError = validateName(editName)
    const descError = validateDescription(editDescription)
    if (nameError || descError) return

    const orgId = data?.organization.id
    if (!orgId) return

    setEditSubmitting(true)
    setNotice(null)

    const payload: CollectionUpdateInput = {
      name: editName.trim(),
      description: editDescription.trim() || null,
      owner_id: editOwnerId || undefined,
      department_id: editDepartmentId ? editDepartmentId : null,
      tags: parseTags(editTags),
      status: editStatus,
      visibility: editVisibility,
    }

    try {
      const result = await updateCollection(orgId, editing.id, payload)
      if (result.kind === 'success') {
        setNotice({ tone: 'success', text: `Collection '${result.collection.name}' updated.` })
        setEditing(null)
        await refreshCollections()
      } else {
        const errorText = 'message' in result && typeof result.message === 'string' ? result.message : 'Failed to update collection.'
        setNotice({ tone: 'error', text: errorText })
      }
    } finally {
      setEditSubmitting(false)
    }
  }

  const handleDelete = async () => {
    if (!deleting) return
    const orgId = data?.organization.id
    if (!orgId) return

    setDeleteSubmitting(true)
    setNotice(null)

    try {
      const result = await deleteCollection(orgId, deleting.id)
      if (result.kind === 'success') {
        setNotice({ tone: 'success', text: `Collection '${deleting.name}' deleted.` })
        setDeleting(null)
        await refreshCollections()
      } else {
        const errorText = 'message' in result && typeof result.message === 'string' ? result.message : 'Failed to delete collection.'
        setNotice({ tone: 'error', text: errorText })
      }
    } finally {
      setDeleteSubmitting(false)
    }
  }

  return (
    <section className="collections-page" aria-labelledby="collections-title">
      <header className="collections-header">
        <div className="crest-divider" aria-hidden="true"><span /><span /></div>
        <p className="eyebrow">Knowledge</p>
        <h1 id="collections-title" className="collections-title">Collections</h1>
        <p className="collections-subheading">
          Collections are controlled knowledge shelves. Each one groups approved
          organizational knowledge into a single editorial area, so people can
          understand what is available, how current it is, and how much of it has
          been cleared.
        </p>
      </header>

      {state.kind === 'loading' && (
        <p className="collections-state" role="status" aria-live="polite">
          Loading collections…
        </p>
      )}

      {state.kind === 'forbidden' && (
        <div className="collections-state collections-state-error" role="alert" aria-live="assertive">
          <p className="eyebrow">Not permitted</p>
          <p>
            {state.message ??
              'Your membership does not carry the collections.view permission, so collections are not available to you.'}
          </p>
        </div>
      )}

      {state.kind === 'no_organization' && (
        <div className="collections-state collections-state-error" role="alert">
          <p className="eyebrow">No organization</p>
          <p>Your account is not an active member of any organization, so there are no collections to show.</p>
        </div>
      )}

      {state.kind === 'error' && (
        <div className="collections-state collections-state-error" role="alert" aria-live="assertive">
          <p className="eyebrow">Unavailable</p>
          <p>Collections could not be loaded. Return shortly or sign out if the issue continues.</p>
        </div>
      )}

      {state.kind === 'success' && data && (
        <>
          <div className="collections-controls">
            <p className="eyebrow collections-summary">
              {`${data.collections.length} shelves · ${data.collections.reduce(
                (total, c) => total + c.documentCount,
                0,
              )} documents`}
            </p>

            {data.canManage && (
              <button
                type="button"
                className="collections-button-primary"
                onClick={openCreate}
              >
                + New collection
              </button>
            )}
          </div>

          {notice && (
            <div
              className={`collections-notice collections-notice-${notice.tone}`}
              role={notice.tone === 'error' ? 'alert' : 'status'}
              aria-live={notice.tone === 'error' ? 'assertive' : 'polite'}
            >
              <p className="eyebrow">{notice.tone === 'error' ? 'Not applied' : 'Success'}</p>
              <p>{notice.text}</p>
            </div>
          )}

          {/* Create Form Panel */}
          {creating && (
            <section className="collections-panel" aria-labelledby="create-collection-title">
              <p className="eyebrow">New shelf</p>
              <h2 id="create-collection-title" className="collections-title" style={{ fontSize: '1.5rem', marginTop: '0.25rem' }}>
                Create a collection
              </h2>
              <p className="collections-hint">
                Organize organizational knowledge by shelf. Presence in a collection does not grant document access.
              </p>

              <form className="collections-form" onSubmit={handleCreate} noValidate>
                <div className="collections-field">
                  <label className="collections-label" htmlFor="create-name">Name *</label>
                  <input
                    id="create-name"
                    type="text"
                    className="collections-input"
                    value={createName}
                    onChange={(e) => setCreateName(e.target.value)}
                    placeholder="e.g. Engineering Handbook"
                    maxLength={NAME_MAX_LENGTH}
                    required
                  />
                  {createSubmitted && validateName(createName) && (
                    <p className="collections-field-error">{validateName(createName)}</p>
                  )}
                </div>

                <div className="collections-field">
                  <label className="collections-label" htmlFor="create-description">Description</label>
                  <textarea
                    id="create-description"
                    className="collections-textarea"
                    value={createDescription}
                    onChange={(e) => setCreateDescription(e.target.value)}
                    placeholder="Describe the editorial scope of this shelf..."
                    maxLength={DESCRIPTION_MAX_LENGTH}
                  />
                  {createSubmitted && validateDescription(createDescription) && (
                    <p className="collections-field-error">{validateDescription(createDescription)}</p>
                  )}
                </div>

                <div className="collections-form-row">
                  <div className="collections-field">
                    <label className="collections-label" htmlFor="create-owner">Owner / Steward</label>
                    <select
                      id="create-owner"
                      className="collections-select"
                      value={createOwnerId}
                      onChange={(e) => setCreateOwnerId(e.target.value)}
                    >
                      {activeMembers.map((m) => (
                        <option key={m.user_id} value={m.user_id}>
                          {memberDisplayName(m)} ({m.email})
                        </option>
                      ))}
                    </select>
                  </div>

                  <div className="collections-field">
                    <label className="collections-label" htmlFor="create-dept">Department</label>
                    <select
                      id="create-dept"
                      className="collections-select"
                      value={createDepartmentId}
                      onChange={(e) => setCreateDepartmentId(e.target.value)}
                    >
                      <option value="">No department</option>
                      {data.departments.map((d) => (
                        <option key={d.id} value={d.id}>
                          {d.name}
                        </option>
                      ))}
                    </select>
                  </div>
                </div>

                <div className="collections-form-row">
                  <div className="collections-field">
                    <label className="collections-label" htmlFor="create-tags">Tags (comma separated)</label>
                    <input
                      id="create-tags"
                      type="text"
                      className="collections-input"
                      value={createTags}
                      onChange={(e) => setCreateTags(e.target.value)}
                      placeholder="e.g. policy, compliance, 2026"
                    />
                  </div>

                  <div className="collections-field">
                    <label className="collections-label" htmlFor="create-visibility">Visibility</label>
                    <select
                      id="create-visibility"
                      className="collections-select"
                      value={createVisibility}
                      onChange={(e) => setCreateVisibility(e.target.value as 'private' | 'internal' | 'public')}
                    >
                      <option value="internal">Internal (Organization)</option>
                      <option value="private">Private</option>
                      <option value="public">Public</option>
                    </select>
                  </div>

                  <div className="collections-field">
                    <label className="collections-label" htmlFor="create-status">Status</label>
                    <select
                      id="create-status"
                      className="collections-select"
                      value={createStatus}
                      onChange={(e) => setCreateStatus(e.target.value as 'active' | 'archived')}
                    >
                      <option value="active">Active</option>
                      <option value="archived">Archived</option>
                    </select>
                  </div>
                </div>

                <div className="collections-form-actions">
                  <button
                    type="submit"
                    className="collections-button-primary"
                    disabled={creatingSubmitting}
                  >
                    {creatingSubmitting ? 'Creating…' : 'Create shelf'}
                  </button>
                  <button
                    type="button"
                    className="collections-button-secondary"
                    onClick={() => setCreating(false)}
                    disabled={creatingSubmitting}
                  >
                    Cancel
                  </button>
                </div>
              </form>
            </section>
          )}

          {/* Edit Form Panel */}
          {editing && (
            <section className="collections-panel" aria-labelledby="edit-collection-title">
              <p className="eyebrow">Edit shelf</p>
              <h2 id="edit-collection-title" className="collections-title" style={{ fontSize: '1.5rem', marginTop: '0.25rem' }}>
                Update {editing.name}
              </h2>

              <form className="collections-form" onSubmit={handleEdit} noValidate>
                <div className="collections-field">
                  <label className="collections-label" htmlFor="edit-name">Name *</label>
                  <input
                    id="edit-name"
                    type="text"
                    className="collections-input"
                    value={editName}
                    onChange={(e) => setEditName(e.target.value)}
                    maxLength={NAME_MAX_LENGTH}
                    required
                  />
                  {editSubmitted && validateName(editName) && (
                    <p className="collections-field-error">{validateName(editName)}</p>
                  )}
                </div>

                <div className="collections-field">
                  <label className="collections-label" htmlFor="edit-description">Description</label>
                  <textarea
                    id="edit-description"
                    className="collections-textarea"
                    value={editDescription}
                    onChange={(e) => setEditDescription(e.target.value)}
                    maxLength={DESCRIPTION_MAX_LENGTH}
                  />
                  {editSubmitted && validateDescription(editDescription) && (
                    <p className="collections-field-error">{validateDescription(editDescription)}</p>
                  )}
                </div>

                <div className="collections-form-row">
                  <div className="collections-field">
                    <label className="collections-label" htmlFor="edit-owner">Owner / Steward</label>
                    <select
                      id="edit-owner"
                      className="collections-select"
                      value={editOwnerId}
                      onChange={(e) => setEditOwnerId(e.target.value)}
                    >
                      {activeMembers.map((m) => (
                        <option key={m.user_id} value={m.user_id}>
                          {memberDisplayName(m)} ({m.email})
                        </option>
                      ))}
                    </select>
                  </div>

                  <div className="collections-field">
                    <label className="collections-label" htmlFor="edit-dept">Department</label>
                    <select
                      id="edit-dept"
                      className="collections-select"
                      value={editDepartmentId}
                      onChange={(e) => setEditDepartmentId(e.target.value)}
                    >
                      <option value="">No department</option>
                      {data.departments.map((d) => (
                        <option key={d.id} value={d.id}>
                          {d.name}
                        </option>
                      ))}
                    </select>
                  </div>
                </div>

                <div className="collections-form-row">
                  <div className="collections-field">
                    <label className="collections-label" htmlFor="edit-tags">Tags (comma separated)</label>
                    <input
                      id="edit-tags"
                      type="text"
                      className="collections-input"
                      value={editTags}
                      onChange={(e) => setEditTags(e.target.value)}
                    />
                  </div>

                  <div className="collections-field">
                    <label className="collections-label" htmlFor="edit-visibility">Visibility</label>
                    <select
                      id="edit-visibility"
                      className="collections-select"
                      value={editVisibility}
                      onChange={(e) => setEditVisibility(e.target.value as 'private' | 'internal' | 'public')}
                    >
                      <option value="internal">Internal (Organization)</option>
                      <option value="private">Private</option>
                      <option value="public">Public</option>
                    </select>
                  </div>

                  <div className="collections-field">
                    <label className="collections-label" htmlFor="edit-status">Status</label>
                    <select
                      id="edit-status"
                      className="collections-select"
                      value={editStatus}
                      onChange={(e) => setEditStatus(e.target.value as 'active' | 'archived')}
                    >
                      <option value="active">Active</option>
                      <option value="archived">Archived</option>
                    </select>
                  </div>
                </div>

                <div className="collections-form-actions">
                  <button
                    type="submit"
                    className="collections-button-primary"
                    disabled={editSubmitting}
                  >
                    {editSubmitting ? 'Saving…' : 'Save changes'}
                  </button>
                  <button
                    type="button"
                    className="collections-button-secondary"
                    onClick={() => setEditing(null)}
                    disabled={editSubmitting}
                  >
                    Cancel
                  </button>
                </div>
              </form>
            </section>
          )}

          {/* Delete Confirmation */}
          {deleting && (
            <div className="collections-confirm" role="alert">
              <p className="eyebrow">Confirm deletion</p>
              <p>
                Are you sure you want to delete the collection <strong>{deleting.name}</strong>?
                This action is permanent and cannot be undone.
              </p>
              <div className="collections-confirm-actions">
                <button
                  type="button"
                  className="collections-button-danger"
                  onClick={handleDelete}
                  disabled={deleteSubmitting}
                >
                  {deleteSubmitting ? 'Deleting…' : 'Delete collection'}
                </button>
                <button
                  type="button"
                  className="collections-button-secondary"
                  onClick={() => setDeleting(null)}
                  disabled={deleteSubmitting}
                >
                  Cancel
                </button>
              </div>
            </div>
          )}

          {data.collections.length === 0 ? (
            <p className="collections-state" style={{ marginTop: '2rem' }}>
              No collections have been created yet.
            </p>
          ) : (
            <ul className="foundation-grid collections-grid" aria-label="Knowledge collections">
              {data.collections.map((collection, index) => (
                <li key={collection.id}>
                  <CollectionCard
                    collection={collection}
                    cardIndex={(index + 1).toString().padStart(2, '0')}
                    detailPath={collectionDetailPath(collection.id)}
                    canManage={data.canManage}
                    onEdit={openEdit}
                    onDelete={(c) => setDeleting(c)}
                  />
                </li>
              ))}
            </ul>
          )}

          <p className="collections-footnote">
            Organizing knowledge in a collection does not grant access to it.
            Access is decided by your role and permissions.
          </p>
        </>
      )}
    </section>
  )
}

export default CollectionsPage
