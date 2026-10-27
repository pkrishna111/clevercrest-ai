import { useCallback, useEffect, useMemo, useState } from 'react'
import { RoleEditor, type RoleEditorValues } from './components/RoleEditor'
import { RoleTable } from './components/RoleTable'
import {
  createRole,
  deleteRole,
  getOrganizations,
  getPermissions,
  getRole,
  getRoles,
  resolveActiveOrganization,
  roleMutationErrorMessage,
  updateRole,
  type OrganizationMembershipSummary,
  type RoleDetail,
  type RolePermission,
  type RoleSummary,
} from './rolesPermissionsApi'

type RolesPermissionsRenderState =
  | { kind: 'loading' }
  | { kind: 'forbidden' }
  | { kind: 'no_organization' }
  | { kind: 'not_found' }
  | { kind: 'error' }
  | { kind: 'success' }

type EditorMode = 'view' | 'create' | 'edit'

interface LoadedData {
  organization: OrganizationMembershipSummary
  permissions: RolePermission[]
  roles: RoleSummary[]
}

type Notice =
  | { tone: 'success'; text: string }
  | { tone: 'error'; text: string }

type PendingDelete = { role: RoleSummary } | null

export function RolesPermissionsPage() {
  const [state, setState] = useState<RolesPermissionsRenderState>({ kind: 'loading' })
  const [data, setData] = useState<LoadedData | null>(null)

  const [selectedRoleId, setSelectedRoleId] = useState<string | null>(null)
  const [selectedRole, setSelectedRole] = useState<RoleDetail | null>(null)
  const [roleLoading, setRoleLoading] = useState(false)

  const [editorMode, setEditorMode] = useState<EditorMode>('view')
  const [submitting, setSubmitting] = useState(false)
  const [nameError, setNameError] = useState<string | null>(null)
  const [descriptionError, setDescriptionError] = useState<string | null>(null)

  const [notice, setNotice] = useState<Notice | null>(null)
  const [pendingDelete, setPendingDelete] = useState<PendingDelete>(null)
  const [deleting, setDeleting] = useState(false)

  const organizationId = data?.organization.id ?? null

  // Tenant discovery, then the catalogue and role list. Every organization-scoped
  // endpoint needs an organization id, and /auth/me deliberately carries none.
  useEffect(() => {
    let cancelled = false

    void (async () => {
      const organizationsResult = await getOrganizations()

      if (cancelled) return

      if (organizationsResult.kind === 'unauthenticated') {
        setState({ kind: 'error' })
        return
      }

      if (organizationsResult.kind !== 'success') {
        setState({ kind: 'error' })
        return
      }

      const organization = resolveActiveOrganization(organizationsResult.organizations)

      if (!organization) {
        setState({ kind: 'no_organization' })
        return
      }

      const [permissionsResult, rolesResult] = await Promise.all([
        getPermissions(organization.id),
        getRoles(organization.id),
      ])

      if (cancelled) return

      if (permissionsResult.kind === 'forbidden' || rolesResult.kind === 'forbidden') {
        setState({ kind: 'forbidden' })
        return
      }

      if (
        permissionsResult.kind === 'not_found' ||
        rolesResult.kind === 'not_found'
      ) {
        setState({ kind: 'not_found' })
        return
      }

      if (permissionsResult.kind !== 'success' || rolesResult.kind !== 'success') {
        setState({ kind: 'error' })
        return
      }

      setData({
        organization,
        permissions: permissionsResult.permissions,
        roles: rolesResult.roles,
      })
      setState({ kind: 'success' })
    })()

    return () => {
      cancelled = true
    }
  }, [])

  // Permission sets are only fetched per role, because the list endpoint
  // deliberately omits them. The counts shown in the table come from the
  // details already fetched this session.
  const loadRole = useCallback(
    async (roleId: string) => {
      if (!organizationId) return

      setRoleLoading(true)

      try {
        const result = await getRole(organizationId, roleId)

        if (result.kind === 'success') {
          setSelectedRole(result.role)
          return
        }

        if (result.kind === 'not_found') {
          setNotice({ tone: 'error', text: 'That role no longer exists.' })
          setSelectedRole(null)
          setSelectedRoleId(null)
        }
      } finally {
        setRoleLoading(false)
      }
    },
    [organizationId],
  )

  function handleSelectRole(role: RoleSummary) {
    setNotice(null)
    setPendingDelete(null)
    setNameError(null)
    setDescriptionError(null)
    setEditorMode('view')
    setSelectedRoleId(role.id)
    void loadRole(role.id)
  }

  function handleStartCreate() {
    setNotice(null)
    setPendingDelete(null)
    setSelectedRoleId(null)
    setSelectedRole(null)
    setNameError(null)
    setDescriptionError(null)
    setEditorMode('create')
  }

  function handleStartEdit() {
    if (!selectedRole || selectedRole.is_system) return

    setNotice(null)
    setPendingDelete(null)
    setNameError(null)
    setDescriptionError(null)
    setEditorMode('edit')
  }

  function handleCancelEditor() {
    setNameError(null)
    setDescriptionError(null)
    setEditorMode('view')

    if (selectedRole) {
      void loadRole(selectedRole.id)
    }
  }

  async function refreshRoles() {
    if (!organizationId) return

    const rolesResult = await getRoles(organizationId)

    if (rolesResult.kind === 'success') {
      setData((current) => (current ? { ...current, roles: rolesResult.roles } : current))
    }
  }

  async function handleSubmit(values: RoleEditorValues) {
    if (!organizationId) return

    setSubmitting(true)
    setNameError(null)
    setDescriptionError(null)

    try {
      const result =
        editorMode === 'create'
          ? await createRole(organizationId, {
              name: values.name,
              description: values.description,
              permissions: values.permissionIds,
            })
          : await updateRole(organizationId, selectedRoleId ?? '', {
              name: values.name,
              description: values.description,
              permissions: values.permissionIds,
            })

      const failure = roleMutationErrorMessage(result)

      if (failure !== null) {
        setNotice({ tone: 'error', text: failure })
        return
      }

      setEditorMode('view')
      setNotice({
        tone: 'success',
        text: result.kind === 'success' ? result.message : 'Role saved.',
      })

      // The mutation response already carries the saved role with its resolved
      // permissions, so there is no need to re-fetch it.
      if (result.kind === 'success' && result.role) {
        setSelectedRole(result.role)
        setSelectedRoleId(result.role.id)
      }

      await refreshRoles()
    } finally {
      setSubmitting(false)
    }
  }

  async function handleConfirmDelete() {
    if (!organizationId || !pendingDelete) return

    setDeleting(true)

    try {
      const result = await deleteRole(organizationId, pendingDelete.role.id)
      const failure = roleMutationErrorMessage(result)

      if (failure !== null) {
        setNotice({ tone: 'error', text: failure })
        return
      }

      setNotice({
        tone: 'success',
        text: result.kind === 'success' ? result.message : 'Role deleted.',
      })
      setPendingDelete(null)
      setSelectedRole(null)
      setSelectedRoleId(null)
      setEditorMode('view')

      await refreshRoles()
    } finally {
      setDeleting(false)
    }
  }

  const permissionCounts = useMemo<Record<string, number>>(() => {
    const counts: Record<string, number> = {}

    if (data?.roles) {
      for (const r of data.roles) {
        if (typeof r.permission_count === 'number') {
          counts[r.id] = r.permission_count
        } else if (r.permissions) {
          counts[r.id] = r.permissions.length
        }
      }
    }

    if (selectedRole) {
      counts[selectedRole.id] = selectedRole.permissions.length
    }

    return counts
  }, [data, selectedRole])

  const summary = useMemo(() => {
    if (!data) return ''

    const custom = data.roles.filter((role) => !role.is_system).length
    const system = data.roles.length - custom

    return `${data.roles.length} roles · ${system} system · ${custom} custom · ${data.permissions.length} permissions`
  }, [data])

  return (
    <section className="roles-permissions-page" aria-labelledby="roles-permissions-title">
      <header className="roles-permissions-header">
        <div className="crest-divider" aria-hidden="true"><span /><span /></div>
        <p className="eyebrow">Organization</p>
        <h1 id="roles-permissions-title" className="roles-permissions-title">
          Roles &amp; Permissions
        </h1>
        <p className="roles-permissions-subheading">
          Define what each role in {data?.organization.name ?? 'this organization'} can see and
          change. System roles are fixed; custom roles can be edited and deleted.
        </p>
      </header>

      {state.kind === 'loading' && (
        <p className="roles-permissions-state" role="status" aria-live="polite">
          Loading roles and permissions…
        </p>
      )}

      {state.kind === 'forbidden' && (
        <div
          className="roles-permissions-state roles-permissions-state-error"
          role="alert"
          aria-live="assertive"
        >
          <p className="eyebrow">Not permitted</p>
          <p>
            Your membership does not carry the roles.view permission, so the role catalog is not
            available to you.
          </p>
        </div>
      )}

      {state.kind === 'no_organization' && (
        <div className="roles-permissions-state roles-permissions-state-error" role="alert">
          <p className="eyebrow">No organization</p>
          <p>
            Your account is not an active member of any organization, so there are no roles to
            manage.
          </p>
        </div>
      )}

      {state.kind === 'not_found' && (
        <div className="roles-permissions-state roles-permissions-state-error" role="alert">
          <p className="eyebrow">Unavailable</p>
          <p>
            The permission catalogue could not be found. Apply the latest database migrations, then
            return shortly.
          </p>
        </div>
      )}

      {state.kind === 'error' && (
        <div
          className="roles-permissions-state roles-permissions-state-error"
          role="alert"
          aria-live="assertive"
        >
          <p className="eyebrow">Unavailable</p>
          <p>
            Roles and permissions could not be loaded. Return shortly or sign out if the issue
            continues.
          </p>
        </div>
      )}

      {state.kind === 'success' && data && (
        <>
          <div className="roles-permissions-controls">
            <p className="roles-permissions-summary">{summary}</p>
            <button
              type="button"
              className="roles-permissions-button-primary"
              onClick={handleStartCreate}
            >
              New role
            </button>
          </div>

          {notice && (
            <div
              className={`roles-permissions-notice roles-permissions-notice-${notice.tone}`}
              role={notice.tone === 'error' ? 'alert' : 'status'}
              aria-live={notice.tone === 'error' ? 'assertive' : 'polite'}
            >
              <p className="eyebrow">
                {notice.tone === 'error' ? 'Not applied' : 'Saved'}
              </p>
              <p>{notice.text}</p>
            </div>
          )}

          {data.roles.length === 0 ? (
            <div className="roles-permissions-empty">
              <p className="eyebrow">No roles</p>
              <p>
                This organization has no roles yet. Create one to start assigning permissions.
              </p>
            </div>
          ) : (
            <RoleTable
              roles={data.roles}
              permissionCounts={permissionCounts}
              selectedRoleId={selectedRoleId}
              onSelect={handleSelectRole}
            />
          )}

          <section
            className="foundation-card roles-permissions-panel"
            aria-labelledby="roles-permissions-panel-title"
          >
            <div className="stat-card-top">
              <span className="card-index">01</span>
              <p className="eyebrow">Role detail</p>
            </div>

            <h2 id="roles-permissions-panel-title" className="stat-card-title">
              {editorMode === 'create'
                ? 'New role'
                : selectedRole
                  ? selectedRole.name
                  : 'Select a role'}
            </h2>

            {editorMode === 'create' && (
              <RoleEditor
                key="create"
                role={null}
                isCreating
                permissions={data.permissions}
                submitting={submitting}
                nameError={nameError}
                descriptionError={descriptionError}
                onSubmit={handleSubmit}
                onCancel={handleCancelEditor}
              />
            )}

            {editorMode === 'view' && selectedRole && (
              <>
                {selectedRole.is_system && (
                  <p className="roles-permissions-notice-inline">
                    This is a system role. Its permissions are fixed and cannot be changed.
                  </p>
                )}

                {roleLoading && (
                  <p className="roles-permissions-state" role="status" aria-live="polite">
                    Loading permissions…
                  </p>
                )}

                {!roleLoading && (
                  <dl className="roles-permissions-facts">
                    <div>
                      <dt>Type</dt>
                      <dd>{selectedRole.is_system ? 'System role' : 'Custom role'}</dd>
                    </div>
                    <div>
                      <dt>Description</dt>
                      <dd>{selectedRole.description || 'None'}</dd>
                    </div>
                    <div>
                      <dt>Permissions</dt>
                      <dd>{selectedRole.permissions.length}</dd>
                    </div>
                  </dl>
                )}

                {!selectedRole.is_system && (
                  <div className="roles-permissions-panel-actions">
                    <button
                      type="button"
                      className="roles-permissions-button-primary"
                      onClick={handleStartEdit}
                      disabled={roleLoading}
                    >
                      Edit role
                    </button>
                    <button
                      type="button"
                      className="roles-permissions-button-danger"
                      onClick={() => setPendingDelete({ role: selectedRole })}
                      disabled={roleLoading || deleting}
                    >
                      Delete role
                    </button>
                  </div>
                )}

                {pendingDelete && (
                  <div className="roles-permissions-confirm" role="alert">
                    <p className="eyebrow">Confirm deletion</p>
                    <p>
                      Delete {pendingDelete.role.name}? Members currently holding this role keep
                      their membership, but the role can no longer be assigned. This cannot be
                      undone.
                    </p>
                    <div className="roles-permissions-confirm-actions">
                      <button
                        type="button"
                        className="roles-permissions-button-danger"
                        onClick={handleConfirmDelete}
                        disabled={deleting}
                      >
                        {deleting ? 'Deleting…' : 'Delete role'}
                      </button>
                      <button
                        type="button"
                        className="roles-permissions-button-secondary"
                        onClick={() => setPendingDelete(null)}
                        disabled={deleting}
                      >
                        Keep role
                      </button>
                    </div>
                  </div>
                )}
              </>
            )}

            {editorMode === 'view' && !selectedRole && (
              <p className="roles-permissions-state">
                Choose a role from the catalog above to review its permissions, or create a new
                role.
              </p>
            )}

            {editorMode === 'edit' && selectedRole && (
              <RoleEditor
                key={`edit-${selectedRole.id}-${selectedRole.updated_at}`}
                role={selectedRole}
                isCreating={false}
                permissions={data.permissions}
                submitting={submitting}
                nameError={nameError}
                descriptionError={descriptionError}
                onSubmit={handleSubmit}
                onCancel={handleCancelEditor}
              />
            )}
          </section>

          <p className="roles-permissions-footnote">
            You are viewing this as {data.organization.role_name} in {data.organization.name}.
            Changes take effect for members the next time they load the application.
          </p>
        </>
      )}
    </section>
  )
}

export default RolesPermissionsPage