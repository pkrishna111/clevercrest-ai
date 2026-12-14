import { useMemo, useState } from 'react'
import {
  AlertCircle,
  CheckCircle2,
  Edit2,
  Info,
  Lock,
  RotateCcw,
  Save,
  ShieldAlert,
  Sparkles,
  Trash2,
  Users,
  X,
} from 'lucide-react'
import type {
  PermissionDomainGroup,
  RoleDetail,
} from '../rolesPermissionsApi'
import { PermissionGroupCard } from './PermissionGroupCard'

export interface PermissionWorkspaceProps {
  selectedRole: RoleDetail | null
  domainGroups: PermissionDomainGroup[]
  roleLoading: boolean
  isOwner: boolean
  canManageRoles: boolean
  draftPermissions: Set<string>
  draftDescription: string
  hasChanges: boolean
  onTogglePermission: (permissionId: string, nextState: boolean) => void
  onGrantAllInGroup: (permissionIds: string[]) => void
  onRevokeAllInGroup: (permissionIds: string[]) => void
  onChangeDescription: (desc: string) => void
  onSaveChanges: () => Promise<void>
  onDiscardChanges: () => void
  onDeleteRole: () => void
  isSaving: boolean
  isDeleting: boolean
  saveNotice: { tone: 'success' | 'error'; text: string } | null
  onDismissNotice: () => void
}

export function PermissionWorkspace({
  selectedRole,
  domainGroups,
  roleLoading,
  isOwner,
  canManageRoles,
  draftPermissions,
  draftDescription,
  hasChanges,
  onTogglePermission,
  onGrantAllInGroup,
  onRevokeAllInGroup,
  onChangeDescription,
  onSaveChanges,
  onDiscardChanges,
  onDeleteRole,
  isSaving,
  isDeleting,
  saveNotice,
  onDismissNotice,
}: PermissionWorkspaceProps) {
  const [isEditingDescription, setIsEditingDescription] = useState(false)

  const originalPermissions = useMemo(() => {
    if (!selectedRole) return new Set<string>()
    return new Set(selectedRole.permissions.map((p) => p.id))
  }, [selectedRole])

  const { addedCount, removedCount, isDescriptionChanged } = useMemo(() => {
    if (!selectedRole) {
      return { addedCount: 0, removedCount: 0, isDescriptionChanged: false }
    }
    let added = 0
    let removed = 0
    for (const id of draftPermissions) {
      if (!originalPermissions.has(id)) added++
    }
    for (const id of originalPermissions) {
      if (!draftPermissions.has(id)) removed++
    }
    const descChanged = draftDescription.trim() !== (selectedRole.description || '').trim()
    return { addedCount: added, removedCount: removed, isDescriptionChanged: descChanged }
  }, [draftPermissions, originalPermissions, draftDescription, selectedRole])

  if (!selectedRole) {
    return (
      <main className="permission-workspace permission-workspace-empty" aria-label="Role Studio Workspace">
        <div className="workspace-empty-content">
          <div className="workspace-empty-icon" aria-hidden="true">
            <Sparkles size={28} strokeWidth={1.75} />
          </div>
          <h3>Select a Role to Inspect</h3>
          <p>
            Choose any predefined or custom role from the navigation panel on the left to inspect its
            assigned permissions, review coverage, or make modifications.
          </p>
        </div>
      </main>
    )
  }

  const isOwnerRole = selectedRole.is_system && selectedRole.name.toLowerCase() === 'owner'
  const isPredefinedRole = selectedRole.is_system && !isOwnerRole
  const isCustomRole = !selectedRole.is_system

  // Authorization to edit this specific role:
  // - Owner role is NEVER editable
  // - Predefined roles (admin, member, viewer) are editable ONLY by an organization Owner
  // - Custom roles are editable by users with roles.manage
  const isRoleEditable =
    !isOwnerRole &&
    ((isPredefinedRole && isOwner) || (isCustomRole && canManageRoles))

  const grantedCount = draftPermissions.size
  const totalCatalogueCount = 24
  const coveragePercent = Math.min(100, Math.round((grantedCount / totalCatalogueCount) * 100))

  return (
    <main className="permission-workspace" aria-label={`${selectedRole.name} role details`}>
      {/* Notice Banner */}
      {saveNotice && (
        <div
          className={`studio-notice-banner studio-notice-${saveNotice.tone}`}
          role={saveNotice.tone === 'error' ? 'alert' : 'status'}
          aria-live="polite"
        >
          <div className="studio-notice-content">
            {saveNotice.tone === 'success' ? (
              <CheckCircle2 size={18} aria-hidden="true" />
            ) : (
              <ShieldAlert size={18} aria-hidden="true" />
            )}
            <span>{saveNotice.text}</span>
          </div>
          <button
            type="button"
            className="studio-notice-dismiss"
            onClick={onDismissNotice}
            aria-label="Dismiss notice"
          >
            <X size={15} aria-hidden="true" />
          </button>
        </div>
      )}

      {/* Role Workspace Hero Card */}
      <section className="workspace-hero-card" aria-labelledby="workspace-role-title">
        <div className="workspace-hero-header">
          <div className="workspace-hero-title-area">
            <div className="workspace-title-row">
              <h2 id="workspace-role-title" className="workspace-role-title">
                {selectedRole.name}
              </h2>

              <div className="workspace-hero-badges">
                <span className={`role-type-badge ${selectedRole.is_system ? 'is-system' : 'is-custom'}`}>
                  {selectedRole.is_system ? 'System Predefined' : 'Custom Organization Role'}
                </span>
                {selectedRole.is_system && (
                  <span
                    className={`role-config-badge ${selectedRole.is_customized ? 'is-customized' : 'is-default'}`}
                  >
                    {selectedRole.is_customized ? 'Customized' : 'Default'}
                  </span>
                )}
                <span className="workspace-member-chip">
                  <Users size={13} aria-hidden="true" />
                  <span>
                    {selectedRole.member_count ?? 0}{' '}
                    {(selectedRole.member_count ?? 0) === 1 ? 'member assigned' : 'members assigned'}
                  </span>
                </span>
              </div>
            </div>

            {/* Description Section with In-place Edit if Editable */}
            <div className="workspace-description-container">
              {isRoleEditable && isEditingDescription ? (
                <div className="workspace-description-edit">
                  <textarea
                    className="workspace-description-input"
                    value={draftDescription}
                    onChange={(e) => onChangeDescription(e.target.value)}
                    placeholder="Enter role description…"
                    rows={2}
                    maxLength={2000}
                    aria-label="Edit role description"
                  />
                  <div className="workspace-description-actions">
                    <button
                      type="button"
                      className="studio-btn studio-btn-sm studio-btn-secondary"
                      onClick={() => setIsEditingDescription(false)}
                    >
                      Done editing description
                    </button>
                  </div>
                </div>
              ) : (
                <div className="workspace-description-display">
                  <p className="workspace-description-text">
                    {draftDescription || (
                      <em className="workspace-description-placeholder">No description provided.</em>
                    )}
                  </p>
                  {isRoleEditable && (
                    <button
                      type="button"
                      className="workspace-description-edit-btn"
                      onClick={() => setIsEditingDescription(true)}
                      aria-label="Edit role description"
                    >
                      <Edit2 size={13} aria-hidden="true" />
                      <span>Edit</span>
                    </button>
                  )}
                </div>
              )}
            </div>
          </div>

          {/* Action Toolbar */}
          <div className="workspace-hero-actions">
            {isCustomRole && canManageRoles && (
              <button
                type="button"
                className="studio-btn studio-btn-danger"
                onClick={onDeleteRole}
                disabled={isSaving || isDeleting}
                aria-label={`Delete custom role ${selectedRole.name}`}
              >
                <Trash2 size={15} aria-hidden="true" />
                <span>{isDeleting ? 'Deleting…' : 'Delete Role'}</span>
              </button>
            )}
          </div>
        </div>

        {/* Coverage Progress Bar */}
        <div className="workspace-coverage-meter">
          <div className="workspace-coverage-labels">
            <span className="coverage-label-text">
              <strong>{grantedCount}</strong> of <strong>{totalCatalogueCount}</strong> permissions granted
            </span>
            <span className="coverage-percent-text">{coveragePercent}% catalogue coverage</span>
          </div>
          <div
            className="coverage-progress-track"
            role="progressbar"
            aria-valuenow={grantedCount}
            aria-valuemin={0}
            aria-valuemax={totalCatalogueCount}
            aria-label={`${selectedRole.name} permission coverage`}
          >
            <div
              className={`coverage-progress-fill ${coveragePercent === 100 ? 'is-complete' : ''}`}
              style={{ width: `${coveragePercent}%` }}
            />
          </div>
        </div>

        {/* Informative Governance Banner */}
        <div className="workspace-governance-callout">
          {isOwnerRole ? (
            <div className="governance-callout-item is-locked">
              <Lock size={15} aria-hidden="true" />
              <span>
                <strong>Root Authority Invariant:</strong> The Owner role possesses complete access to all
                24 organization permissions. Its definition is immutable to preserve system integrity.
              </span>
            </div>
          ) : isPredefinedRole && isOwner ? (
            <div className="governance-callout-item is-editable">
              <Info size={15} aria-hidden="true" />
              <span>
                <strong>Owner Customization Active:</strong> As an Organization Owner, you can grant or
                revoke permissions for this predefined role. Changes take effect on next member load.
              </span>
            </div>
          ) : isPredefinedRole && !isOwner ? (
            <div className="governance-callout-item is-readonly">
              <Info size={15} aria-hidden="true" />
              <span>
                <strong>Read-Only Inspection:</strong> Only Organization Owners can customize predefined
                system roles. You are inspecting the currently assigned permissions.
              </span>
            </div>
          ) : isCustomRole && canManageRoles ? (
            <div className="governance-callout-item is-editable">
              <Info size={15} aria-hidden="true" />
              <span>
                <strong>Custom Role Configuration:</strong> You can fine-tune permissions for this role or
                delete it when it is no longer assigned to members.
              </span>
            </div>
          ) : (
            <div className="governance-callout-item is-readonly">
              <Info size={15} aria-hidden="true" />
              <span>
                <strong>Read-Only Inspection:</strong> You are viewing custom role permissions.
              </span>
            </div>
          )}
        </div>
      </section>

      {/* Floating Sticky Changes Bar when Changes Exist */}
      {hasChanges && (
        <aside className="studio-changes-bar" role="status" aria-live="polite">
          <div className="studio-changes-info">
            <AlertCircle size={18} className="studio-changes-icon" aria-hidden="true" />
            <div>
              <p className="studio-changes-title">Unsaved Role Changes</p>
              <p className="studio-changes-diff">
                {addedCount > 0 && <span className="diff-added">+{addedCount} granted </span>}
                {removedCount > 0 && <span className="diff-removed">-{removedCount} revoked </span>}
                {isDescriptionChanged && <span className="diff-desc">· description modified</span>}
              </p>
            </div>
          </div>

          <div className="studio-changes-actions">
            <button
              type="button"
              className="studio-btn studio-btn-secondary"
              onClick={onDiscardChanges}
              disabled={isSaving}
            >
              <RotateCcw size={14} aria-hidden="true" />
              <span>Discard</span>
            </button>
            <button
              type="button"
              className="studio-btn studio-btn-primary"
              onClick={onSaveChanges}
              disabled={isSaving}
            >
              <Save size={14} aria-hidden="true" />
              <span>{isSaving ? 'Saving changes…' : 'Save Changes'}</span>
            </button>
          </div>
        </aside>
      )}

      {/* Loading Indicator */}
      {roleLoading && (
        <div className="workspace-loading-overlay" aria-live="polite" role="status">
          <div className="studio-spinner" aria-hidden="true" />
          <span>Synchronizing role permissions…</span>
        </div>
      )}

      {/* 9 Enterprise Domain Group Cards */}
      <section className="workspace-domain-groups" aria-label="Permission categories">
        {domainGroups.map((group) => (
          <PermissionGroupCard
            key={group.id}
            group={group}
            grantedIds={draftPermissions}
            isEditable={isRoleEditable}
            onToggle={onTogglePermission}
            onGrantAll={onGrantAllInGroup}
            onRevokeAll={onRevokeAllInGroup}
            disabled={isSaving}
          />
        ))}
      </section>
    </main>
  )
}
