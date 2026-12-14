import { useCallback, useEffect, useMemo, useState } from 'react'
import {
  Building2,
  Plus,
  Shield,
  ShieldAlert,
} from 'lucide-react'
import { useActiveOrg } from '../../app/auth/ActiveOrgContext'
import { AccessDenied } from '../../app/auth/AccessDenied'
import {
  createRole,
  deleteRole,
  getPermissions,
  getRole,
  getRoles,
  groupPermissionsIntoDomains,
  roleMutationErrorMessage,
  updateRole,
  type RoleDetail,
  type RolePermission,
  type RoleSummary,
} from './rolesPermissionsApi'
import { RoleSelector } from './components/RoleSelector'
import { PermissionWorkspace } from './components/PermissionWorkspace'
import { CreateRoleModal } from './components/CreateRoleModal'
import { DeleteRoleModal } from './components/DeleteRoleModal'
import { useToast } from '../../components/ui/useToast'

type PageLoadState =
  | { kind: 'loading' }
  | { kind: 'forbidden' }
  | { kind: 'no_organization' }
  | { kind: 'not_found' }
  | { kind: 'error'; message?: string }
  | { kind: 'ready' }

export function RolesPermissionsPage() {
  const { activeOrg, loading: orgLoading } = useActiveOrg()
  const toast = useToast()

  const [loadState, setLoadState] = useState<PageLoadState>({ kind: 'loading' })
  const [permissions, setPermissions] = useState<RolePermission[]>([])
  const [roles, setRoles] = useState<RoleSummary[]>([])

  const [selectedRoleId, setSelectedRoleId] = useState<string | null>(null)
  const [selectedRole, setSelectedRole] = useState<RoleDetail | null>(null)
  const [roleLoading, setRoleLoading] = useState(false)

  // Draft state for selected role
  const [draftPermissions, setDraftPermissions] = useState<Set<string>>(new Set())
  const [draftDescription, setDraftDescription] = useState<string>('')

  // Modals & Action States
  const [isCreateModalOpen, setIsCreateModalOpen] = useState(false)
  const [isCreatingRole, setIsCreatingRole] = useState(false)
  const [isDeleteModalOpen, setIsDeleteModalOpen] = useState(false)
  const [isDeletingRole, setIsDeletingRole] = useState(false)
  const [deleteErrorMessage, setDeleteErrorMessage] = useState<string | null>(null)

  // Notices & Operation Feedback
  const [isSaving, setIsSaving] = useState(false)
  const [notice, setNotice] = useState<{ tone: 'success' | 'error'; text: string } | null>(null)

  const organizationId = activeOrg?.id ?? null
  const isOwner = activeOrg?.role_name?.toLowerCase() === 'owner'
  const canManageRoles = isOwner || (activeOrg?.permissions?.includes('roles.manage') ?? false)

  // 1. Initial Load: permissions catalogue & organization roles
  useEffect(() => {
    if (orgLoading) return

    if (!activeOrg || !organizationId) {
      setLoadState({ kind: 'no_organization' })
      return
    }

    let cancelled = false

    void (async () => {
      setLoadState({ kind: 'loading' })

      const [permissionsResult, rolesResult] = await Promise.all([
        getPermissions(organizationId),
        getRoles(organizationId),
      ])

      if (cancelled) return

      if (permissionsResult.kind === 'forbidden' || rolesResult.kind === 'forbidden') {
        setLoadState({ kind: 'forbidden' })
        return
      }

      if (permissionsResult.kind === 'not_found' || rolesResult.kind === 'not_found') {
        setLoadState({ kind: 'not_found' })
        return
      }

      if (permissionsResult.kind !== 'success' || rolesResult.kind !== 'success') {
        setLoadState({ kind: 'error' })
        return
      }

      setPermissions(permissionsResult.permissions)
      setRoles(rolesResult.roles)
      setLoadState({ kind: 'ready' })

      // Auto-select the first role if none is selected yet (prefer admin or owner)
      if (rolesResult.roles.length > 0) {
        const preferredRole =
          rolesResult.roles.find((r) => r.name.toLowerCase() === 'admin') ||
          rolesResult.roles.find((r) => r.name.toLowerCase() === 'owner') ||
          rolesResult.roles[0]

        setSelectedRoleId(preferredRole.id)
      }
    })()

    return () => {
      cancelled = true
    }
  }, [activeOrg, organizationId, orgLoading])

  // 2. Load Selected Role Details
  const loadRoleDetail = useCallback(
    async (roleId: string) => {
      if (!organizationId) return

      setRoleLoading(true)
      try {
        const result = await getRole(organizationId, roleId)
        if (result.kind === 'success') {
          setSelectedRole(result.role)
          setDraftPermissions(new Set(result.role.permissions.map((p) => p.id)))
          setDraftDescription(result.role.description || '')
        } else if (result.kind === 'not_found') {
          setNotice({ tone: 'error', text: 'The selected role no longer exists.' })
          setSelectedRole(null)
          setSelectedRoleId(null)
        } else {
          setNotice({ tone: 'error', text: 'Could not load role details.' })
        }
      } finally {
        setRoleLoading(false)
      }
    },
    [organizationId],
  )

  useEffect(() => {
    if (selectedRoleId) {
      void loadRoleDetail(selectedRoleId)
    }
  }, [selectedRoleId, loadRoleDetail])

  // 3. Group the global 24 permissions into the 9 canonical domains
  const domainGroups = useMemo(() => {
    return groupPermissionsIntoDomains(permissions)
  }, [permissions])

  // 4. Compute changes diff between draft state and saved role
  const hasChanges = useMemo(() => {
    if (!selectedRole) return false
    const origPerms = new Set(selectedRole.permissions.map((p) => p.id))
    const isDescChanged = draftDescription.trim() !== (selectedRole.description || '').trim()
    const arePermsChanged =
      draftPermissions.size !== origPerms.size ||
      Array.from(draftPermissions).some((id) => !origPerms.has(id))
    return isDescChanged || arePermsChanged
  }, [draftPermissions, draftDescription, selectedRole])

  // Permission counts map for the role selector
  const permissionCounts = useMemo<Record<string, number>>(() => {
    const map: Record<string, number> = {}
    for (const r of roles) {
      map[r.id] = r.permission_count ?? r.permissions?.length ?? 0
    }
    if (selectedRole) {
      map[selectedRole.id] = selectedRole.permissions.length
    }
    return map
  }, [roles, selectedRole])

  // Handler: Selecting a role
  const handleSelectRole = (role: RoleSummary) => {
    if (role.id === selectedRoleId) return
    setNotice(null)
    setSelectedRoleId(role.id)
  }

  // Handler: Toggle single permission
  const handleTogglePermission = (permissionId: string, nextState: boolean) => {
    setDraftPermissions((prev) => {
      const next = new Set(prev)
      if (nextState) {
        next.add(permissionId)
      } else {
        next.delete(permissionId)
      }
      return next
    })
  }

  // Handler: Grant all in domain group
  const handleGrantAllInGroup = (ids: string[]) => {
    setDraftPermissions((prev) => {
      const next = new Set(prev)
      for (const id of ids) next.add(id)
      return next
    })
  }

  // Handler: Revoke all in domain group
  const handleRevokeAllInGroup = (ids: string[]) => {
    setDraftPermissions((prev) => {
      const next = new Set(prev)
      for (const id of ids) next.delete(id)
      return next
    })
  }

  // Handler: Discard changes
  const handleDiscardChanges = () => {
    if (!selectedRole) return
    setDraftPermissions(new Set(selectedRole.permissions.map((p) => p.id)))
    setDraftDescription(selectedRole.description || '')
    setNotice(null)
  }

  // Handler: Save changes
  const handleSaveChanges = async () => {
    if (!organizationId || !selectedRole) return

    setIsSaving(true)
    setNotice(null)

    try {
      const updatePayload = {
        description: draftDescription.trim() ? draftDescription.trim() : null,
        permissions: Array.from(draftPermissions),
      }

      const result = await updateRole(organizationId, selectedRole.id, updatePayload)

      if (result.kind === 'success' && result.role) {
        setSelectedRole(result.role)
        setDraftPermissions(new Set(result.role.permissions.map((p) => p.id)))
        setDraftDescription(result.role.description || '')

        // Update in roles list
        setRoles((currentRoles) =>
          currentRoles.map((r) =>
            r.id === result.role!.id
              ? {
                  ...r,
                  description: result.role!.description,
                  permission_count: result.role!.permission_count,
                  is_customized: result.role!.is_customized,
                }
              : r,
          ),
        )

        const successMsg = result.message || `Successfully updated role "${selectedRole.name}".`
        setNotice({
          tone: 'success',
          text: successMsg,
        })
        toast.success(successMsg)
      } else {
        const errorText = roleMutationErrorMessage(result) || 'Could not update role permissions.'
        setNotice({
          tone: 'error',
          text: errorText,
        })
        toast.error(errorText)
      }
    } finally {
      setIsSaving(false)
    }
  }

  // Handler: Create custom role
  const handleCreateRole = async (
    name: string,
    description: string | null,
    permissionIds: string[],
  ): Promise<boolean> => {
    if (!organizationId) return false

    setIsCreatingRole(true)
    setNotice(null)

    try {
      const result = await createRole(organizationId, {
        name,
        description,
        permissions: permissionIds,
      })

      if (result.kind === 'success' && result.role) {
        const newRole = result.role
        setRoles((prev) => [...prev, newRole])
        setSelectedRoleId(newRole.id)
        setSelectedRole(newRole)
        setDraftPermissions(new Set(newRole.permissions.map((p) => p.id)))
        setDraftDescription(newRole.description || '')

        const successText = result.message || `Custom role "${newRole.name}" created successfully.`
        setNotice({
          tone: 'success',
          text: successText,
        })
        toast.success(successText)
        return true
      } else {
        const errorMsg = roleMutationErrorMessage(result) || 'Failed to create role.'
        setNotice({ tone: 'error', text: errorMsg })
        toast.error(errorMsg)
        return false
      }
    } finally {
      setIsCreatingRole(false)
    }
  }

  // Handler: Delete custom role
  const handleConfirmDeleteRole = async () => {
    if (!organizationId || !selectedRole) return

    setIsDeletingRole(true)
    setDeleteErrorMessage(null)

    try {
      const result = await deleteRole(organizationId, selectedRole.id)

      if (result.kind === 'success') {
        const remainingRoles = roles.filter((r) => r.id !== selectedRole.id)
        setRoles(remainingRoles)
        setIsDeleteModalOpen(false)

        // Select first available role
        if (remainingRoles.length > 0) {
          const fallback =
            remainingRoles.find((r) => r.name.toLowerCase() === 'admin') || remainingRoles[0]
          setSelectedRoleId(fallback.id)
        } else {
          setSelectedRoleId(null)
          setSelectedRole(null)
        }

        const delMsg = result.message || `Role "${selectedRole.name}" deleted.`
        setNotice({
          tone: 'success',
          text: delMsg,
        })
        toast.success(delMsg)
      } else {
        const msg = roleMutationErrorMessage(result) || 'Failed to delete role.'
        setDeleteErrorMessage(msg)
        toast.error(msg)
      }
    } finally {
      setIsDeletingRole(false)
    }
  }

  // --- Render Fallbacks ---
  if (loadState.kind === 'loading' || orgLoading) {
    return (
      <div className="role-studio-loading-shell" aria-live="polite" role="status">
        <div className="studio-spinner" aria-hidden="true" />
        <p>Loading Role Studio…</p>
      </div>
    )
  }

  if (loadState.kind === 'forbidden') {
    return <AccessDenied requiredPermissions={['roles.view']} />
  }

  if (loadState.kind === 'no_organization') {
    return (
      <div className="studio-error-state" role="alert">
        <ShieldAlert size={32} className="studio-error-icon" aria-hidden="true" />
        <h2>No Active Organization</h2>
        <p>You must belong to an active organization to configure roles and permissions.</p>
      </div>
    )
  }

  if (loadState.kind === 'error' || loadState.kind === 'not_found') {
    return (
      <div className="studio-error-state" role="alert">
        <ShieldAlert size={32} className="studio-error-icon" aria-hidden="true" />
        <h2>Role Studio Unavailable</h2>
        <p>
          Could not load the organization role catalogue. Please verify your connection or try again.
        </p>
      </div>
    )
  }

  return (
    <div className="role-studio-page" aria-labelledby="role-studio-title">
      {/* Top Banner & Context Header */}
      <header className="role-studio-header">
        <div className="role-studio-header-main">
          <div className="crest-divider" aria-hidden="true">
            <span />
            <span />
          </div>
          <p className="eyebrow">Organization · Access &amp; Governance</p>
          <h1 id="role-studio-title" className="role-studio-title">
            Role Studio
          </h1>
          <p className="role-studio-subtitle">
            Configure enterprise roles, fine-grained access boundaries, and operational permissions
            for <strong>{activeOrg?.name}</strong>.
          </p>
        </div>

        <div className="role-studio-header-context">
          <div className="studio-context-pills">
            <div className="studio-context-pill">
              <Building2 size={14} aria-hidden="true" />
              <span>{activeOrg?.name}</span>
            </div>
            <div className="studio-context-pill studio-context-role-pill">
              <Shield size={14} aria-hidden="true" />
              <span>Acting as {activeOrg?.role_name}</span>
            </div>
          </div>

          {canManageRoles && (
            <button
              type="button"
              className="studio-btn studio-btn-primary studio-btn-header"
              onClick={() => setIsCreateModalOpen(true)}
            >
              <Plus size={16} strokeWidth={2.5} aria-hidden="true" />
              <span>Create Custom Role</span>
            </button>
          )}
        </div>
      </header>

      {/* Main Studio Two-Column Layout */}
      <div className="role-studio-workspace-container">
        {/* Left Column: Role Selector (Master) */}
        <RoleSelector
          roles={roles}
          selectedRoleId={selectedRoleId}
          onSelectRole={handleSelectRole}
          canCreateRole={canManageRoles}
          onOpenCreateModal={() => setIsCreateModalOpen(true)}
          permissionCounts={permissionCounts}
        />

        {/* Right Column: Permission Workspace (Detail) */}
        <PermissionWorkspace
          selectedRole={selectedRole}
          domainGroups={domainGroups}
          roleLoading={roleLoading}
          isOwner={isOwner}
          canManageRoles={canManageRoles}
          draftPermissions={draftPermissions}
          draftDescription={draftDescription}
          hasChanges={hasChanges}
          onTogglePermission={handleTogglePermission}
          onGrantAllInGroup={handleGrantAllInGroup}
          onRevokeAllInGroup={handleRevokeAllInGroup}
          onChangeDescription={setDraftDescription}
          onSaveChanges={handleSaveChanges}
          onDiscardChanges={handleDiscardChanges}
          onDeleteRole={() => {
            setDeleteErrorMessage(null)
            setIsDeleteModalOpen(true)
          }}
          isSaving={isSaving}
          isDeleting={isDeletingRole}
          saveNotice={notice}
          onDismissNotice={() => setNotice(null)}
        />
      </div>

      {/* Create Custom Role Modal */}
      <CreateRoleModal
        isOpen={isCreateModalOpen}
        onClose={() => setIsCreateModalOpen(false)}
        domainGroups={domainGroups}
        onSubmit={handleCreateRole}
        isSubmitting={isCreatingRole}
      />

      {/* Delete Custom Role Confirmation Dialog */}
      <DeleteRoleModal
        isOpen={isDeleteModalOpen}
        onClose={() => {
          setIsDeleteModalOpen(false)
          setDeleteErrorMessage(null)
        }}
        role={selectedRole}
        onConfirmDelete={handleConfirmDeleteRole}
        isDeleting={isDeletingRole}
        errorMessage={deleteErrorMessage}
      />
    </div>
  )
}

export default RolesPermissionsPage
