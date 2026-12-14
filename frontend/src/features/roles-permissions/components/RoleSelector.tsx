import { useMemo, useState } from 'react'
import {
  Eye,
  Plus,
  Search,
  Shield,
  Sparkles,
  User,
  UserCog,
  X,
} from 'lucide-react'
import type { RoleSummary } from '../rolesPermissionsApi'

export interface RoleSelectorProps {
  roles: readonly RoleSummary[]
  selectedRoleId: string | null
  onSelectRole: (role: RoleSummary) => void
  canCreateRole: boolean
  onOpenCreateModal: () => void
  permissionCounts: Record<string, number>
}

function getRoleIcon(name: string, isSystem: boolean) {
  if (!isSystem) {
    return <Sparkles size={16} strokeWidth={2} aria-hidden="true" />
  }
  switch (name.toLowerCase()) {
    case 'owner':
      return <Shield size={16} strokeWidth={2} aria-hidden="true" />
    case 'admin':
      return <UserCog size={16} strokeWidth={2} aria-hidden="true" />
    case 'member':
      return <User size={16} strokeWidth={2} aria-hidden="true" />
    case 'viewer':
      return <Eye size={16} strokeWidth={2} aria-hidden="true" />
    default:
      return <Shield size={16} strokeWidth={2} aria-hidden="true" />
  }
}

export function RoleSelector({
  roles,
  selectedRoleId,
  onSelectRole,
  canCreateRole,
  onOpenCreateModal,
  permissionCounts,
}: RoleSelectorProps) {
  const [searchQuery, setSearchQuery] = useState('')

  const filteredRoles = useMemo(() => {
    if (!searchQuery.trim()) return roles
    const q = searchQuery.toLowerCase()
    return roles.filter(
      (r) =>
        r.name.toLowerCase().includes(q) ||
        (r.description && r.description.toLowerCase().includes(q)),
    )
  }, [roles, searchQuery])

  const systemRoles = useMemo(
    () => filteredRoles.filter((r) => r.is_system),
    [filteredRoles],
  )
  const customRoles = useMemo(
    () => filteredRoles.filter((r) => !r.is_system),
    [filteredRoles],
  )

  const renderRoleCard = (role: RoleSummary) => {
    const isSelected = role.id === selectedRoleId
    const count =
      role.permission_count ??
      permissionCounts[role.id] ??
      (role.permissions?.length ?? 0)
    const memberCount = role.member_count ?? 0

    return (
      <button
        key={role.id}
        type="button"
        className={`role-nav-card ${isSelected ? 'is-selected' : ''} ${role.is_system ? 'is-system-role' : 'is-custom-role'}`}
        onClick={() => onSelectRole(role)}
        aria-selected={isSelected}
        aria-label={`${role.name} role, ${count} permissions, ${memberCount} members`}
      >
        <div className="role-nav-card-top">
          <div className="role-nav-icon-title">
            <span className={`role-nav-icon role-nav-icon-${role.name.toLowerCase()}`}>
              {getRoleIcon(role.name, role.is_system)}
            </span>
            <span className="role-nav-name">{role.name}</span>
          </div>

          <div className="role-nav-badges">
            <span className={`role-type-badge ${role.is_system ? 'is-system' : 'is-custom'}`}>
              {role.is_system ? 'System' : 'Custom'}
            </span>
            {role.is_system && (
              <span
                className={`role-config-badge ${role.is_customized ? 'is-customized' : 'is-default'}`}
              >
                {role.is_customized ? 'Customized' : 'Default'}
              </span>
            )}
          </div>
        </div>

        {role.description && (
          <p className="role-nav-description">{role.description}</p>
        )}

        <div className="role-nav-metrics">
          <span className="role-nav-metric-item">
            <strong>{memberCount}</strong> {memberCount === 1 ? 'member' : 'members'}
          </span>
          <span className="role-nav-metric-dot" aria-hidden="true">·</span>
          <span className="role-nav-metric-item">
            <strong>{count}</strong> / 24 perms
          </span>
        </div>
      </button>
    )
  }

  return (
    <aside className="role-selector-panel" aria-label="Role navigation">
      <div className="role-selector-header">
        <div className="role-selector-title-row">
          <h2 className="role-selector-title">Roles</h2>
          <span className="role-selector-count">{roles.length} total</span>
        </div>

        {canCreateRole && (
          <button
            type="button"
            className="role-create-trigger-btn"
            onClick={onOpenCreateModal}
          >
            <Plus size={15} strokeWidth={2.5} aria-hidden="true" />
            <span>Create Role</span>
          </button>
        )}
      </div>

      <div className="role-search-box">
        <Search size={15} className="role-search-icon" aria-hidden="true" />
        <input
          type="text"
          className="role-search-input"
          placeholder="Filter roles…"
          value={searchQuery}
          onChange={(e) => setSearchQuery(e.target.value)}
          aria-label="Filter roles by name or description"
        />
        {searchQuery && (
          <button
            type="button"
            className="role-search-clear-btn"
            onClick={() => setSearchQuery('')}
            aria-label="Clear filter"
          >
            <X size={13} aria-hidden="true" />
          </button>
        )}
      </div>

      <div className="role-selector-groups">
        <div className="role-group-section">
          <div className="role-group-header">
            <span className="role-group-label">System Predefined</span>
            <span className="role-group-badge">{systemRoles.length}</span>
          </div>
          <div className="role-card-list">
            {systemRoles.map(renderRoleCard)}
          </div>
        </div>

        <div className="role-group-section">
          <div className="role-group-header">
            <span className="role-group-label">Custom Roles</span>
            <span className="role-group-badge">{customRoles.length}</span>
          </div>
          {customRoles.length > 0 ? (
            <div className="role-card-list">
              {customRoles.map(renderRoleCard)}
            </div>
          ) : (
            <div className="role-custom-empty">
              <p>No custom roles yet.</p>
              {canCreateRole && (
                <button
                  type="button"
                  className="role-custom-empty-link"
                  onClick={onOpenCreateModal}
                >
                  Create custom role
                </button>
              )}
            </div>
          )}
        </div>
      </div>
    </aside>
  )
}
