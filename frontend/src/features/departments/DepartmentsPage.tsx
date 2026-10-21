import { useCallback, useEffect, useMemo, useState, type FormEvent } from 'react'
import { StatusChip } from '../../components/ui/StatusChip'
import {
  getOrganizations,
  getRole,
  resolveActiveOrganization,
  type OrganizationMembershipSummary,
} from '../roles-permissions/rolesPermissionsApi'
import { getMembers, memberDisplayName, type Member } from '../members/membersApi'
import {
  addDepartmentMember,
  createDepartment,
  departmentMemberMutationErrorMessage,
  departmentMemberRemoveErrorMessage,
  departmentMutationErrorMessage,
  formatDepartmentStatus,
  formatJoinedDate,
  getDepartment,
  getDepartmentMembers,
  getDepartments,
  memberDisplayName as departmentMemberDisplayName,
  removeDepartmentMember,
  updateDepartment,
  updateDepartmentStatus,
  type Department,
  type DepartmentMember,
  type DepartmentStatus,
} from '../../app/departments/departmentsApi'

type DepartmentsRenderState =
  | { kind: 'loading' }
  | { kind: 'forbidden'; message: string | null }
  | { kind: 'no_organization' }
  | { kind: 'not_found' }
  | { kind: 'error' }
  | { kind: 'success' }

interface LoadedData {
  organization: OrganizationMembershipSummary
  departments: Department[]
  /** Department id -> member count, from the detail endpoint. */
  memberCounts: Record<string, number>
  /**
   * Whether the viewer's role carries `departments.manage`. A UI
   * affordance only: the backend remains the authority, and every
   * mutation is still checked by `require_permission` on the server.
   */
  canManage: boolean
}

type Notice = { tone: 'success' | 'error'; text: string }

/** Backend limits for a department name and description. */
const NAME_MAX_LENGTH = 255
const DESCRIPTION_MAX_LENGTH = 2000

/** Validate a department name the way the backend does. */
function validateName(name: string): string | null {
  const trimmed = name.trim()

  if (trimmed.length === 0) {
    return 'Department name is required.'
  }

  if (trimmed.length > NAME_MAX_LENGTH) {
    return `Department name cannot exceed ${NAME_MAX_LENGTH} characters.`
  }

  return null
}

/** Validate a department description against the backend's length limit. */
function validateDescription(description: string): string | null {
  if (description.trim().length > DESCRIPTION_MAX_LENGTH) {
    return `Description cannot exceed ${DESCRIPTION_MAX_LENGTH} characters.`
  }

  return null
}

/**
 * Department management.
 *
 * Departments are a top-level organization resource. The list, detail,
 * create, update, status and member endpoints are all live backend
 * calls; there is no mock data. The organization is discovered through
 * tenant discovery (`GET /organizations`), the same first step the
 * Members and Roles & Permissions modules use, and the first
 * organization the account can act in is used — no organization
 * switching is introduced here.
 *
 * Authorization is the backend's. Reading the list requires
 * `departments.view`, so a 403 is the authoritative signal that the
 * page is not available and is shown with the server's own wording.
 * Management controls are hidden when the viewer's role does not carry
 * `departments.manage`, but that is a convenience, not a boundary: a
 * mutation is reported as successful only when the server confirmed it,
 * and a refusal is surfaced with the server's wording.
 */
export function DepartmentsPage() {
  const [state, setState] = useState<DepartmentsRenderState>({ kind: 'loading' })
  const [data, setData] = useState<LoadedData | null>(null)
  const [notice, setNotice] = useState<Notice | null>(null)

  // Create form.
  const [creating, setCreating] = useState(false)
  const [createName, setCreateName] = useState('')
  const [createDescription, setCreateDescription] = useState('')
  const [createSubmitted, setCreateSubmitted] = useState(false)
  const [creatingSubmitting, setCreatingSubmitting] = useState(false)

  // Edit form.
  const [editing, setEditing] = useState<Department | null>(null)
  const [editName, setEditName] = useState('')
  const [editDescription, setEditDescription] = useState('')
  const [editSubmitted, setEditSubmitted] = useState(false)
  const [editSubmitting, setEditSubmitting] = useState(false)

  // Status transition confirmation.
  const [pendingStatus, setPendingStatus] = useState<Department | null>(null)
  const [statusSubmitting, setStatusSubmitting] = useState(false)

  // Members panel.
  const [membersDept, setMembersDept] = useState<Department | null>(null)
  const [members, setMembers] = useState<DepartmentMember[]>([])
  const [orgMembers, setOrgMembers] = useState<Member[]>([])
  const [membersLoading, setMembersLoading] = useState(false)
  const [membersError, setMembersError] = useState<string | null>(null)
  const [selectedMembershipId, setSelectedMembershipId] = useState('')
  const [addingMember, setAddingMember] = useState(false)
  const [pendingRemove, setPendingRemove] = useState<DepartmentMember | null>(null)
  const [removingMembershipId, setRemovingMembershipId] = useState<string | null>(null)

  const organizationId = data?.organization.id ?? null

  // Tenant discovery first, because every organization-scoped endpoint
  // needs an organization id and `/auth/me` deliberately carries none.
  // The department list is the authoritative permission check: it needs
  // `departments.view`, so a 403 here is the real "not permitted"
  // answer. The viewer's own role is read best-effort to decide whether
  // to offer management controls; the role detail needs `roles.view`,
  // which every role that can manage departments also holds, so a
  // failure to read it degrades to the owner/admin heuristic below.
  useEffect(() => {
    let cancelled = false

    void (async () => {
      const organizationsResult = await getOrganizations()

      if (cancelled) return

      if (organizationsResult.kind !== 'success') {
        setState({ kind: 'error' })
        return
      }

      const organization = resolveActiveOrganization(organizationsResult.organizations)

      if (!organization) {
        setState({ kind: 'no_organization' })
        return
      }

      const [departmentsResult, roleResult] = await Promise.all([
        getDepartments(organization.id),
        getRole(organization.id, organization.role_id),
      ])

      if (cancelled) return

      if (departmentsResult.kind === 'forbidden') {
        setState({ kind: 'forbidden', message: departmentsResult.message })
        return
      }

      if (departmentsResult.kind === 'not_found') {
        setState({ kind: 'not_found' })
        return
      }

      if (departmentsResult.kind !== 'success') {
        setState({ kind: 'error' })
        return
      }

      // The list endpoint returns no member count, so the count for each
      // department is read from its detail endpoint. Counts are best-effort:
      // a department whose detail cannot be read simply shows an em dash
      // rather than failing the whole list.
      const details = await Promise.all(
        departmentsResult.departments.map((department) =>
          getDepartment(organization.id, department.id),
        ),
      )

      if (cancelled) return

      const memberCounts: Record<string, number> = {}

      departmentsResult.departments.forEach((department, index) => {
        const detail = details[index]

        if (detail.kind === 'success') {
          memberCounts[department.id] = detail.department.member_count
        }
      })

      // `departments.manage` is read from the viewer's own role when the
      // role detail is available. If it is not (the viewer holds a role
      // without `roles.view`, which can only be the viewer system role or
      // an equivalent custom role), fall back to the system roles that
      // hold every permission by definition: owner and admin.
      const rolePermissions =
        roleResult.kind === 'success' ? roleResult.role.permissions : null

      const canManage =
        rolePermissions !== null
          ? rolePermissions.some((permission) => permission.name === 'departments.manage')
          : organization.role_is_system &&
            (organization.role_name === 'owner' ||
              organization.role_name === 'admin')

      setData({ organization, departments: departmentsResult.departments, memberCounts, canManage })
      setState({ kind: 'success' })
    })()

    return () => {
      cancelled = true
    }
  }, [])

  /** Re-read the department list and member counts after a mutation. */
  const refreshDepartments = useCallback(async () => {
    const orgId = data?.organization.id

    if (!orgId) return

    const departmentsResult = await getDepartments(orgId)

    if (departmentsResult.kind !== 'success') return

    const details = await Promise.all(
      departmentsResult.departments.map((department) =>
        getDepartment(orgId, department.id),
      ),
    )

    const memberCounts: Record<string, number> = {}

    departmentsResult.departments.forEach((department, index) => {
      const detail = details[index]

      if (detail.kind === 'success') {
        memberCounts[department.id] = detail.department.member_count
      }
    })

    setData((current) =>
      current
        ? { ...current, departments: departmentsResult.departments, memberCounts }
        : current,
    )
  }, [data])

  /** (Re)load the members panel for one department. */
  const loadDepartmentMembers = useCallback(
    async (department: Department) => {
      const orgId = data?.organization.id

      if (!orgId) return

      setMembersLoading(true)
      setMembersError(null)

      const [membersResult, orgMembersResult, detailResult] = await Promise.all([
        getDepartmentMembers(orgId, department.id),
        getMembers(orgId),
        getDepartment(orgId, department.id),
      ])

      if (membersResult.kind === 'success') {
        setMembers(membersResult.members)
      } else {
        setMembers([])
        setMembersError(
          membersResult.kind === 'forbidden'
            ? (membersResult.message ?? 'Department members could not be loaded.')
            : 'Department members could not be loaded.',
        )
      }

      if (orgMembersResult.kind === 'success') {
        setOrgMembers(orgMembersResult.members)
      }

      if (detailResult.kind === 'success') {
        const count = detailResult.department.member_count

        setData((current) =>
          current
            ? {
                ...current,
                memberCounts: { ...current.memberCounts, [department.id]: count },
              }
            : current,
        )
      }

      setMembersLoading(false)
    },
    [data],
  )

  const createNameError = createSubmitted ? validateName(createName) : null
  const createDescriptionError = createSubmitted
    ? validateDescription(createDescription)
    : null
  const editNameError = editSubmitted ? validateName(editName) : null
  const editDescriptionError = editSubmitted
    ? validateDescription(editDescription)
    : null

  /** Organization members not yet assigned to the open department. */
  const assignedMembershipIds = useMemo(
    () => new Set(members.map((member) => member.membership_id)),
    [members],
  )

  const addableMembers = useMemo(
    () => orgMembers.filter((member) => !assignedMembershipIds.has(member.id)),
    [orgMembers, assignedMembershipIds],
  )

  const summary = useMemo(() => {
    if (!data) return ''

    const active = data.departments.filter(
      (department) => department.status === 'active',
    ).length

    return `${data.departments.length} departments · ${active} active · ${data.departments.length - active} inactive`
  }, [data])

  async function handleCreate(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const orgId = organizationId

    if (!orgId) return

    setCreateSubmitted(true)

    if (validateName(createName) !== null || validateDescription(createDescription) !== null) {
      return
    }

    setCreatingSubmitting(true)
    setNotice(null)

    try {
      const result = await createDepartment(orgId, {
        name: createName.trim(),
        description: createDescription.trim() || null,
      })
      const failure = departmentMutationErrorMessage(result)

      if (failure !== null) {
        setNotice({ tone: 'error', text: failure })
        return
      }

      if (result.kind === 'success') {
        setNotice({ tone: 'success', text: result.message })
        setCreating(false)
        setCreateName('')
        setCreateDescription('')
        setCreateSubmitted(false)
        await refreshDepartments()
      }
    } finally {
      setCreatingSubmitting(false)
    }
  }

  function openEdit(department: Department) {
    setEditing(department)
    setEditName(department.name)
    setEditDescription(department.description ?? '')
    setEditSubmitted(false)
  }

  async function handleUpdate(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const orgId = organizationId

    if (!orgId || !editing) return

    setEditSubmitted(true)

    if (validateName(editName) !== null || validateDescription(editDescription) !== null) {
      return
    }

    setEditSubmitting(true)
    setNotice(null)

    try {
      const result = await updateDepartment(orgId, editing.id, {
        name: editName.trim(),
        description: editDescription.trim() || null,
      })
      const failure = departmentMutationErrorMessage(result)

      if (failure !== null) {
        setNotice({ tone: 'error', text: failure })
        return
      }

      if (result.kind === 'success') {
        setNotice({ tone: 'success', text: result.message })
        setEditing(null)
        await refreshDepartments()
      }
    } finally {
      setEditSubmitting(false)
    }
  }

  async function handleConfirmStatus() {
    const orgId = organizationId
    const department = pendingStatus

    if (!orgId || !department) return

    setStatusSubmitting(true)
    setNotice(null)

    try {
      const target: DepartmentStatus = department.status === 'active' ? 'inactive' : 'active'
      const result = await updateDepartmentStatus(orgId, department.id, target)
      const failure = departmentMutationErrorMessage(result)

      if (failure !== null) {
        setNotice({ tone: 'error', text: failure })
        return
      }

      if (result.kind === 'success') {
        setNotice({ tone: 'success', text: result.message })
        setPendingStatus(null)
        await refreshDepartments()

        if (result.department && membersDept?.id === result.department.id) {
          await loadDepartmentMembers(result.department)
        }
      }
    } finally {
      setStatusSubmitting(false)
    }
  }

  function openMembers(department: Department) {
    setMembersDept(department)
    setPendingRemove(null)
    setSelectedMembershipId('')
    void loadDepartmentMembers(department)
  }

  async function handleAddMember(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const orgId = organizationId
    const department = membersDept

    if (!orgId || !department || selectedMembershipId.length === 0) return

    setAddingMember(true)
    setNotice(null)

    try {
      const result = await addDepartmentMember(orgId, department.id, selectedMembershipId)
      const failure = departmentMemberMutationErrorMessage(result)

      if (failure !== null) {
        setNotice({ tone: 'error', text: failure })
        return
      }

      if (result.kind === 'success') {
        setNotice({ tone: 'success', text: result.message })
        setSelectedMembershipId('')
        await loadDepartmentMembers(department)
      }
    } finally {
      setAddingMember(false)
    }
  }

  async function handleConfirmRemove() {
    const orgId = organizationId
    const department = membersDept
    const member = pendingRemove

    if (!orgId || !department || !member) return

    setRemovingMembershipId(member.membership_id)
    setNotice(null)

    try {
      const result = await removeDepartmentMember(orgId, department.id, member.membership_id)
      const failure = departmentMemberRemoveErrorMessage(result)

      if (failure !== null) {
        setNotice({ tone: 'error', text: failure })
        return
      }

      setNotice({ tone: 'success', text: 'Member removed from the department.' })
      setPendingRemove(null)
      await loadDepartmentMembers(department)
    } finally {
      setRemovingMembershipId(null)
    }
  }

  return (
    <section className="departments-page" aria-labelledby="departments-title">
      <header className="departments-header">
        <div className="crest-divider" aria-hidden="true">
          <span />
          <span />
        </div>
        <p className="eyebrow">Organization</p>
        <h1 id="departments-title" className="departments-title">
          Departments
        </h1>
        <p className="departments-subheading">
          Groups of members within {data?.organization.name ?? 'this organization'}.
          Department membership is organizational only and does not change what
          anyone can access.
        </p>
      </header>

      {state.kind === 'loading' && (
        <p className="departments-state" role="status" aria-live="polite">
          Loading departments…
        </p>
      )}

      {state.kind === 'forbidden' && (
        <div
          className="departments-state departments-state-error"
          role="alert"
          aria-live="assertive"
        >
          <p className="eyebrow">Not permitted</p>
          <p>
            {state.message ??
              'Your membership does not carry the departments.view permission, so departments are not available to you.'}
          </p>
        </div>
      )}

      {state.kind === 'no_organization' && (
        <div className="departments-state departments-state-error" role="alert">
          <p className="eyebrow">No organization</p>
          <p>
            Your account is not an active member of any organization, so there
            are no departments to show.
          </p>
        </div>
      )}

      {state.kind === 'not_found' && (
        <div className="departments-state departments-state-error" role="alert">
          <p className="eyebrow">Unavailable</p>
          <p>
            That organization could not be found. Apply the latest database
            migrations, then return shortly.
          </p>
        </div>
      )}

      {state.kind === 'error' && (
        <div
          className="departments-state departments-state-error"
          role="alert"
          aria-live="assertive"
        >
          <p className="eyebrow">Unavailable</p>
          <p>
            Departments could not be loaded. Return shortly or sign out if the
            issue continues.
          </p>
        </div>
      )}

      {state.kind === 'success' && data && (
        <>
          <div className="departments-controls">
            <p className="departments-summary">{summary}</p>

            {data.canManage && (
              <button
                type="button"
                className="departments-button-primary"
                onClick={() => {
                  setCreating(true)
                  setCreateSubmitted(false)
                }}
              >
                New department
              </button>
            )}
          </div>

          {notice && (
            <div
              className={`departments-notice departments-notice-${notice.tone}`}
              role={notice.tone === 'error' ? 'alert' : 'status'}
              aria-live={notice.tone === 'error' ? 'assertive' : 'polite'}
            >
              <p className="eyebrow">
                {notice.tone === 'error' ? 'Not applied' : 'Applied'}
              </p>
              <p>{notice.text}</p>
            </div>
          )}

          {creating && (
            <section
              className="foundation-card departments-panel"
              aria-labelledby="departments-create-title"
            >
              <div className="stat-card-top">
                <span className="card-index">01</span>
                <p className="eyebrow">New department</p>
              </div>

              <h2 id="departments-create-title" className="stat-card-title">
                Create a department
              </h2>
              <p className="departments-hint">
                A department groups organization members. It starts active and
                does not change what anyone can access.
              </p>

              <form className="departments-form" onSubmit={handleCreate} noValidate>
                <div className="departments-field">
                  <label className="departments-label" htmlFor="create-name">
                    Name
                  </label>
                  <input
                    id="create-name"
                    className="departments-input"
                    type="text"
                    name="name"
                    value={createName}
                    maxLength={NAME_MAX_LENGTH}
                    onChange={(event) => setCreateName(event.target.value)}
                    onBlur={() => setCreateSubmitted(true)}
                    disabled={creatingSubmitting}
                    aria-invalid={createNameError !== null}
                    aria-describedby={
                      createNameError !== null ? 'create-name-error' : 'create-name-hint'
                    }
                  />
                  {createNameError !== null ? (
                    <p className="departments-field-error" id="create-name-error">
                      {createNameError}
                    </p>
                  ) : (
                    <p className="departments-hint" id="create-name-hint">
                      Unique within this organization.
                    </p>
                  )}
                </div>

                <div className="departments-field">
                  <label className="departments-label" htmlFor="create-description">
                    Description
                  </label>
                  <textarea
                    id="create-description"
                    className="departments-textarea"
                    name="description"
                    value={createDescription}
                    maxLength={DESCRIPTION_MAX_LENGTH}
                    onChange={(event) => setCreateDescription(event.target.value)}
                    onBlur={() => setCreateSubmitted(true)}
                    disabled={creatingSubmitting}
                    aria-invalid={createDescriptionError !== null}
                    aria-describedby={
                      createDescriptionError !== null
                        ? 'create-description-error'
                        : 'create-description-hint'
                    }
                  />
                  {createDescriptionError !== null ? (
                    <p className="departments-field-error" id="create-description-error">
                      {createDescriptionError}
                    </p>
                  ) : (
                    <p className="departments-hint" id="create-description-hint">
                      Optional.
                    </p>
                  )}
                </div>

                <div className="departments-form-actions">
                  <button
                    type="submit"
                    className="departments-button-primary"
                    disabled={creatingSubmitting}
                  >
                    {creatingSubmitting ? 'Creating…' : 'Create department'}
                  </button>
                  <button
                    type="button"
                    className="departments-button-secondary"
                    onClick={() => {
                      setCreating(false)
                      setCreateName('')
                      setCreateDescription('')
                      setCreateSubmitted(false)
                    }}
                    disabled={creatingSubmitting}
                  >
                    Cancel
                  </button>
                </div>
              </form>
            </section>
          )}

          {editing && (
            <section
              className="foundation-card departments-panel"
              aria-labelledby="departments-edit-title"
            >
              <div className="stat-card-top">
                <span className="card-index">02</span>
                <p className="eyebrow">Edit department</p>
              </div>

              <h2 id="departments-edit-title" className="stat-card-title">
                Edit “{editing.name}”
              </h2>
              <p className="departments-hint">
                Rename or describe the department. Its status is changed
                separately from the list.
              </p>

              <form className="departments-form" onSubmit={handleUpdate} noValidate>
                <div className="departments-field">
                  <label className="departments-label" htmlFor="edit-name">
                    Name
                  </label>
                  <input
                    id="edit-name"
                    className="departments-input"
                    type="text"
                    name="name"
                    value={editName}
                    maxLength={NAME_MAX_LENGTH}
                    onChange={(event) => setEditName(event.target.value)}
                    onBlur={() => setEditSubmitted(true)}
                    disabled={editSubmitting}
                    aria-invalid={editNameError !== null}
                    aria-describedby={
                      editNameError !== null ? 'edit-name-error' : 'edit-name-hint'
                    }
                  />
                  {editNameError !== null ? (
                    <p className="departments-field-error" id="edit-name-error">
                      {editNameError}
                    </p>
                  ) : (
                    <p className="departments-hint" id="edit-name-hint">
                      Unique within this organization.
                    </p>
                  )}
                </div>

                <div className="departments-field">
                  <label className="departments-label" htmlFor="edit-description">
                    Description
                  </label>
                  <textarea
                    id="edit-description"
                    className="departments-textarea"
                    name="description"
                    value={editDescription}
                    maxLength={DESCRIPTION_MAX_LENGTH}
                    onChange={(event) => setEditDescription(event.target.value)}
                    onBlur={() => setEditSubmitted(true)}
                    disabled={editSubmitting}
                    aria-invalid={editDescriptionError !== null}
                    aria-describedby={
                      editDescriptionError !== null
                        ? 'edit-description-error'
                        : 'edit-description-hint'
                    }
                  />
                  {editDescriptionError !== null ? (
                    <p className="departments-field-error" id="edit-description-error">
                      {editDescriptionError}
                    </p>
                  ) : (
                    <p className="departments-hint" id="edit-description-hint">
                      Optional. Leave empty to clear the description.
                    </p>
                  )}
                </div>

                <div className="departments-form-actions">
                  <button
                    type="submit"
                    className="departments-button-primary"
                    disabled={editSubmitting}
                  >
                    {editSubmitting ? 'Saving…' : 'Save changes'}
                  </button>
                  <button
                    type="button"
                    className="departments-button-secondary"
                    onClick={() => setEditing(null)}
                    disabled={editSubmitting}
                  >
                    Cancel
                  </button>
                </div>
              </form>
            </section>
          )}

          {data.departments.length === 0 ? (
            <div className="departments-empty">
              <p className="eyebrow">No departments</p>
              <p>
                This organization has no departments yet.
                {data.canManage ? ' Create the first one above.' : ''}
              </p>
            </div>
          ) : (
            <table className="departments-table" aria-label="Departments">
              <thead>
                <tr>
                  <th scope="col">Name</th>
                  <th scope="col">Description</th>
                  <th scope="col">Status</th>
                  <th scope="col">Members</th>
                  <th scope="col">
                    <span className="departments-sr-only">Actions</span>
                  </th>
                </tr>
              </thead>
              <tbody>
                {data.departments.map((department) => {
                  const memberCount = data.memberCounts[department.id]
                  const isPending = pendingStatus?.id === department.id

                  return (
                    <tr key={department.id}>
                      <td className="departments-cell-name" data-label="Name">
                        <span className="departments-cell-name-value">
                          {department.name}
                        </span>
                        {department.status === 'inactive' && (
                          <span className="departments-cell-note">Inactive</span>
                        )}
                      </td>

                      <td data-label="Description">
                        <span className="departments-cell-description">
                          {department.description ?? '—'}
                        </span>
                      </td>

                      <td data-label="Status">
                        <StatusChip
                          status={department.status}
                          label={formatDepartmentStatus(department.status)}
                          ariaLabel={`Status: ${formatDepartmentStatus(department.status)}`}
                        />
                      </td>

                      <td className="departments-cell-members" data-label="Members">
                        {memberCount === undefined ? '—' : memberCount}
                      </td>

                      <td className="departments-cell-action" data-label="Actions">
                        {isPending && pendingStatus ? (
                          <div className="departments-confirm" role="alert">
                            <p className="eyebrow">Confirm status change</p>
                            <p>
                              {pendingStatus.status === 'active'
                                ? `Deactivate “${pendingStatus.name}”? It stays readable but can no longer receive new members.`
                                : `Activate “${pendingStatus.name}”? It can receive new members again.`}
                            </p>
                            <div className="departments-confirm-actions">
                              <button
                                type="button"
                                className="departments-button-danger"
                                onClick={handleConfirmStatus}
                                disabled={statusSubmitting}
                              >
                                {statusSubmitting
                                  ? 'Saving…'
                                  : pendingStatus.status === 'active'
                                    ? 'Deactivate'
                                    : 'Activate'}
                              </button>
                              <button
                                type="button"
                                className="departments-button-secondary"
                                onClick={() => setPendingStatus(null)}
                                disabled={statusSubmitting}
                              >
                                Cancel
                              </button>
                            </div>
                          </div>
                        ) : (
                          <div className="departments-actions">
                            <button
                              type="button"
                              className="departments-action"
                              onClick={() => openMembers(department)}
                              aria-label={`View members of ${department.name}`}
                            >
                              Members
                            </button>

                            {data.canManage && (
                              <>
                                <button
                                  type="button"
                                  className="departments-action"
                                  onClick={() => openEdit(department)}
                                  aria-label={`Edit ${department.name}`}
                                >
                                  Edit
                                </button>
                                <button
                                  type="button"
                                  className={
                                    department.status === 'active'
                                      ? 'departments-action departments-action-danger'
                                      : 'departments-action'
                                  }
                                  onClick={() => setPendingStatus(department)}
                                  aria-label={
                                    department.status === 'active'
                                      ? `Deactivate ${department.name}`
                                      : `Activate ${department.name}`
                                  }
                                >
                                  {department.status === 'active'
                                    ? 'Deactivate'
                                    : 'Activate'}
                                </button>
                              </>
                            )}
                          </div>
                        )}
                      </td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          )}

          {membersDept && (
            <section
              className="foundation-card departments-panel"
              aria-labelledby="departments-members-title"
            >
              <div className="departments-panel-head">
                <div>
                  <div className="stat-card-top">
                    <span className="card-index">03</span>
                    <p className="eyebrow">Members</p>
                  </div>

                  <h2 id="departments-members-title" className="stat-card-title">
                    {membersDept.name}
                  </h2>
                  <p className="departments-hint">
                    {membersDept.status === 'active'
                      ? 'Organization members assigned to this department.'
                      : 'This department is inactive, so it can no longer receive new members.'}
                  </p>
                </div>

                <button
                  type="button"
                  className="departments-action"
                  onClick={() => {
                    setMembersDept(null)
                    setPendingRemove(null)
                  }}
                  aria-label={`Close the members panel for ${membersDept.name}`}
                >
                  Close
                </button>
              </div>

              <div className="departments-panel-body">
                {membersLoading && (
                  <p className="departments-hint" role="status" aria-live="polite">
                    Loading members…
                  </p>
                )}

                {membersError && (
                  <div className="departments-notice departments-notice-error" role="alert">
                    <p className="eyebrow">Unavailable</p>
                    <p>{membersError}</p>
                  </div>
                )}

                {!membersLoading && !membersError && (
                  <>
                    {pendingRemove && (
                      <div className="departments-confirm" role="alert">
                        <p className="eyebrow">Confirm removal</p>
                        <p>
                          Remove {departmentMemberDisplayName(pendingRemove)} from
                          {` ${membersDept.name}`}? Their organization membership
                          and role are unchanged.
                        </p>
                        <div className="departments-confirm-actions">
                          <button
                            type="button"
                            className="departments-button-danger"
                            onClick={handleConfirmRemove}
                            disabled={removingMembershipId !== null}
                          >
                            {removingMembershipId !== null ? 'Removing…' : 'Remove'}
                          </button>
                          <button
                            type="button"
                            className="departments-button-secondary"
                            onClick={() => setPendingRemove(null)}
                            disabled={removingMembershipId !== null}
                          >
                            Cancel
                          </button>
                        </div>
                      </div>
                    )}

                    {members.length === 0 ? (
                      <div className="departments-empty">
                        <p className="eyebrow">No members</p>
                        <p>
                          No organization members are assigned to this
                          department yet.
                        </p>
                      </div>
                    ) : (
                      <ul className="departments-members">
                        {members.map((member) => (
                          <li className="departments-member" key={member.membership_id}>
                            <div className="departments-member-body">
                              <p className="departments-member-name">
                                {departmentMemberDisplayName(member)}
                              </p>
                              <p className="departments-member-meta">
                                {member.email} · {member.role_name}
                                {member.membership_status !== 'active' &&
                                  ` · ${member.membership_status}`}
                                {!member.is_email_verified && ' · email not verified'}
                                {` · joined ${formatJoinedDate(member.joined_at)}`}
                              </p>
                            </div>

                            {data.canManage && (
                              <div className="departments-member-actions">
                                <button
                                  type="button"
                                  className="departments-action departments-action-danger"
                                  onClick={() => setPendingRemove(member)}
                                  disabled={removingMembershipId !== null}
                                  aria-label={`Remove ${departmentMemberDisplayName(member)} from ${membersDept.name}`}
                                >
                                  Remove
                                </button>
                              </div>
                            )}
                          </li>
                        ))}
                      </ul>
                    )}

                    {data.canManage && membersDept.status === 'active' && (
                      <form
                        className="departments-add-form"
                        onSubmit={handleAddMember}
                        noValidate
                      >
                        <div className="departments-add-row">
                          <div className="departments-add-field">
                            <label className="departments-label" htmlFor="add-member">
                              Add an organization member
                            </label>
                            <select
                              id="add-member"
                              className="departments-select"
                              value={selectedMembershipId}
                              onChange={(event) =>
                                setSelectedMembershipId(event.target.value)
                              }
                              disabled={addingMember || addableMembers.length === 0}
                              aria-describedby="add-member-hint"
                            >
                              <option value="" disabled>
                                {addableMembers.length === 0
                                  ? 'No unassigned members'
                                  : 'Select a member'}
                              </option>
                              {addableMembers.map((member) => (
                                <option key={member.id} value={member.id}>
                                  {memberDisplayName(member)} ({member.role_name}
                                  {member.membership_status !== 'active' &&
                                    ` · ${member.membership_status}`}
                                  )
                                </option>
                              ))}
                            </select>
                            <p className="departments-hint" id="add-member-hint">
                              Assigns an existing organization member. Does not
                              change their role or access.
                            </p>
                          </div>

                          <button
                            type="submit"
                            className="departments-button-primary"
                            disabled={addingMember || selectedMembershipId.length === 0}
                          >
                            {addingMember ? 'Adding…' : 'Add member'}
                          </button>
                        </div>
                      </form>
                    )}
                  </>
                )}
              </div>
            </section>
          )}

          <p className="departments-footnote">
            You are viewing this as {data.organization.role_name} in{' '}
            {data.organization.name}. Department membership is organizational
            metadata and does not grant access to any resource.
          </p>
        </>
      )}
    </section>
  )
}

export default DepartmentsPage
