import { useMemo } from 'react'
import { StatusChip } from '../../../components/ui/StatusChip'
import type { RoleSummary } from '../rolesPermissionsApi'

export interface RoleTableProps {
  roles: readonly RoleSummary[]
  /** Grants currently held by each role id, used for the column count. */
  permissionCounts: Readonly<Record<string, number>>
  /** Id of the role being edited, so the row can be marked as selected. */
  selectedRoleId?: string | null
  onSelect: (role: RoleSummary) => void
}

/**
 * Editorial data table for the role catalog.
 *
 * Rows are buttons rather than links because selecting a role loads its
 * permissions inline on this page; there is no role detail route. System roles
 * are marked as fixed, which is why the action label differs per row.
 */
export function RoleTable({
  roles,
  permissionCounts,
  selectedRoleId,
  onSelect,
}: RoleTableProps) {
  const hasSelection = Boolean(selectedRoleId)

  const rows = useMemo(
    () =>
      roles.map((role) => ({
        role,
        isSelected: role.id === selectedRoleId,
      })),
    [roles, selectedRoleId],
  )

  return (
    <table className="roles-permissions-table" aria-label="Organization roles">
      <thead>
        <tr>
          <th scope="col">Role</th>
          <th scope="col">Description</th>
          <th scope="col">Type</th>
          <th scope="col">Permissions</th>
          <th scope="col">
            <span className="roles-permissions-sr-only">Actions</span>
          </th>
        </tr>
      </thead>
      <tbody>
        {rows.map(({ role, isSelected }) => (
          <tr
            className={isSelected ? 'is-selected' : undefined}
            key={role.id}
            aria-selected={isSelected}
          >
            <td className="roles-permissions-cell-name" data-label="Role">
              {role.name}
            </td>
            <td data-label="Description">
              {role.description || <span className="roles-permissions-cell-empty">—</span>}
            </td>
            <td data-label="Type">
              <StatusChip
                status={role.is_system ? 'system' : 'custom'}
                label={role.is_system ? 'System' : 'Custom'}
                ariaLabel={role.is_system ? 'Type: System role' : 'Type: Custom role'}
              />
            </td>
            <td data-label="Permissions">
              {role.permission_count ?? permissionCounts[role.id] ?? (role.permissions?.length ?? 0)}
            </td>
            <td className="roles-permissions-cell-action" data-label="Actions">
              <button
                type="button"
                className="roles-permissions-action"
                onClick={() => onSelect(role)}
                aria-label={
                  hasSelection && isSelected
                    ? `Editing ${role.name}`
                    : `Review permissions for ${role.name}`
                }
              >
                {hasSelection && isSelected ? 'Editing' : 'Review'}
              </button>
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  )
}