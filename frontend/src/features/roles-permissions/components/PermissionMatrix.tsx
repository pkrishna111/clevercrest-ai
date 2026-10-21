import {
  groupPermissionsByResource,
  permissionActionLabel,
  type RolePermission,
} from '../rolesPermissionsApi'

export interface PermissionMatrixProps {
  /** The global catalogue, in catalogue order. */
  permissions: readonly RolePermission[]
  /** Ids of the permissions currently granted to the role being edited. */
  selectedIds: ReadonlySet<string>
  /** Called with the full next selection whenever a checkbox is toggled. */
  onToggle: (permissionId: string, checked: boolean) => void
  /**
   * When true every control is read-only. System roles are fixed by the backend
   * and are never editable, so their matrix is shown but not operable.
   */
  readOnly?: boolean
  /** Rendered as the field's accessible name. */
  legend?: string
}

/**
 * The permission grid for one role.
 *
 * Permissions are grouped by resource because the catalogue is flat but the
 * decision is made per resource. Each permission is a real checkbox so the
 * selection is keyboard- and screen-reader-operable without custom key
 * handling; the surrounding fieldset carries the group labels.
 */
export function PermissionMatrix({
  permissions,
  selectedIds,
  onToggle,
  readOnly = false,
  legend = 'Permissions',
}: PermissionMatrixProps) {
  const groups = groupPermissionsByResource(permissions)

  return (
    <fieldset className="roles-permissions-matrix" disabled={readOnly}>
      <legend className="roles-permissions-matrix-legend">{legend}</legend>

      {groups.map((group) => (
        <section
          className="roles-permissions-group"
          key={group.resource}
          aria-label={group.label}
        >
          <p className="roles-permissions-group-label">{group.label}</p>

          <div className="roles-permissions-group-items">
            {group.permissions.map((permission) => {
              const inputId = `permission-${permission.id}`
              const hintId = `${inputId}-hint`

              return (
                <div className="roles-permission" key={permission.id}>
                  <input
                    className="roles-permission-checkbox"
                    type="checkbox"
                    id={inputId}
                    checked={selectedIds.has(permission.id)}
                    disabled={readOnly}
                    aria-describedby={hintId}
                    onChange={(event) => onToggle(permission.id, event.target.checked)}
                  />
                  <div className="roles-permission-body">
                    <label className="roles-permission-label" htmlFor={inputId}>
                      <span className="roles-permission-action">
                        {permissionActionLabel(permission)}
                      </span>
                      <code className="roles-permission-name">{permission.name}</code>
                    </label>
                    {permission.description && (
                      <p className="roles-permission-hint" id={hintId}>
                        {permission.description}
                      </p>
                    )}
                  </div>
                </div>
              )
            })}
          </div>
        </section>
      ))}

      {groups.length === 0 && (
        <p className="roles-permissions-matrix-empty">
          No permissions are available in this organization yet.
        </p>
      )}
    </fieldset>
  )
}