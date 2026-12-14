import { useCallback, useEffect, useMemo, useState } from 'react'
import {
  Users,
  UserCheck,
  UserX,
  UserMinus,
  Building2,
  ShieldCheck,
  UserPlus,
  RefreshCw,
  X,
} from 'lucide-react'
import { getCurrentUser } from '../../app/auth/authApi'
import { getDepartments, type Department } from '../../app/departments/departmentsApi'
import { InviteMemberPanel } from './components/InviteMemberPanel'
import { useToast } from '../../components/ui/useToast'
import {
  PageContainer,
  PageHeader,
  SectionHeader,
  KnowledgeFilterBar,
  DataTable,
  type ColumnDef,
  Badge,
  Avatar,
  StatusChip,
  Button,
  SearchInput,
  Select,
  SegmentedControl,
  ActionMenu,
  Drawer,
  Modal,
  FormField,
  ConfirmationDialog,
  Alert,
  Pagination,
} from '../../components/ui'
import {
  createInvitation,
  filterMembers,
  formatJoinedDate,
  getInvitations,
  getMembers,
  getOrganizations,
  getRoles,
  isSelf as rowIsSelf,
  memberDisplayName,
  resolveActiveOrganization,
  invitationMutationErrorMessage,
  memberMutationErrorMessage,
  revokeInvitation,
  updateMemberDepartment,
  updateMemberRole,
  updateMemberStatus,
  type Invitation,
  type InvitationMutationResult,
  type Member,
  type MembershipStatus,
  type OrganizationMembershipSummary,
  type RoleSummary,
} from './membersApi'

type MembersRenderState =
  | { kind: 'loading' }
  | { kind: 'forbidden'; message: string | null }
  | { kind: 'no_organization' }
  | { kind: 'not_found' }
  | { kind: 'error' }
  | { kind: 'success' }

interface LoadedData {
  organization: OrganizationMembershipSummary
  members: Member[]
  roles: RoleSummary[]
  departments: Department[]
  invitations: Invitation[]
  currentUserId: string | null
  canManageMembers: boolean
}

type PendingStatus = { member: Member; status: 'active' | 'suspended' | 'removed' } | null

const OWNER_ROLE_NAME = 'owner'

export function MembersPage() {
  const toast = useToast()
  const [state, setState] = useState<MembersRenderState>({ kind: 'loading' })
  const [data, setData] = useState<LoadedData | null>(null)

  // Filters
  const [query, setQuery] = useState('')
  const [statusFilter, setStatusFilter] = useState<'all' | 'active' | 'suspended' | 'removed'>('all')
  const [departmentFilter, setDepartmentFilter] = useState<string>('all')

  // Members Pagination
  const [membersPage, setMembersPage] = useState(1)
  const [membersPageSize, setMembersPageSize] = useState(10)

  // Invitations Pagination
  const [invitationsPage, setInvitationsPage] = useState(1)
  const [invitationsPageSize, setInvitationsPageSize] = useState(10)

  // Modals & Drawers
  const [isInviteDrawerOpen, setIsInviteDrawerOpen] = useState(false)
  const [roleModalMember, setRoleModalMember] = useState<Member | null>(null)
  const [selectedRoleId, setSelectedRoleId] = useState('')
  const [deptModalMember, setDeptModalMember] = useState<Member | null>(null)
  const [selectedDeptId, setSelectedDeptId] = useState('')
  const [pendingStatus, setPendingStatus] = useState<PendingStatus>(null)
  const [pendingRevokeInvitation, setPendingRevokeInvitation] = useState<Invitation | null>(null)

  // Progress states
  const [saving, setSaving] = useState(false)
  const [statusSaving, setStatusSaving] = useState(false)
  const [inviting, setInviting] = useState(false)
  const [invitationResult, setInvitationResult] = useState<InvitationMutationResult | null>(null)
  const [revokingInvitationId, setRevokingInvitationId] = useState<string | null>(null)
  const [isRefreshing, setIsRefreshing] = useState(false)

  const organizationId = data?.organization.id ?? null

  const loadData = useCallback(async (isRefresh = false) => {
    if (isRefresh) {
      setIsRefreshing(true)
    } else {
      setState({ kind: 'loading' })
    }

    try {
      const organizationsResult = await getOrganizations()

      if (organizationsResult.kind !== 'success') {
        setState({ kind: 'error' })
        return
      }

      const organization = resolveActiveOrganization(organizationsResult.organizations)

      if (!organization) {
        setState({ kind: 'no_organization' })
        return
      }

      const [membersResult, rolesResult, invitationsResult, currentUserResult, departmentsResult] =
        await Promise.all([
          getMembers(organization.id),
          getRoles(organization.id),
          getInvitations(organization.id),
          getCurrentUser(),
          getDepartments(organization.id),
        ])

      if (membersResult.kind === 'forbidden') {
        setState({ kind: 'forbidden', message: membersResult.message })
        return
      }

      if (membersResult.kind === 'not_found') {
        setState({ kind: 'not_found' })
        return
      }

      if (membersResult.kind !== 'success') {
        setState({ kind: 'error' })
        return
      }

      const canManageMembers =
        organization.permissions && organization.permissions.length > 0
          ? organization.permissions.includes('members.manage')
          : organization.role_is_system
            ? organization.role_name === 'owner' || organization.role_name === 'admin'
            : invitationsResult.kind === 'success'

      setData({
        organization,
        members: membersResult.members,
        roles: rolesResult.kind === 'success' ? rolesResult.roles : [],
        departments: departmentsResult.kind === 'success' ? departmentsResult.departments : [],
        invitations: invitationsResult.kind === 'success' ? invitationsResult.invitations : [],
        currentUserId: currentUserResult.kind === 'success' ? currentUserResult.user.id : null,
        canManageMembers,
      })
      setState({ kind: 'success' })
    } catch {
      setState({ kind: 'error' })
    } finally {
      if (isRefresh) {
        setIsRefreshing(false)
      }
    }
  }, [])

  useEffect(() => {
    void loadData(false)
  }, [loadData])

  // Reset members page when filters change
  useEffect(() => {
    setMembersPage(1)
  }, [query, statusFilter, departmentFilter])

  const viewerIsOwner = useMemo(() => {
    if (!data) return false
    return (
      data.organization.role_is_system &&
      data.organization.role_name === OWNER_ROLE_NAME
    )
  }, [data])

  const assignableRoleIds = useMemo<ReadonlySet<string>>(() => {
    if (!data) return new Set<string>()
    const assignable = new Set<string>()
    for (const role of data.roles) {
      if (!viewerIsOwner && role.name === OWNER_ROLE_NAME) {
        continue
      }
      assignable.add(role.id)
    }
    return assignable
  }, [data, viewerIsOwner])

  const viewerMember = useMemo(() => {
    if (!data || !data.currentUserId) return null
    return data.members.find((m) => rowIsSelf(m, data.currentUserId)) ?? null
  }, [data])

  const viewerDepartments = useMemo(() => {
    return viewerMember?.departments ?? []
  }, [viewerMember])

  // Filtered members list
  const visibleMembers = useMemo(() => {
    if (!data) return []

    let list = data.members

    // Status filter
    if (statusFilter !== 'all') {
      list = list.filter((m) => m.membership_status === statusFilter)
    }

    // Department filter
    if (departmentFilter !== 'all') {
      if (departmentFilter === 'unassigned') {
        list = list.filter(
          (m) => (!m.departments || m.departments.length === 0) && !m.department_id,
        )
      } else {
        list = list.filter(
          (m) =>
            m.departments?.some((d) => d.id === departmentFilter) ||
            m.department_id === departmentFilter,
        )
      }
    }

    // Search query filter
    return filterMembers(list, query)
  }, [data, query, statusFilter, departmentFilter])

  // Paginated members slice
  const totalMembers = visibleMembers.length
  const membersTotalPages = Math.max(1, Math.ceil(totalMembers / membersPageSize))
  const paginatedMembers = useMemo(() => {
    const start = (membersPage - 1) * membersPageSize
    return visibleMembers.slice(start, start + membersPageSize)
  }, [visibleMembers, membersPage, membersPageSize])

  // Paginated invitations slice
  const totalInvitations = data?.invitations.length ?? 0
  const invitationsTotalPages = Math.max(1, Math.ceil(totalInvitations / invitationsPageSize))
  const paginatedInvitations = useMemo(() => {
    if (!data) return []
    const start = (invitationsPage - 1) * invitationsPageSize
    return data.invitations.slice(start, start + invitationsPageSize)
  }, [data, invitationsPage, invitationsPageSize])

  // Replace one member in place from a mutation response
  const applyMember = useCallback((updated: Member) => {
    setData((current) => {
      if (!current) return current
      return {
        ...current,
        members: current.members.map((member) =>
          member.id === updated.id ? updated : member,
        ),
      }
    })
  }, [])

  async function handleSaveRole() {
    if (!organizationId || !roleModalMember || !selectedRoleId) return
    setSaving(true)
    try {
      const result = await updateMemberRole(organizationId, roleModalMember.id, selectedRoleId)
      const failure = memberMutationErrorMessage(result)

      if (failure !== null) {
        toast.error(failure)
        return
      }

      if (result.kind === 'success') {
        applyMember(result.member)
        toast.success(result.message)
        setRoleModalMember(null)
      }
    } finally {
      setSaving(false)
    }
  }

  async function handleSaveDepartment() {
    if (!organizationId || !deptModalMember) return
    setSaving(true)
    try {
      const deptIdToApply = selectedDeptId.trim() === '' ? null : selectedDeptId
      const result = await updateMemberDepartment(organizationId, deptModalMember.id, deptIdToApply)
      const failure = memberMutationErrorMessage(result)

      if (failure !== null) {
        toast.error(failure)
        return
      }

      if (result.kind === 'success') {
        applyMember(result.member)
        toast.success(result.message)
        setDeptModalMember(null)
      }
    } finally {
      setSaving(false)
    }
  }

  async function handleConfirmStatus() {
    if (!organizationId || !pendingStatus) return
    setStatusSaving(true)
    try {
      const result = await updateMemberStatus(
        organizationId,
        pendingStatus.member.id,
        pendingStatus.status as MembershipStatus,
      )
      const failure = memberMutationErrorMessage(result)

      if (failure !== null) {
        toast.error(failure)
        return
      }

      if (result.kind === 'success') {
        applyMember(result.member)
        toast.success(result.message)
        setPendingStatus(null)
      }
    } finally {
      setStatusSaving(false)
    }
  }

  async function handleInvite(input: { email: string; role_id: string; department_id?: string | null }) {
    if (!organizationId) return
    setInviting(true)
    try {
      const result = await createInvitation(organizationId, input)
      setInvitationResult(result)
      const failure = invitationMutationErrorMessage(result)

      if (failure !== null) {
        toast.error(failure)
        return
      }

      if (result.kind === 'success') {
        toast.success(result.message)
        setData((current) =>
          current
            ? { ...current, invitations: [result.invitation, ...current.invitations] }
            : current,
        )
        // Close the drawer upon successful invitation
        setIsInviteDrawerOpen(false)
        setInvitationResult(null)
      }
    } finally {
      setInviting(false)
    }
  }

  async function handleConfirmRevoke() {
    if (!organizationId || !pendingRevokeInvitation) return
    setRevokingInvitationId(pendingRevokeInvitation.id)
    try {
      const result = await revokeInvitation(organizationId, pendingRevokeInvitation.id)
      const failure = invitationMutationErrorMessage(result)

      if (failure !== null) {
        toast.error(failure)
        return
      }

      if (result.kind === 'success') {
        toast.success(result.message)
        setData((current) =>
          current
            ? {
                ...current,
                invitations: current.invitations.map((inv) =>
                  inv.id === result.invitation.id ? result.invitation : inv,
                ),
              }
            : current,
        )
        setPendingRevokeInvitation(null)
      }
    } finally {
      setRevokingInvitationId(null)
    }
  }

  // KPI Metrics Calculation
  const metrics = useMemo(() => {
    if (!data) {
      return {
        total: 0,
        active: 0,
        suspended: 0,
        removed: 0,
        myDepartments: 0,
        leadership: 0,
      }
    }

    const total = data.members.length
    const active = data.members.filter((m) => m.membership_status === 'active').length
    const suspended = data.members.filter((m) => m.membership_status === 'suspended').length
    const removed = data.members.filter((m) => m.membership_status === 'removed').length
    const myDepartments = viewerDepartments.length
    const leadership = data.members.filter(
      (m) =>
        m.membership_status === 'active' &&
        (m.role_name === 'owner' || m.role_name === 'admin'),
    ).length

    return { total, active, suspended, removed, myDepartments, leadership }
  }, [data, viewerDepartments])

  // Members Table Columns
  const columns = useMemo<ColumnDef<Member>[]>(() => {
    return [
      {
        key: 'member',
        header: 'Member',
        cell: (member) => {
          const name = memberDisplayName(member)
          const isSelf = rowIsSelf(member, data?.currentUserId ?? null)
          return (
            <div style={{ display: 'flex', alignItems: 'center', gap: 'var(--space-3)' }}>
              <Avatar name={name} size="md" />
              <div style={{ display: 'flex', flexDirection: 'column', gap: '0.125rem' }}>
                <div style={{ display: 'flex', alignItems: 'center', gap: 'var(--space-2)' }}>
                  <span style={{ fontWeight: 600, color: 'var(--color-ink)' }}>{name}</span>
                  {isSelf && (
                    <Badge variant="outline" size="sm">
                      You
                    </Badge>
                  )}
                </div>
                {member.email ? (
                  <span style={{ color: 'var(--color-muted)', fontSize: 'var(--font-size-metadata)' }}>
                    {member.email}
                  </span>
                ) : (
                  <span style={{ color: 'var(--color-muted)', fontSize: 'var(--font-size-metadata)', fontStyle: 'italic' }}>
                    Directory Colleague
                  </span>
                )}
              </div>
            </div>
          )
        },
      },
      {
        key: 'departments',
        header: 'Departments',
        cell: (member) => {
          const assignments = member.departments ?? []
          if (assignments.length > 0) {
            return (
              <div style={{ display: 'flex', flexWrap: 'wrap', gap: 'var(--space-1)' }}>
                {assignments.map((assignment) => (
                  <Badge
                    key={assignment.id}
                    tone={assignment.is_primary ? 'brand' : 'neutral'}
                    variant={assignment.is_primary ? 'subtle' : 'outline'}
                    size="sm"
                    title={assignment.is_primary ? 'Primary Department' : 'Secondary Department'}
                  >
                    {assignment.is_primary ? `★ ${assignment.name}` : assignment.name}
                  </Badge>
                ))}
              </div>
            )
          }

          if (member.department_name) {
            return (
              <Badge tone="brand" variant="subtle" size="sm" title="Primary Department">
                ★ {member.department_name}
              </Badge>
            )
          }

          return <span style={{ color: 'var(--color-muted)' }}>—</span>
        },
      },
      {
        key: 'role',
        header: 'Role',
        cell: (member) => (
          <Badge variant="outline" size="sm">
            {member.role_name}
          </Badge>
        ),
      },
      {
        key: 'status',
        header: 'Status',
        cell: (member) => <StatusChip status={member.membership_status} />,
      },
      {
        key: 'joined',
        header: 'Joined',
        cell: (member) => (
          <span style={{ color: 'var(--color-muted)', fontSize: 'var(--font-size-metadata)', whiteSpace: 'nowrap' }}>
            {formatJoinedDate(member.joined_at)}
          </span>
        ),
      },
    ]
  }, [data?.currentUserId])

  // Members Row Actions (Management only)
  const renderRowActions = useCallback(
    (member: Member) => {
      if (!data?.canManageMembers) return null

      const isSelf = rowIsSelf(member, data.currentUserId)
      const isRemoved = member.membership_status === 'removed'
      const isSuspended = member.membership_status === 'suspended'
      const isActive = member.membership_status === 'active'

      const items = []

      if (!isRemoved) {
        items.push({
          id: 'change-role',
          label: 'Change Role',
          onClick: () => {
            setRoleModalMember(member)
            setSelectedRoleId(member.role_id)
          },
          disabled: isSelf || !assignableRoleIds.has(member.role_id),
        })

        items.push({
          id: 'assign-department',
          label: 'Assign Department',
          onClick: () => {
            setDeptModalMember(member)
            setSelectedDeptId(member.department_id ?? '')
          },
        })
      }

      if (isActive && !isSelf) {
        items.push({
          id: 'suspend-member',
          label: 'Suspend Member',
          onClick: () => setPendingStatus({ member, status: 'suspended' }),
          danger: true,
        })
        items.push({
          id: 'remove-member',
          label: 'Remove Member',
          onClick: () => setPendingStatus({ member, status: 'removed' }),
          danger: true,
        })
      } else if (isSuspended && !isSelf) {
        items.push({
          id: 'activate-member',
          label: 'Activate Member',
          onClick: () => setPendingStatus({ member, status: 'active' }),
        })
        items.push({
          id: 'remove-member',
          label: 'Remove Member',
          onClick: () => setPendingStatus({ member, status: 'removed' }),
          danger: true,
        })
      } else if (isRemoved && !isSelf) {
        items.push({
          id: 'restore-access',
          label: 'Restore Access',
          onClick: () => setPendingStatus({ member, status: 'active' }),
        })
      }

      if (items.length === 0) return null

      return <ActionMenu items={items} ariaLabel={`Actions for ${memberDisplayName(member)}`} />
    },
    [data, assignableRoleIds],
  )

  // Invitations Table Columns
  const invitationColumns = useMemo<ColumnDef<Invitation>[]>(() => {
    return [
      {
        key: 'email',
        header: 'Invitee',
        cell: (invitation) => (
          <div style={{ display: 'flex', alignItems: 'center', gap: 'var(--space-2)' }}>
            <Avatar name={invitation.email} size="sm" />
            <span style={{ fontWeight: 600, color: 'var(--color-ink)' }}>{invitation.email}</span>
          </div>
        ),
      },
      {
        key: 'role',
        header: 'Role',
        cell: (invitation) => (
          <Badge variant="outline" size="sm">
            {invitation.role_name}
          </Badge>
        ),
      },
      {
        key: 'department',
        header: 'Department',
        cell: (invitation) => {
          if (invitation.department_name) {
            return (
              <Badge tone="neutral" variant="subtle" size="sm">
                {invitation.department_name}
              </Badge>
            )
          }
          return <span style={{ color: 'var(--color-muted)' }}>—</span>
        },
      },
      {
        key: 'status',
        header: 'Status',
        cell: (invitation) => {
          switch (invitation.state) {
            case 'pending':
              return <Badge tone="warning" variant="subtle" size="sm">Pending</Badge>
            case 'accepted':
              return <Badge tone="success" variant="subtle" size="sm">Accepted</Badge>
            case 'expired':
              return <Badge tone="neutral" variant="outline" size="sm">Expired</Badge>
            case 'revoked':
              return <Badge tone="critical" variant="subtle" size="sm">Revoked</Badge>
            default:
              return <Badge tone="neutral" size="sm">{invitation.state}</Badge>
          }
        },
      },
      {
        key: 'invited_by',
        header: 'Invited By',
        cell: (invitation) => (
          invitation.invited_by_email ? (
            <span style={{ color: 'var(--color-muted)', fontSize: 'var(--font-size-metadata)' }}>
              {invitation.invited_by_email}
            </span>
          ) : (
            <span style={{ color: 'var(--color-muted)' }}>—</span>
          )
        ),
      },
      {
        key: 'created_at',
        header: 'Sent',
        cell: (invitation) => (
          <span style={{ color: 'var(--color-muted)', fontSize: 'var(--font-size-metadata)', whiteSpace: 'nowrap' }}>
            {formatJoinedDate(invitation.created_at)}
          </span>
        ),
      },
      {
        key: 'expires_at',
        header: 'Expires',
        cell: (invitation) => (
          <span style={{ color: 'var(--color-muted)', fontSize: 'var(--font-size-metadata)', whiteSpace: 'nowrap' }}>
            {formatJoinedDate(invitation.expires_at)}
          </span>
        ),
      },
    ]
  }, [])

  // Invitations Row Actions
  const renderInvitationActions = useCallback(
    (invitation: Invitation) => {
      if (!data?.canManageMembers || invitation.state !== 'pending') return null

      const items = [
        {
          id: 'revoke-invitation',
          label: 'Revoke Invitation',
          onClick: () => setPendingRevokeInvitation(invitation),
          danger: true,
        },
      ]

      return <ActionMenu items={items} ariaLabel={`Actions for invitation to ${invitation.email}`} />
    },
    [data?.canManageMembers],
  )

  const hasActiveFilters = query.trim() !== '' || statusFilter !== 'all' || departmentFilter !== 'all'

  const clearFilters = () => {
    setQuery('')
    setStatusFilter('all')
    setDepartmentFilter('all')
  }

  return (
    <PageContainer>
      <PageHeader
        title="Members"
        eyebrow="Organization"
        description={`People with access to ${data?.organization.name ?? 'this organization'}, along with their department assignments and roles.`}
        actions={
          <div style={{ display: 'flex', alignItems: 'center', gap: 'var(--space-2)' }}>
            <Button
              variant="outline"
              size="md"
              iconLeft={<RefreshCw size={15} className={isRefreshing ? 'animate-spin' : ''} />}
              onClick={() => void loadData(true)}
              disabled={isRefreshing}
            >
              Refresh
            </Button>
            {data?.canManageMembers && (
              <Button
                variant="primary"
                size="md"
                iconLeft={<UserPlus size={16} />}
                onClick={() => setIsInviteDrawerOpen(true)}
              >
                Invite Member
              </Button>
            )}
          </div>
        }
      />

      {state.kind === 'loading' && (
        <div style={{ padding: 'var(--space-8) 0' }}>
          <p className="members-state" role="status" aria-live="polite">
            Loading members…
          </p>
        </div>
      )}

      {state.kind === 'forbidden' && (
        <Alert tone="error" style={{ marginBottom: 'var(--space-6)' }}>
          <p style={{ fontWeight: 600, margin: '0 0 var(--space-1)' }}>Not permitted</p>
          <p style={{ margin: 0 }}>
            {state.message ??
              'Your membership does not carry the members.view permission, so the member list is not available to you.'}
          </p>
        </Alert>
      )}

      {state.kind === 'no_organization' && (
        <Alert tone="warning" style={{ marginBottom: 'var(--space-6)' }}>
          <p style={{ fontWeight: 600, margin: '0 0 var(--space-1)' }}>No organization</p>
          <p style={{ margin: 0 }}>
            Your account is not an active member of any organization, so there are no members to display.
          </p>
        </Alert>
      )}

      {state.kind === 'not_found' && (
        <Alert tone="error" style={{ marginBottom: 'var(--space-6)' }}>
          <p style={{ fontWeight: 600, margin: '0 0 var(--space-1)' }}>Organization unavailable</p>
          <p style={{ margin: 0 }}>
            That organization could not be found. Please check your organization settings or return shortly.
          </p>
        </Alert>
      )}

      {state.kind === 'error' && (
        <Alert tone="error" style={{ marginBottom: 'var(--space-6)' }}>
          <p style={{ fontWeight: 600, margin: '0 0 var(--space-1)' }}>Unable to load members</p>
          <p style={{ margin: 0 }}>
            Members could not be loaded. Return shortly or refresh if the issue continues.
          </p>
        </Alert>
      )}

      {state.kind === 'success' && data && (
        <>
          {/* Scoped KPI Stat Card Strip */}
          <div className="members-kpi-grid">
            {data.canManageMembers ? (
              <>
                <button
                  type="button"
                  className={`members-kpi-card ${statusFilter === 'all' ? 'is-active' : ''}`}
                  onClick={() => setStatusFilter('all')}
                  title="View all members"
                >
                  <div className="members-kpi-head">
                    <span className="members-kpi-label">Total Members</span>
                    <Users size={16} style={{ color: 'var(--color-brand)' }} />
                  </div>
                  <span className="members-kpi-val" style={{ color: 'var(--color-brand)' }}>
                    {metrics.total}
                  </span>
                  <span className="members-kpi-sub">All registered accounts</span>
                </button>

                <button
                  type="button"
                  className={`members-kpi-card ${statusFilter === 'active' ? 'is-active' : ''}`}
                  onClick={() => setStatusFilter(statusFilter === 'active' ? 'all' : 'active')}
                  title="Filter by Active members"
                >
                  <div className="members-kpi-head">
                    <span className="members-kpi-label">Active</span>
                    <UserCheck size={16} style={{ color: 'var(--color-success)' }} />
                  </div>
                  <span className="members-kpi-val" style={{ color: 'var(--color-success)' }}>
                    {metrics.active}
                  </span>
                  <span className="members-kpi-sub">Active platform access</span>
                </button>

                <button
                  type="button"
                  className={`members-kpi-card ${statusFilter === 'suspended' ? 'is-active' : ''}`}
                  onClick={() => setStatusFilter(statusFilter === 'suspended' ? 'all' : 'suspended')}
                  title="Filter by Suspended members"
                >
                  <div className="members-kpi-head">
                    <span className="members-kpi-label">Suspended</span>
                    <UserX size={16} style={{ color: 'var(--color-clay)' }} />
                  </div>
                  <span className="members-kpi-val" style={{ color: 'var(--color-clay)' }}>
                    {metrics.suspended}
                  </span>
                  <span className="members-kpi-sub">Temporarily deactivated</span>
                </button>

                <button
                  type="button"
                  className={`members-kpi-card ${statusFilter === 'removed' ? 'is-active' : ''}`}
                  onClick={() => setStatusFilter(statusFilter === 'removed' ? 'all' : 'removed')}
                  title="Filter by Removed members"
                >
                  <div className="members-kpi-head">
                    <span className="members-kpi-label">Removed</span>
                    <UserMinus size={16} style={{ color: 'var(--color-critical)' }} />
                  </div>
                  <span className="members-kpi-val" style={{ color: 'var(--color-critical)' }}>
                    {metrics.removed}
                  </span>
                  <span className="members-kpi-sub">Archived records</span>
                </button>
              </>
            ) : (
              <>
                <div className="members-kpi-card">
                  <div className="members-kpi-head">
                    <span className="members-kpi-label">Colleagues in Directory</span>
                    <Users size={16} style={{ color: 'var(--color-brand)' }} />
                  </div>
                  <span className="members-kpi-val" style={{ color: 'var(--color-brand)' }}>
                    {metrics.total}
                  </span>
                  <span className="members-kpi-sub">Shared department colleagues & leadership</span>
                </div>

                <div className="members-kpi-card">
                  <div className="members-kpi-head">
                    <span className="members-kpi-label">My Departments</span>
                    <Building2 size={16} style={{ color: 'var(--color-sage)' }} />
                  </div>
                  <span className="members-kpi-val" style={{ color: 'var(--color-sage)' }}>
                    {metrics.myDepartments}
                  </span>
                  <span className="members-kpi-sub">Active department memberships</span>
                </div>

                <div className="members-kpi-card">
                  <div className="members-kpi-head">
                    <span className="members-kpi-label">Organization Leadership</span>
                    <ShieldCheck size={16} style={{ color: 'var(--color-brand-strong)' }} />
                  </div>
                  <span className="members-kpi-val" style={{ color: 'var(--color-brand-strong)' }}>
                    {metrics.leadership}
                  </span>
                  <span className="members-kpi-sub">Organization owners & administrators</span>
                </div>
              </>
            )}
          </div>

          {/* Filter Toolbar */}
          <KnowledgeFilterBar
            search={
              <SearchInput
                placeholder="Search by name, email, or role…"
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                onClear={() => setQuery('')}
              />
            }
            statusFilter={
              data.canManageMembers ? (
                <SegmentedControl
                  value={statusFilter}
                  onChange={(val) => setStatusFilter(val as 'all' | 'active' | 'suspended' | 'removed')}
                  options={[
                    { value: 'all', label: 'All' },
                    { value: 'active', label: 'Active' },
                    { value: 'suspended', label: 'Suspended' },
                    { value: 'removed', label: 'Removed' },
                  ]}
                />
              ) : undefined
            }
            filter={
              <div style={{ display: 'flex', alignItems: 'center', gap: 'var(--space-2)' }}>
                <Select
                  value={departmentFilter}
                  onChange={(e) => setDepartmentFilter(e.target.value)}
                  options={[
                    { value: 'all', label: 'All Departments' },
                    { value: 'unassigned', label: 'Unassigned (No Department)' },
                    ...data.departments.map((dept) => ({
                      value: dept.id,
                      label: dept.name,
                    })),
                  ]}
                />
              </div>
            }
            actions={
              hasActiveFilters ? (
                <Button variant="ghost" size="sm" iconLeft={<X size={14} />} onClick={clearFilters}>
                  Clear filters
                </Button>
              ) : undefined
            }
            count={
              <span style={{ fontSize: 'var(--font-size-metadata)', color: 'var(--color-muted)' }}>
                Showing {visibleMembers.length} of {data.members.length} {data.members.length === 1 ? 'member' : 'members'}
              </span>
            }
          />

          {/* Members Data Table */}
          <DataTable<Member>
            columns={columns}
            data={paginatedMembers}
            keyExtractor={(m) => m.id}
            rowActions={data.canManageMembers ? renderRowActions : undefined}
            emptyTitle={hasActiveFilters ? 'No matching members found' : 'No members in directory'}
            emptyDescription={
              hasActiveFilters
                ? 'Try adjusting your search criteria or clearing active filters.'
                : 'Send an invitation to welcome your first team member.'
            }
          />

          {/* Members Table Pagination */}
          {totalMembers > 0 && (
            <Pagination
              currentPage={membersPage}
              totalPages={membersTotalPages}
              totalItems={totalMembers}
              pageSize={membersPageSize}
              pageSizeOptions={[10, 20, 50]}
              onPageChange={setMembersPage}
              onPageSizeChange={(newSize) => {
                setMembersPageSize(newSize)
                setMembersPage(1)
              }}
            />
          )}

          <p className="members-footnote" style={{ marginTop: 'var(--space-4)' }}>
            Viewing directory as <strong style={{ color: 'var(--color-ink)' }}>{data.organization.role_name}</strong> in {data.organization.name}. Role and status adjustments take effect on the member's next request.
          </p>

          {/* Dedicated Pending Invitations Section (Only for roles authorized with members.manage) */}
          {data.canManageMembers && (
            <div style={{ marginTop: 'var(--space-8)' }}>
              <SectionHeader
                eyebrow="Access & Onboarding"
                title="Pending Invitations"
                description="Outstanding and recent invitations issued for this organization."
                actions={
                  <Button
                    variant="outline"
                    size="sm"
                    iconLeft={<UserPlus size={14} />}
                    onClick={() => setIsInviteDrawerOpen(true)}
                  >
                    Invite Member
                  </Button>
                }
              />

              <DataTable<Invitation>
                columns={invitationColumns}
                data={paginatedInvitations}
                keyExtractor={(inv) => inv.id}
                rowActions={renderInvitationActions}
                emptyTitle="No invitations found"
                emptyDescription="No invitations have been issued yet. Send an invitation to welcome a new colleague."
              />

              {totalInvitations > 0 && (
                <Pagination
                  currentPage={invitationsPage}
                  totalPages={invitationsTotalPages}
                  totalItems={totalInvitations}
                  pageSize={invitationsPageSize}
                  pageSizeOptions={[10, 20, 50]}
                  onPageChange={setInvitationsPage}
                  onPageSizeChange={(newSize) => {
                    setInvitationsPageSize(newSize)
                    setInvitationsPage(1)
                  }}
                />
              )}
            </div>
          )}

          {/* Invite Member Drawer (Simplified: only creation) */}
          {data.canManageMembers && (
            <Drawer
              isOpen={isInviteDrawerOpen}
              onClose={() => setIsInviteDrawerOpen(false)}
              title="Invite Member"
              subtitle={`Send an invitation to join ${data.organization.name}`}
              width="30rem"
            >
              <InviteMemberPanel
                roles={data.roles.filter((r) => viewerIsOwner || r.name !== OWNER_ROLE_NAME)}
                departments={data.departments.filter((d) => d.status === 'active')}
                submitting={inviting}
                result={invitationResult}
                onSubmit={handleInvite}
                onCancel={() => setIsInviteDrawerOpen(false)}
              />
            </Drawer>
          )}

          {/* Change Role Modal */}
          <Modal
            isOpen={roleModalMember !== null}
            onClose={() => setRoleModalMember(null)}
            title="Change Member Role"
            subtitle={roleModalMember ? `Update role for ${memberDisplayName(roleModalMember)}` : undefined}
            variant="dialog"
            footer={
              <div style={{ display: 'flex', justifyContent: 'flex-end', gap: 'var(--space-3)' }}>
                <Button variant="ghost" onClick={() => setRoleModalMember(null)}>
                  Cancel
                </Button>
                <Button
                  variant="primary"
                  disabled={saving || !selectedRoleId || selectedRoleId === roleModalMember?.role_id}
                  onClick={handleSaveRole}
                >
                  {saving ? 'Saving…' : 'Save Role'}
                </Button>
              </div>
            }
          >
            {roleModalMember && (
              <div style={{ display: 'flex', flexDirection: 'column', gap: 'var(--space-4)' }}>
                <p style={{ margin: 0, color: 'var(--color-muted)', fontSize: 'var(--font-size-body)' }}>
                  Current role:{' '}
                  <Badge variant="outline" size="sm">
                    {roleModalMember.role_name}
                  </Badge>
                </p>
                <FormField label="Select New Role" htmlFor="role-select" required>
                  <Select
                    id="role-select"
                    value={selectedRoleId}
                    onChange={(e) => setSelectedRoleId(e.target.value)}
                    options={data.roles
                      .filter((role) => viewerIsOwner || role.name !== OWNER_ROLE_NAME)
                      .map((role) => ({
                        value: role.id,
                        label: `${role.name}${role.is_system ? '' : ' (custom)'}`,
                      }))}
                  />
                </FormField>
              </div>
            )}
          </Modal>

          {/* Assign Department Modal */}
          <Modal
            isOpen={deptModalMember !== null}
            onClose={() => setDeptModalMember(null)}
            title="Assign Primary Department"
            subtitle={deptModalMember ? `Set primary department for ${memberDisplayName(deptModalMember)}` : undefined}
            variant="dialog"
            footer={
              <div style={{ display: 'flex', justifyContent: 'flex-end', gap: 'var(--space-3)' }}>
                <Button variant="ghost" onClick={() => setDeptModalMember(null)}>
                  Cancel
                </Button>
                <Button
                  variant="primary"
                  disabled={saving || selectedDeptId === (deptModalMember?.department_id ?? '')}
                  onClick={handleSaveDepartment}
                >
                  {saving ? 'Saving…' : 'Save Department'}
                </Button>
              </div>
            }
          >
            {deptModalMember && (
              <div style={{ display: 'flex', flexDirection: 'column', gap: 'var(--space-4)' }}>
                <p style={{ margin: 0, color: 'var(--color-muted)', fontSize: 'var(--font-size-body)', lineHeight: 1.5 }}>
                  Setting the primary department establishes default department context and document ownership. Secondary department memberships can be managed in the Departments workspace.
                </p>
                <FormField label="Primary Department" htmlFor="dept-select">
                  <Select
                    id="dept-select"
                    value={selectedDeptId}
                    onChange={(e) => setSelectedDeptId(e.target.value)}
                    options={[
                      { value: '', label: 'None (Unassigned)' },
                      ...data.departments
                        .filter((dept) => dept.status === 'active')
                        .map((dept) => ({
                          value: dept.id,
                          label: dept.name,
                        })),
                    ]}
                  />
                </FormField>
              </div>
            )}
          </Modal>

          {/* Member Lifecycle Confirmation Dialog */}
          <ConfirmationDialog
            isOpen={pendingStatus !== null}
            onClose={() => setPendingStatus(null)}
            onConfirm={handleConfirmStatus}
            isLoading={statusSaving}
            title={
              pendingStatus?.status === 'suspended'
                ? 'Suspend Member'
                : pendingStatus?.status === 'removed'
                  ? 'Remove Member'
                  : 'Reactivate Member'
            }
            message={
              pendingStatus
                ? pendingStatus.status === 'suspended'
                  ? `Are you sure you want to suspend ${memberDisplayName(pendingStatus.member)}? They will immediately lose access to CleverCrest AI until reactivated.`
                  : pendingStatus.status === 'removed'
                    ? `Are you sure you want to remove ${memberDisplayName(pendingStatus.member)} from the organization? Their account record is retained and access can be restored later.`
                    : `Restore active access for ${memberDisplayName(pendingStatus.member)}?`
                : ''
            }
            confirmLabel={
              pendingStatus?.status === 'suspended'
                ? 'Suspend Member'
                : pendingStatus?.status === 'removed'
                  ? 'Remove Member'
                  : 'Reactivate'
            }
            variant={
              pendingStatus?.status === 'removed'
                ? 'danger'
                : pendingStatus?.status === 'suspended'
                  ? 'warning'
                  : 'primary'
            }
          />

          {/* Revoke Invitation Confirmation Dialog */}
          <ConfirmationDialog
            isOpen={pendingRevokeInvitation !== null}
            onClose={() => setPendingRevokeInvitation(null)}
            onConfirm={handleConfirmRevoke}
            isLoading={revokingInvitationId !== null}
            title="Revoke Invitation"
            message={
              pendingRevokeInvitation
                ? `Are you sure you want to revoke the invitation for ${pendingRevokeInvitation.email}? Their single-use link will be immediately invalidated and can no longer be used.`
                : ''
            }
            confirmLabel="Revoke Invitation"
            variant="danger"
          />
        </>
      )}
    </PageContainer>
  )
}

export default MembersPage
