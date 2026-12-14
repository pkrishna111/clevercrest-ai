import { Check, Minus } from 'lucide-react'
import type { RolePermission } from '../rolesPermissionsApi'

export interface PermissionRowProps {
  permission: RolePermission
  isGranted: boolean
  isEditable: boolean
  onToggle?: (permissionId: string, nextState: boolean) => void
  disabled?: boolean
}

/** Human-friendly display label derived from the permission name. */
function formatActionTitle(name: string): string {
  const parts = name.split('.')
  if (parts.length < 2) return name
  const [resource, action] = parts

  const formatWord = (w: string) => w.charAt(0).toUpperCase() + w.slice(1).toLowerCase()
  const formattedAction = action.split('_').map(formatWord).join(' ')
  const formattedResource = resource.split('_').map(formatWord).join(' ')

  return `${formattedAction} ${formattedResource}`
}

export function PermissionRow({
  permission,
  isGranted,
  isEditable,
  onToggle,
  disabled = false,
}: PermissionRowProps) {
  const actionTitle = formatActionTitle(permission.name)

  return (
    <div className={`permission-row ${isGranted ? 'is-granted' : 'is-denied'} ${isEditable ? 'is-editable' : ''}`}>
      <div className="permission-row-info">
        <div className="permission-row-header">
          <span className="permission-row-title">{actionTitle}</span>
          <code className="permission-row-key">{permission.name}</code>
        </div>
        {permission.description && (
          <p className="permission-row-description">{permission.description}</p>
        )}
      </div>

      <div className="permission-row-action">
        {isEditable ? (
          <button
            type="button"
            role="switch"
            aria-checked={isGranted}
            aria-label={`${isGranted ? 'Revoke' : 'Grant'} ${permission.name}`}
            className={`studio-switch ${isGranted ? 'is-checked' : ''}`}
            onClick={() => onToggle?.(permission.id, !isGranted)}
            disabled={disabled}
          >
            <span className="studio-switch-track">
              <span className="studio-switch-thumb" />
            </span>
            <span className="studio-switch-text">{isGranted ? 'Granted' : 'Revoked'}</span>
          </button>
        ) : (
          <span
            className={`studio-status-pill ${isGranted ? 'is-granted' : 'is-denied'}`}
            aria-label={`${permission.name}: ${isGranted ? 'Granted' : 'Not granted'}`}
          >
            {isGranted ? (
              <>
                <Check size={13} strokeWidth={2.5} aria-hidden="true" />
                <span>Granted</span>
              </>
            ) : (
              <>
                <Minus size={13} strokeWidth={2} aria-hidden="true" />
                <span>Not Granted</span>
              </>
            )}
          </span>
        )}
      </div>
    </div>
  )
}
