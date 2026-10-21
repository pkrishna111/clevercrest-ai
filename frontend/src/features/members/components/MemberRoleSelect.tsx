import { memberDisplayName, type Member } from '../membersApi'

export interface MemberRoleSelectProps {
  member: Member
  /** Every role in the organization, from the RBAC roles endpoint. */
  roles: readonly { id: string; name: string; is_system: boolean }[]
  /** Role ids this viewer may hand out. `owner` is included only for an owner. */
  assignableRoleIds: ReadonlySet<string>
  /** True while this member's role is being saved. */
  saving: boolean
  /** True for the signed-in viewer's own row, which cannot be changed. */
  isSelf: boolean
  /** True when the membership is removed and must be reactivated first. */
  removed: boolean
  /** True if the viewer has permission to manage members. */
  canManageMembers?: boolean
  onChange: (member: Member, roleId: string) => void
}

/**
 * Native `<select>` for assigning an organization role to one member.
 *
 * The option list comes from the RBAC roles endpoint, so system roles and
 * custom roles created in Roles & Permissions are both offered and nothing is
 * hardcoded here. Custom roles are marked so an administrator can tell a built-in
 * role from one they created.
 *
 * Only roles this viewer may assign appear, because offering a role the backend
 * would always refuse is worse than not offering it. The member's current role is
 * always present even when it is not assignable, so the select displays the truth
 * rather than falling back to its first option.
 *
 * The select is disabled while saving, for the viewer's own row (the backend
 * refuses self-management) and for a removed membership (its role cannot change
 * until it is reactivated). The reason is always stated in the hint text, so a
 * disabled control is never a dead end.
 */
export function MemberRoleSelect({
  member,
  roles,
  assignableRoleIds,
  saving,
  isSelf,
  removed,
  canManageMembers = true,
  onChange,
}: MemberRoleSelectProps) {
  const hintId = `member-role-hint-${member.id}`
  const name = memberDisplayName(member)

  const offeredRoles = roles.filter(
    (role) => assignableRoleIds.has(role.id) || role.id === member.role_id,
  )

  const displayRoles =
    offeredRoles.length > 0
      ? offeredRoles
      : [{ id: member.role_id, name: member.role_name, is_system: member.role_is_system }]

  const hint = !canManageMembers
    ? 'Roles can only be changed by an administrator.'
    : isSelf
      ? 'You cannot change your own role.'
      : removed
        ? 'Reactivate this member before changing their role.'
        : saving
          ? 'Saving role…'
          : offeredRoles.length === 0
            ? 'No roles are defined for this organization yet.'
            : `${assignableRoleIds.size} of ${roles.length} roles can be assigned by you.`

  return (
    <>
      <label className="members-sr-only" htmlFor={`member-role-${member.id}`}>
        Organization role for {name}
      </label>
      <select
        id={`member-role-${member.id}`}
        className="members-role-select"
        value={member.role_id}
        disabled={saving || isSelf || removed || !canManageMembers || displayRoles.length === 0}
        onChange={(event) => onChange(member, event.target.value)}
        aria-describedby={hintId}
      >
        {displayRoles.map((role) => (
          <option key={role.id} value={role.id}>
            {role.name}
            {role.is_system ? '' : ' (custom)'}
          </option>
        ))}
      </select>
      <p className="members-hint" id={hintId}>
        {hint}
      </p>
    </>
  )
}