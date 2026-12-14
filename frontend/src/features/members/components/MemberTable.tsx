import { StatusChip } from '../../../components/ui/StatusChip'
import { MemberRoleSelect } from './MemberRoleSelect'
import {
  formatJoinedDate,
  isSelf as rowIsSelf,
  memberDisplayName,
  type Member,
  type MembershipStatus,
} from '../membersApi'

/** The lifecycle transitions the status endpoint can be asked to make. */
export type LifecycleAction = 'active' | 'suspended' | 'removed'

export interface MemberTableProps {
  members: readonly Member[]
  roles: readonly { id: string; name: string; is_system: boolean }[]
  /** Membership id whose controls are busy, or null when nothing is saving. */
  savingMemberId: string | null
  /** Lifecycle transition staged for confirmation, or null. */
  pendingStatus: { member: Member; status: LifecycleAction } | null
  statusSaving: boolean
  /** User id of the signed-in viewer, used to disable self-management. */
  currentUserId: string | null
  /** Role ids this viewer may assign. Owner is included only for an owner. */
  assignableRoleIds: ReadonlySet<string>
  onRoleChange: (member: Member, roleId: string) => void
  onRequestStatus: (member: Member, status: LifecycleAction) => void
  onCancelStatus: () => void
  onConfirmStatus: () => void
  /** True if viewer has permission to manage members. */
  canManageMembers?: boolean
  departments?: readonly { id: string; name: string }[]
  onDepartmentChange?: (member: Member, departmentId: string | null) => void
}

const STATUS_LABELS: Record<MembershipStatus, string> = {
  active: 'Active',
  suspended: 'Suspended',
  removed: 'Removed',
}

const LIFECYCLE_ACTIONS: readonly {
  status: LifecycleAction
  label: string
  describe: (name: string) => string
}[] = [
  {
    status: 'active',
    label: 'Activate',
    describe: (name) => `Restore ${name} to active membership.`,
  },
  {
    status: 'suspended',
    label: 'Suspend',
    describe: (name) => `Suspend ${name}. They lose access immediately and can be reactivated.`,
  },
  {
    status: 'removed',
    label: 'Remove',
    describe: (name) =>
      `Remove ${name} from the organization. Their account is kept and their access can be restored later.`,
  },
]

/**
 * The lifecycle button to offer for a membership in a given state.
 *
 * Removal is a status change rather than a deletion, so a removed member keeps
 * their row and their original join date and can be reactivated. Only `removed`
 * is treated as destructive and therefore confirmed.
 */
function availableActions(status: MembershipStatus): LifecycleAction[] {
  switch (status) {
    case 'active':
      return ['suspended', 'removed']
    case 'suspended':
      return ['active', 'removed']
    case 'removed':
      return ['active']
  }
}

const ACTION_LABELS: Record<LifecycleAction, string> = {
  active: 'Activate',
  suspended: 'Suspend',
  removed: 'Remove',
}

/**
 * Editorial data table for organization members.
 *
 * Every `<td>` carries a `data-label` so the same markup collapses into a stacked
 * list below the 760px breakpoint, which is the convention the Documents, Search
 * and Audit Logs tables already use.
 *
 * Status is communicated by a labelled chip rather than by colour alone: each
 * chip states its own text and carries an `aria-label`, so the state survives a
 * monochrome display and a screen reader.
 */
export function MemberTable({
  members,
  roles,
  savingMemberId,
  pendingStatus,
  statusSaving,
  currentUserId,
  assignableRoleIds,
  canManageMembers = true,
  departments,
  onDepartmentChange,
  onRoleChange,
  onRequestStatus,
  onCancelStatus,
  onConfirmStatus,
}: MemberTableProps) {
  return (
    <table className="members-table" aria-label="Organization members">
      <thead>
        <tr>
          <th scope="col">Name</th>
          <th scope="col">Email</th>
          <th scope="col">Department</th>
          <th scope="col">Role</th>
          <th scope="col">Status</th>
          <th scope="col">Joined</th>
          <th scope="col">
            <span className="members-sr-only">Actions</span>
          </th>
        </tr>
      </thead>
      <tbody>
        {members.map((member) => {
          const name = memberDisplayName(member)
          const isSaving = savingMemberId === member.id
          const isSelf = rowIsSelf(member, currentUserId)
          const isPending =
            pendingStatus?.member.id === member.id && pendingStatus !== null
          const removed = member.membership_status === 'removed'

          return (
            <tr key={member.id}>
              <td className="members-cell-name" data-label="Name">
                <span className="members-cell-name-value">{name}</span>
                {isSelf && (
                  <span className="members-cell-note">This is you</span>
                )}
              </td>

              <td data-label="Email">
                <span className="members-cell-email">{member.email}</span>
                {!member.is_email_verified && (
                  <span className="members-cell-note">Email not verified</span>
                )}
              </td>

              <td data-label="Department">
                {canManageMembers && departments && departments.length > 0 && !removed ? (
                  <select
                    className="members-select"
                    value={member.department_id ?? ''}
                    disabled={isSaving}
                    onChange={(e) =>
                      onDepartmentChange?.(member, e.target.value ? e.target.value : null)
                    }
                    aria-label={`Department for ${name}`}
                    style={{
                      padding: '4px 8px',
                      fontSize: '0.8125rem',
                      borderRadius: '4px',
                      border: '1px solid var(--border-subtle, #d2c8be)',
                      background: 'var(--bg-surface, #fff)',
                      maxWidth: '160px',
                    }}
                  >
                    <option value="">Unassigned</option>
                    {departments.map((d) => (
                      <option key={d.id} value={d.id}>
                        {d.name}
                      </option>
                    ))}
                  </select>
                ) : (
                  <span
                    style={{
                      fontSize: '0.8125rem',
                      color: member.department_name
                        ? 'inherit'
                        : 'var(--text-secondary, #6b635b)',
                    }}
                  >
                    {member.department_name || 'Unassigned'}
                  </span>
                )}
              </td>

              <td data-label="Role">
                <MemberRoleSelect
                  member={member}
                  roles={roles}
                  assignableRoleIds={assignableRoleIds}
                  saving={isSaving}
                  isSelf={isSelf}
                  removed={removed}
                  canManageMembers={canManageMembers}
                  onChange={onRoleChange}
                />
              </td>

              <td data-label="Status">
                <StatusChip
                  status={member.membership_status}
                  label={STATUS_LABELS[member.membership_status]}
                  ariaLabel={`Membership status: ${STATUS_LABELS[member.membership_status]}`}
                />
              </td>

              <td data-label="Joined">{formatJoinedDate(member.joined_at)}</td>

              <td className="members-cell-action" data-label="Actions">
                {isPending && pendingStatus ? (
                  <div className="members-confirm" role="alert">
                    <p className="eyebrow">
                      {pendingStatus.status === 'removed'
                        ? 'Confirm removal'
                        : 'Confirm change'}
                    </p>
                    <p>
                      {
                        LIFECYCLE_ACTIONS.find(
                          (action) => action.status === pendingStatus.status,
                        )?.describe(name)
                      }
                    </p>
                    <div className="members-confirm-actions">
                      <button
                        type="button"
                        className={
                          pendingStatus.status === 'removed'
                            ? 'members-button-danger'
                            : 'members-button-primary'
                        }
                        onClick={onConfirmStatus}
                        disabled={statusSaving}
                      >
                        {statusSaving
                          ? 'Saving…'
                          : ACTION_LABELS[pendingStatus.status]}
                      </button>
                      <button
                        type="button"
                        className="members-button-secondary"
                        onClick={onCancelStatus}
                        disabled={statusSaving}
                      >
                        Cancel
                      </button>
                    </div>
                  </div>
                ) : !canManageMembers ? (
                  <div className="members-actions">
                    <span className="members-cell-note">View only</span>
                  </div>
                ) : (
                  <div className="members-actions">
                    {availableActions(member.membership_status).map((status) => (
                      <button
                        type="button"
                        key={status}
                        className={
                          status === 'removed'
                            ? 'members-action members-action-danger'
                            : 'members-action'
                        }
                        onClick={() => onRequestStatus(member, status)}
                        disabled={isSaving || isSelf}
                        aria-label={`${ACTION_LABELS[status]} ${name}`}
                      >
                        {ACTION_LABELS[status]}
                      </button>
                    ))}
                  </div>
                )}
              </td>
            </tr>
          )
        })}
      </tbody>
    </table>
  )
}