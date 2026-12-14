import {
  Building2,
  Cpu,
  Files,
  FolderKanban,
  KeyRound,
  Network,
  ScrollText,
  Settings,
  Shield,
  Users,
} from 'lucide-react'
import type { PermissionDomainGroup } from '../rolesPermissionsApi'
import { PermissionRow } from './PermissionRow'

export interface PermissionGroupCardProps {
  group: PermissionDomainGroup
  grantedIds: Set<string>
  isEditable: boolean
  onToggle: (permissionId: string, nextState: boolean) => void
  onGrantAll?: (permissionIds: string[]) => void
  onRevokeAll?: (permissionIds: string[]) => void
  disabled?: boolean
}

function getDomainIcon(name: string) {
  switch (name) {
    case 'Building2':
      return <Building2 size={18} strokeWidth={2} aria-hidden="true" />
    case 'Users':
      return <Users size={18} strokeWidth={2} aria-hidden="true" />
    case 'KeyRound':
      return <KeyRound size={18} strokeWidth={2} aria-hidden="true" />
    case 'Files':
      return <Files size={18} strokeWidth={2} aria-hidden="true" />
    case 'Cpu':
      return <Cpu size={18} strokeWidth={2} aria-hidden="true" />
    case 'FolderKanban':
      return <FolderKanban size={18} strokeWidth={2} aria-hidden="true" />
    case 'ScrollText':
      return <ScrollText size={18} strokeWidth={2} aria-hidden="true" />
    case 'Settings':
      return <Settings size={18} strokeWidth={2} aria-hidden="true" />
    case 'Network':
      return <Network size={18} strokeWidth={2} aria-hidden="true" />
    default:
      return <Shield size={18} strokeWidth={2} aria-hidden="true" />
  }
}

export function PermissionGroupCard({
  group,
  grantedIds,
  isEditable,
  onToggle,
  onGrantAll,
  onRevokeAll,
  disabled = false,
}: PermissionGroupCardProps) {
  const grantedCount = group.permissions.filter((p) => grantedIds.has(p.id)).length
  const totalCount = group.permissions.length
  const allGranted = totalCount > 0 && grantedCount === totalCount
  const noneGranted = grantedCount === 0

  const groupPermissionIds = group.permissions.map((p) => p.id)

  return (
    <div className="domain-card" aria-labelledby={`domain-${group.id}-title`}>
      <header className="domain-card-header">
        <div className="domain-card-title-group">
          <div className="domain-card-icon">{getDomainIcon(group.icon)}</div>
          <div>
            <div className="domain-card-heading-row">
              <h3 id={`domain-${group.id}-title`} className="domain-card-title">
                {group.label}
              </h3>
              <span className={`domain-card-badge ${allGranted ? 'is-complete' : noneGranted ? 'is-empty' : 'is-partial'}`}>
                {grantedCount} of {totalCount} active
              </span>
            </div>
            <p className="domain-card-description">{group.description}</p>
          </div>
        </div>

        {isEditable && totalCount > 1 && (
          <div className="domain-card-quick-actions">
            <button
              type="button"
              className="domain-quick-action-btn"
              onClick={() => onGrantAll?.(groupPermissionIds)}
              disabled={disabled || allGranted}
              aria-label={`Grant all ${group.label} permissions`}
            >
              Grant all
            </button>
            <span className="domain-quick-action-divider" aria-hidden="true">·</span>
            <button
              type="button"
              className="domain-quick-action-btn"
              onClick={() => onRevokeAll?.(groupPermissionIds)}
              disabled={disabled || noneGranted}
              aria-label={`Revoke all ${group.label} permissions`}
            >
              Revoke all
            </button>
          </div>
        )}
      </header>

      <div className="domain-card-list">
        {group.permissions.map((permission) => (
          <PermissionRow
            key={permission.id}
            permission={permission}
            isGranted={grantedIds.has(permission.id)}
            isEditable={isEditable}
            onToggle={onToggle}
            disabled={disabled}
          />
        ))}
      </div>
    </div>
  )
}
