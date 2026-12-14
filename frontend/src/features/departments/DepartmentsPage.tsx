import { useCallback, useEffect, useMemo, useState, type FormEvent } from 'react'
import {
  Building2,
  Users,
  CheckCircle2,
  FolderPlus,
  Plus,
  RefreshCw,
  LogOut,
  Power,
  X,
  UserPlus,
  Trash2,
  Star,
} from 'lucide-react'
import { StatusChip } from '../../components/ui/StatusChip'
import {
  getOrganizations,
  getRole,
  resolveActiveOrganization,
  type OrganizationMembershipSummary,
} from '../roles-permissions/rolesPermissionsApi'
import {
  getMembers,
  memberDisplayName as orgMemberDisplayName,
  isSelf as rowIsSelf,
  type Member,
} from '../members/membersApi'
import { getCurrentUser } from '../../app/auth/authApi'
import { useToast } from '../../components/ui/useToast'
import {
  PageContainer,
  PageHeader,
  KnowledgeFilterBar,
  DataTable,
  type ColumnDef,
  Badge,
  Avatar,
  Button,
  SearchInput,
  Select,
  SegmentedControl,
  ActionMenu,
  Drawer,
  Modal,
  FormField,
  Input,
  Textarea,
  ConfirmationDialog,
  Alert,
  Pagination,
} from '../../components/ui'
import {
  addDepartmentMember,
  createDepartment,
  departmentMemberMutationErrorMessage,
  departmentMemberRemoveErrorMessage,
  departmentMutationErrorMessage,
  getDepartmentMembers,
  getDepartments,
  leaveDepartment,
  memberDisplayName as deptMemberDisplayName,
  removeDepartmentMember,
  setPrimaryDepartmentMember,
  updateDepartment,
  updateDepartmentStatus,
  type Department,
  type DepartmentMember,
  type DepartmentStatus,
} from '../../app/departments/departmentsApi'

type DepartmentsRenderState =
  | { kind: 'loading' }
  | { kind: 'forbidden'; message: string | null }
  | { kind: 'no_organization' }
  | { kind: 'not_found' }
  | { kind: 'error' }
  | { kind: 'success' }

interface LoadedData {
  organization: OrganizationMembershipSummary
  departments: Department[]
  members: Member[]
  currentUserId: string | null
  canManage: boolean
}

const NAME_MAX_LENGTH = 255
const DESCRIPTION_MAX_LENGTH = 2000

function validateName(name: string): string | null {
  const trimmed = name.trim()
  if (trimmed.length === 0) {
    return 'Department name is required.'
  }
  if (trimmed.length > NAME_MAX_LENGTH) {
    return `Department name cannot exceed ${NAME_MAX_LENGTH} characters.`
  }
  return null
}

function validateDescription(description: string): string | null {
  if (description.trim().length > DESCRIPTION_MAX_LENGTH) {
    return `Description cannot exceed ${DESCRIPTION_MAX_LENGTH} characters.`
  }
  return null
}

export function DepartmentsPage() {
  const toast = useToast()
  const [state, setState] = useState<DepartmentsRenderState>({ kind: 'loading' })
  const [data, setData] = useState<LoadedData | null>(null)
  const [isRefreshing, setIsRefreshing] = useState(false)

  // Filters
  const [searchQuery, setSearchQuery] = useState('')
  const [statusFilter, setStatusFilter] = useState<'all' | 'active' | 'inactive'>('all')

  // Departments Pagination
  const [deptPage, setDeptPage] = useState(1)
  const [deptPageSize, setDeptPageSize] = useState(10)

  // Create Department Drawer (replaces previous Modal)
  const [createDrawerOpen, setCreateDrawerOpen] = useState(false)
  const [createName, setCreateName] = useState('')
  const [createDescription, setCreateDescription] = useState('')
  const [createSubmitted, setCreateSubmitted] = useState(false)
  const [creatingSubmitting, setCreatingSubmitting] = useState(false)

  // Edit form modal
  const [editingDept, setEditingDept] = useState<Department | null>(null)
  const [editName, setEditName] = useState('')
  const [editDescription, setEditDescription] = useState('')
  const [editSubmitted, setEditSubmitted] = useState(false)
  const [editSubmitting, setEditSubmitting] = useState(false)

  // Status transition confirmation
  const [pendingStatusDept, setPendingStatusDept] = useState<Department | null>(null)
  const [statusSubmitting, setStatusSubmitting] = useState(false)

  // Leave secondary department confirmation
  const [pendingLeaveDept, setPendingLeaveDept] = useState<Department | null>(null)
  const [leaveSubmitting, setLeaveSubmitting] = useState(false)

  // Members Drawer
  const [membersDrawerDept, setMembersDrawerDept] = useState<Department | null>(null)
  const [drawerMembers, setDrawerMembers] = useState<DepartmentMember[]>([])
  const [drawerLoading, setDrawerLoading] = useState(false)
  const [drawerError, setDrawerError] = useState<string | null>(null)
  const [selectedAddMemberId, setSelectedAddMemberId] = useState('')
  const [addingMember, setAddingMember] = useState(false)
  const [pendingRemoveMember, setPendingRemoveMember] = useState<DepartmentMember | null>(null)
  const [removingMembershipId, setRemovingMembershipId] = useState<string | null>(null)
  const [settingPrimaryMembershipId, setSettingPrimaryMembershipId] = useState<string | null>(null)

  // Department Roster Pagination in Drawer
  const [rosterPage, setRosterPage] = useState(1)
  const rosterPageSize = 10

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

      // Pre-aggregated member_count is returned directly in list endpoint -> NO N+1 call!
      const [departmentsResult, roleResult, membersResult, currentUserResult] = await Promise.all([
        getDepartments(organization.id),
        getRole(organization.id, organization.role_id),
        getMembers(organization.id),
        getCurrentUser(),
      ])

      if (departmentsResult.kind === 'forbidden') {
        setState({ kind: 'forbidden', message: departmentsResult.message })
        return
      }

      if (departmentsResult.kind === 'not_found') {
        setState({ kind: 'not_found' })
        return
      }

      if (departmentsResult.kind !== 'success') {
        setState({ kind: 'error' })
        return
      }

      const rolePermissions =
        roleResult.kind === 'success' ? roleResult.role.permissions : null

      const canManage =
        rolePermissions !== null
          ? rolePermissions.some((p) => p.name === 'departments.manage')
          : organization.role_is_system &&
            (organization.role_name === 'owner' || organization.role_name === 'admin')

      setData({
        organization,
        departments: departmentsResult.departments,
        members: membersResult.kind === 'success' ? membersResult.members : [],
        currentUserId: currentUserResult.kind === 'success' ? currentUserResult.user.id : null,
        canManage,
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

  // Reset page when filters change
  useEffect(() => {
    setDeptPage(1)
  }, [searchQuery, statusFilter])

  // Viewer memberships
  const viewerMember = useMemo(() => {
    if (!data || !data.currentUserId) return null
    return data.members.find((m) => rowIsSelf(m, data.currentUserId)) ?? null
  }, [data])

  const viewerAssignments = useMemo(() => {
    return viewerMember?.departments ?? []
  }, [viewerMember])

  const viewerDeptMap = useMemo(() => {
    const map = new Map<string, { is_primary: boolean }>()
    for (const a of viewerAssignments) {
      map.set(a.id, { is_primary: a.is_primary })
    }
    return map
  }, [viewerAssignments])

  const primaryAssignment = useMemo(() => {
    return viewerAssignments.find((a) => a.is_primary) ?? null
  }, [viewerAssignments])

  const secondaryAssignments = useMemo(() => {
    return viewerAssignments.filter((a) => !a.is_primary)
  }, [viewerAssignments])

  // KPI Metrics Calculation
  const metrics = useMemo(() => {
    if (!data) {
      return {
        total: 0,
        active: 0,
        inactive: 0,
        totalMemberships: 0,
        myDepartments: 0,
        primaryName: 'Unassigned',
        secondaryCount: 0,
      }
    }

    const total = data.departments.length
    const active = data.departments.filter((d) => d.status === 'active').length
    const inactive = data.departments.filter((d) => d.status === 'inactive').length
    const totalMemberships = data.departments.reduce(
      (sum, d) => sum + (d.member_count ?? 0),
      0,
    )
    const myDepartments = viewerAssignments.length
    const primaryName = primaryAssignment ? primaryAssignment.name : 'Unassigned'
    const secondaryCount = secondaryAssignments.length

    return {
      total,
      active,
      inactive,
      totalMemberships,
      myDepartments,
      primaryName,
      secondaryCount,
    }
  }, [data, viewerAssignments, primaryAssignment, secondaryAssignments])

  // Filtered department list
  const visibleDepartments = useMemo(() => {
    if (!data) return []

    let list = data.departments

    // Status filter
    if (statusFilter !== 'all') {
      list = list.filter((d) => d.status === statusFilter)
    }

    // Search query
    const q = searchQuery.trim().toLowerCase()
    if (q.length > 0) {
      list = list.filter(
        (d) =>
          d.name.toLowerCase().includes(q) ||
          (d.description && d.description.toLowerCase().includes(q)),
      )
    }

    return list
  }, [data, searchQuery, statusFilter])

  // Paginated departments slice
  const totalDepts = visibleDepartments.length
  const deptTotalPages = Math.max(1, Math.ceil(totalDepts / deptPageSize))
  const paginatedDepartments = useMemo(() => {
    const start = (deptPage - 1) * deptPageSize
    return visibleDepartments.slice(start, start + deptPageSize)
  }, [visibleDepartments, deptPage, deptPageSize])

  // Paginated roster slice for members drawer
  const rosterTotalPages = Math.max(1, Math.ceil(drawerMembers.length / rosterPageSize))
  const paginatedRoster = useMemo(() => {
    const start = (rosterPage - 1) * rosterPageSize
    return drawerMembers.slice(start, start + rosterPageSize)
  }, [drawerMembers, rosterPage])

  // Drawer loader
  const loadDrawerMembers = useCallback(
    async (dept: Department) => {
      if (!organizationId) return
      setDrawerLoading(true)
      setDrawerError(null)
      try {
        const result = await getDepartmentMembers(organizationId, dept.id)
        if (result.kind === 'success') {
          setDrawerMembers(result.members)
        } else {
          setDrawerMembers([])
          setDrawerError(
            result.kind === 'forbidden'
              ? (result.message ?? 'Access denied to department members.')
              : 'Department members could not be loaded.',
          )
        }
      } catch {
        setDrawerMembers([])
        setDrawerError('Department members could not be loaded.')
      } finally {
        setDrawerLoading(false)
      }
    },
    [organizationId],
  )

  const openMembersDrawer = (dept: Department) => {
    setMembersDrawerDept(dept)
    setSelectedAddMemberId('')
    setRosterPage(1)
    void loadDrawerMembers(dept)
  }

  const openEditModal = (dept: Department) => {
    setEditingDept(dept)
    setEditName(dept.name)
    setEditDescription(dept.description ?? '')
    setEditSubmitted(false)
  }

  // Handle Create Department
  async function handleCreate(e: FormEvent) {
    e.preventDefault()
    setCreateSubmitted(true)
    const nameErr = validateName(createName)
    const descErr = validateDescription(createDescription)
    if (nameErr || descErr || !organizationId) return

    setCreatingSubmitting(true)
    try {
      const result = await createDepartment(organizationId, {
        name: createName.trim(),
        description: createDescription.trim() || null,
      })

      const failure = departmentMutationErrorMessage(result)
      if (failure !== null) {
        toast.error(failure)
        return
      }

      if (result.kind === 'success') {
        toast.success(result.message)
        setCreateDrawerOpen(false)
        setCreateName('')
        setCreateDescription('')
        setCreateSubmitted(false)
        void loadData(true)
      }
    } finally {
      setCreatingSubmitting(false)
    }
  }

  // Handle Edit Department
  async function handleEdit(e: FormEvent) {
    e.preventDefault()
    setEditSubmitted(true)
    const nameErr = validateName(editName)
    const descErr = validateDescription(editDescription)
    if (nameErr || descErr || !organizationId || !editingDept) return

    setEditSubmitting(true)
    try {
      const result = await updateDepartment(organizationId, editingDept.id, {
        name: editName.trim(),
        description: editDescription.trim() || null,
      })

      const failure = departmentMutationErrorMessage(result)
      if (failure !== null) {
        toast.error(failure)
        return
      }

      if (result.kind === 'success') {
        toast.success(result.message)
        setEditingDept(null)
        void loadData(true)
      }
    } finally {
      setEditSubmitting(false)
    }
  }

  // Handle Toggle Department Status (Deactivate / Reactivate)
  async function handleConfirmStatusToggle() {
    if (!organizationId || !pendingStatusDept) return
    setStatusSubmitting(true)
    const nextStatus: DepartmentStatus =
      pendingStatusDept.status === 'active' ? 'inactive' : 'active'

    try {
      const result = await updateDepartmentStatus(
        organizationId,
        pendingStatusDept.id,
        nextStatus,
      )

      const failure = departmentMutationErrorMessage(result)
      if (failure !== null) {
        toast.error(failure)
        return
      }

      if (result.kind === 'success') {
        toast.success(result.message)
        setPendingStatusDept(null)
        void loadData(true)
      }
    } finally {
      setStatusSubmitting(false)
    }
  }

  // Handle Leave Secondary Department
  async function handleConfirmLeave() {
    if (!organizationId || !pendingLeaveDept) return
    setLeaveSubmitting(true)
    try {
      const result = await leaveDepartment(organizationId, pendingLeaveDept.id)
      const failure = departmentMutationErrorMessage(result)

      if (failure !== null) {
        toast.error(failure)
        return
      }

      if (result.kind === 'success') {
        toast.success(result.message)
        setPendingLeaveDept(null)
        void loadData(true)
      }
    } finally {
      setLeaveSubmitting(false)
    }
  }

  // Drawer action: Add Member
  async function handleAddDrawerMember() {
    if (!organizationId || !membersDrawerDept || !selectedAddMemberId) return
    setAddingMember(true)
    try {
      const result = await addDepartmentMember(
        organizationId,
        membersDrawerDept.id,
        selectedAddMemberId,
      )

      const failure = departmentMemberMutationErrorMessage(result)
      if (failure !== null) {
        toast.error(failure)
        return
      }

      if (result.kind === 'success') {
        toast.success(result.message)
        setSelectedAddMemberId('')
        void loadDrawerMembers(membersDrawerDept)
        void loadData(true)
      }
    } finally {
      setAddingMember(false)
    }
  }

  // Drawer action: Set Primary
  async function handleSetPrimary(member: DepartmentMember) {
    if (!organizationId || !membersDrawerDept) return
    setSettingPrimaryMembershipId(member.membership_id)
    try {
      const result = await setPrimaryDepartmentMember(
        organizationId,
        membersDrawerDept.id,
        member.membership_id,
      )

      const failure = departmentMemberMutationErrorMessage(result)
      if (failure !== null) {
        toast.error(failure)
        return
      }

      if (result.kind === 'success') {
        toast.success(result.message)
        void loadDrawerMembers(membersDrawerDept)
        void loadData(true)
      }
    } finally {
      setSettingPrimaryMembershipId(null)
    }
  }

  // Drawer action: Remove Member
  async function handleConfirmRemoveMember() {
    if (!organizationId || !membersDrawerDept || !pendingRemoveMember) return
    setRemovingMembershipId(pendingRemoveMember.membership_id)
    try {
      const result = await removeDepartmentMember(
        organizationId,
        membersDrawerDept.id,
        pendingRemoveMember.membership_id,
      )

      const failure = departmentMemberRemoveErrorMessage(result)
      if (failure !== null) {
        toast.error(failure)
        return
      }

      if (result.kind === 'success') {
        toast.success('Member removed from department.')
        setPendingRemoveMember(null)
        void loadDrawerMembers(membersDrawerDept)
        void loadData(true)
      }
    } finally {
      setRemovingMembershipId(null)
    }
  }

  // Available unassigned members for the drawer add dropdown
  const availableOrgMembers = useMemo(() => {
    if (!data) return []
    const existingIds = new Set(drawerMembers.map((m) => m.membership_id))
    return data.members.filter(
      (m) => m.membership_status === 'active' && !existingIds.has(m.id),
    )
  }, [data, drawerMembers])

  // Table Columns
  const columns = useMemo<ColumnDef<Department>[]>(() => {
    return [
      {
        key: 'department',
        header: 'Department',
        cell: (dept) => (
          <div style={{ display: 'flex', alignItems: 'flex-start', gap: 'var(--space-3)' }}>
            <div
              style={{
                display: 'flex',
                alignItems: 'center',
                justifyContent: 'center',
                width: '2.25rem',
                height: '2.25rem',
                borderRadius: 'var(--radius-card)',
                backgroundColor: 'color-mix(in srgb, var(--color-brand) 10%, var(--color-surface))',
                color: 'var(--color-brand)',
                flexShrink: 0,
                marginTop: '0.125rem',
              }}
            >
              <Building2 size={18} />
            </div>
            <div style={{ display: 'flex', flexDirection: 'column', gap: '0.125rem' }}>
              <span style={{ fontWeight: 600, color: 'var(--color-ink)' }}>{dept.name}</span>
              {dept.description ? (
                <span
                  style={{
                    color: 'var(--color-muted)',
                    fontSize: 'var(--font-size-metadata)',
                    maxWidth: '30rem',
                    lineHeight: 1.4,
                  }}
                >
                  {dept.description}
                </span>
              ) : (
                <span
                  style={{
                    color: 'var(--color-muted)',
                    fontSize: 'var(--font-size-metadata)',
                    fontStyle: 'italic',
                  }}
                >
                  No description provided
                </span>
              )}
            </div>
          </div>
        ),
      },
      {
        key: 'status',
        header: 'Status',
        cell: (dept) => <StatusChip status={dept.status} />,
      },
      {
        key: 'members',
        header: 'Members',
        cell: (dept) => (
          <Badge tone="neutral" variant="subtle">
            {dept.member_count ?? 0} {dept.member_count === 1 ? 'member' : 'members'}
          </Badge>
        ),
      },
      {
        key: 'assignment',
        header: 'My Assignment',
        cell: (dept) => {
          const assignment = viewerDeptMap.get(dept.id)
          if (!assignment) {
            return <span style={{ color: 'var(--color-muted)' }}>—</span>
          }
          if (assignment.is_primary) {
            return (
              <Badge tone="brand" variant="subtle" size="sm" title="Primary Department">
                ★ Primary
              </Badge>
            )
          }
          return (
            <Badge tone="neutral" variant="outline" size="sm" title="Secondary Department">
              Secondary
            </Badge>
          )
        },
      },
    ]
  }, [viewerDeptMap])

  // Row Actions
  const renderRowActions = useCallback(
    (dept: Department) => {
      if (data?.canManage) {
        const items: {
          id: string
          label: string
          onClick: () => void
          danger?: boolean
        }[] = [
          {
            id: 'view-members',
            label: 'View Members',
            onClick: () => openMembersDrawer(dept),
          },
          {
            id: 'edit-dept',
            label: 'Edit Details',
            onClick: () => openEditModal(dept),
          },
        ]

        if (dept.status === 'active') {
          items.push({
            id: 'deactivate',
            label: 'Deactivate Department',
            onClick: () => setPendingStatusDept(dept),
            danger: true,
          })
        } else {
          items.push({
            id: 'activate',
            label: 'Reactivate Department',
            onClick: () => setPendingStatusDept(dept),
          })
        }

        return <ActionMenu items={items} ariaLabel={`Actions for ${dept.name}`} />
      }

      // Regular member actions: Leave button for secondary department
      const assignment = viewerDeptMap.get(dept.id)
      if (assignment) {
        if (!assignment.is_primary) {
          return (
            <Button
              variant="outline"
              size="sm"
              iconLeft={<LogOut size={13} />}
              onClick={() => setPendingLeaveDept(dept)}
            >
              Leave
            </Button>
          )
        }
        return (
          <span
            title="Primary department cannot be left directly"
            style={{
              color: 'var(--color-muted)',
              fontSize: 'var(--font-size-metadata)',
              fontStyle: 'italic',
            }}
          >
            Primary (locked)
          </span>
        )
      }

      return null
    },
    [data?.canManage, viewerDeptMap],
  )

  const hasActiveFilters = searchQuery.trim() !== '' || statusFilter !== 'all'

  const clearFilters = () => {
    setSearchQuery('')
    setStatusFilter('all')
  }

  const createNameError = createSubmitted ? validateName(createName) : null
  const createDescError = createSubmitted ? validateDescription(createDescription) : null
  const editNameError = editSubmitted ? validateName(editName) : null
  const editDescError = editSubmitted ? validateDescription(editDescription) : null

  return (
    <PageContainer>
      <PageHeader
        title="Departments"
        eyebrow="Organization"
        description="Organizational units for grouping members, routing document approvals, and securing department collections."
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
            {data?.canManage && (
              <Button
                variant="primary"
                size="md"
                iconLeft={<Plus size={16} />}
                onClick={() => {
                  setCreateName('')
                  setCreateDescription('')
                  setCreateSubmitted(false)
                  setCreateDrawerOpen(true)
                }}
              >
                New Department
              </Button>
            )}
          </div>
        }
      />

      {state.kind === 'loading' && (
        <div style={{ padding: 'var(--space-8) 0' }}>
          <p className="departments-state" role="status" aria-live="polite">
            Loading departments…
          </p>
        </div>
      )}

      {state.kind === 'forbidden' && (
        <Alert tone="error" style={{ marginBottom: 'var(--space-6)' }}>
          <p style={{ fontWeight: 600, margin: '0 0 var(--space-1)' }}>Not permitted</p>
          <p style={{ margin: 0 }}>
            {state.message ??
              'Your membership does not carry the departments.view permission, so the department list is not available to you.'}
          </p>
        </Alert>
      )}

      {state.kind === 'no_organization' && (
        <Alert tone="warning" style={{ marginBottom: 'var(--space-6)' }}>
          <p style={{ fontWeight: 600, margin: '0 0 var(--space-1)' }}>No organization</p>
          <p style={{ margin: 0 }}>
            Your account is not an active member of any organization, so there are no departments to display.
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
          <p style={{ fontWeight: 600, margin: '0 0 var(--space-1)' }}>Unable to load departments</p>
          <p style={{ margin: 0 }}>
            Departments could not be loaded. Return shortly or refresh if the issue continues.
          </p>
        </Alert>
      )}

      {state.kind === 'success' && data && (
        <>
          {/* Scoped KPI Stat Card Strip */}
          <div className="departments-kpi-grid">
            {data.canManage ? (
              <>
                <button
                  type="button"
                  className={`departments-kpi-card ${statusFilter === 'all' ? 'is-active' : ''}`}
                  onClick={() => setStatusFilter('all')}
                  title="View all departments"
                >
                  <div className="departments-kpi-head">
                    <span className="departments-kpi-label">Total Departments</span>
                    <Building2 size={16} style={{ color: 'var(--color-brand)' }} />
                  </div>
                  <span className="departments-kpi-val" style={{ color: 'var(--color-brand)' }}>
                    {metrics.total}
                  </span>
                  <span className="departments-kpi-sub">All organization units</span>
                </button>

                <button
                  type="button"
                  className={`departments-kpi-card ${statusFilter === 'active' ? 'is-active' : ''}`}
                  onClick={() => setStatusFilter(statusFilter === 'active' ? 'all' : 'active')}
                  title="Filter by Active departments"
                >
                  <div className="departments-kpi-head">
                    <span className="departments-kpi-label">Active</span>
                    <CheckCircle2 size={16} style={{ color: 'var(--color-success)' }} />
                  </div>
                  <span className="departments-kpi-val" style={{ color: 'var(--color-success)' }}>
                    {metrics.active}
                  </span>
                  <span className="departments-kpi-sub">Operational departments</span>
                </button>

                <button
                  type="button"
                  className={`departments-kpi-card ${statusFilter === 'inactive' ? 'is-active' : ''}`}
                  onClick={() => setStatusFilter(statusFilter === 'inactive' ? 'all' : 'inactive')}
                  title="Filter by Inactive departments"
                >
                  <div className="departments-kpi-head">
                    <span className="departments-kpi-label">Inactive</span>
                    <Power size={16} style={{ color: 'var(--color-muted)' }} />
                  </div>
                  <span className="departments-kpi-val" style={{ color: 'var(--color-muted)' }}>
                    {metrics.inactive}
                  </span>
                  <span className="departments-kpi-sub">Deactivated units</span>
                </button>

                <div className="departments-kpi-card">
                  <div className="departments-kpi-head">
                    <span className="departments-kpi-label">Total Memberships</span>
                    <Users size={16} style={{ color: 'var(--color-clay)' }} />
                  </div>
                  <span className="departments-kpi-val" style={{ color: 'var(--color-clay)' }}>
                    {metrics.totalMemberships}
                  </span>
                  <span className="departments-kpi-sub">Sum of department assignments</span>
                </div>
              </>
            ) : (
              <>
                <div className="departments-kpi-card">
                  <div className="departments-kpi-head">
                    <span className="departments-kpi-label">My Departments</span>
                    <Building2 size={16} style={{ color: 'var(--color-brand)' }} />
                  </div>
                  <span className="departments-kpi-val" style={{ color: 'var(--color-brand)' }}>
                    {metrics.myDepartments}
                  </span>
                  <span className="departments-kpi-sub">Units you belong to</span>
                </div>

                <div className="departments-kpi-card">
                  <div className="departments-kpi-head">
                    <span className="departments-kpi-label">Primary Department</span>
                    <Star size={16} style={{ color: 'var(--color-brand-strong)' }} />
                  </div>
                  <span
                    className="departments-kpi-val"
                    style={{
                      color: 'var(--color-brand-strong)',
                      fontSize: '1.25rem',
                      lineHeight: '1.4',
                      overflow: 'hidden',
                      textOverflow: 'ellipsis',
                      whiteSpace: 'nowrap',
                      maxWidth: '100%',
                    }}
                    title={metrics.primaryName}
                  >
                    {metrics.primaryName}
                  </span>
                  <span className="departments-kpi-sub">Default routing & context</span>
                </div>

                <div className="departments-kpi-card">
                  <div className="departments-kpi-head">
                    <span className="departments-kpi-label">Secondary Departments</span>
                    <FolderPlus size={16} style={{ color: 'var(--color-sage)' }} />
                  </div>
                  <span className="departments-kpi-val" style={{ color: 'var(--color-sage)' }}>
                    {metrics.secondaryCount}
                  </span>
                  <span className="departments-kpi-sub">Collaborative memberships</span>
                </div>
              </>
            )}
          </div>

          {/* Filter Toolbar */}
          <KnowledgeFilterBar
            search={
              <SearchInput
                placeholder="Search departments by name or description…"
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.target.value)}
                onClear={() => setSearchQuery('')}
              />
            }
            statusFilter={
              data.canManage ? (
                <SegmentedControl
                  value={statusFilter}
                  onChange={(val) => setStatusFilter(val as any)}
                  options={[
                    { value: 'all', label: 'All' },
                    { value: 'active', label: 'Active' },
                    { value: 'inactive', label: 'Inactive' },
                  ]}
                />
              ) : undefined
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
                Showing {visibleDepartments.length} of {data.departments.length}{' '}
                {data.departments.length === 1 ? 'department' : 'departments'}
              </span>
            }
          />

          {/* Departments Data Table */}
          <DataTable<Department>
            columns={columns}
            data={paginatedDepartments}
            keyExtractor={(d) => d.id}
            rowActions={renderRowActions}
            emptyTitle={hasActiveFilters ? 'No matching departments' : 'No departments configured'}
            emptyDescription={
              hasActiveFilters
                ? 'Try adjusting your search criteria or clearing active filters.'
                : 'Create your organization’s first department to begin grouping members.'
            }
          />

          {/* Departments Table Pagination */}
          {totalDepts > 0 && (
            <Pagination
              currentPage={deptPage}
              totalPages={deptTotalPages}
              totalItems={totalDepts}
              pageSize={deptPageSize}
              pageSizeOptions={[10, 20, 50]}
              onPageChange={setDeptPage}
              onPageSizeChange={(newSize) => {
                setDeptPageSize(newSize)
                setDeptPage(1)
              }}
            />
          )}

          <p className="departments-footnote" style={{ marginTop: 'var(--space-4)' }}>
            Department permissions restrict collection and document access across the platform. You are viewing as{' '}
            <strong style={{ color: 'var(--color-ink)' }}>{data.organization.role_name}</strong> in {data.organization.name}.
          </p>

          {/* Create Department Drawer (Replaced Modal) */}
          {data.canManage && (
            <Drawer
              isOpen={createDrawerOpen}
              onClose={() => setCreateDrawerOpen(false)}
              title="Create Department"
              subtitle={`Add a new organizational unit to ${data.organization.name}`}
              width="30rem"
              footer={
                <div style={{ display: 'flex', justifyContent: 'flex-end', gap: 'var(--space-3)', width: '100%' }}>
                  <Button variant="ghost" onClick={() => setCreateDrawerOpen(false)} disabled={creatingSubmitting}>
                    Cancel
                  </Button>
                  <Button
                    variant="primary"
                    disabled={creatingSubmitting || createName.trim().length === 0}
                    onClick={handleCreate}
                  >
                    {creatingSubmitting ? 'Creating…' : 'Create Department'}
                  </Button>
                </div>
              }
            >
              <form onSubmit={handleCreate} style={{ display: 'flex', flexDirection: 'column', gap: 'var(--space-4)' }}>
                <FormField
                  label="Department Name"
                  htmlFor="create-dept-name"
                  required
                  error={createNameError ?? undefined}
                  hint={`Maximum ${NAME_MAX_LENGTH} characters.`}
                >
                  <Input
                    id="create-dept-name"
                    value={createName}
                    onChange={(e) => setCreateName(e.target.value)}
                    placeholder="e.g. Engineering, Finance, Research"
                    maxLength={NAME_MAX_LENGTH}
                    disabled={creatingSubmitting}
                    autoFocus
                  />
                </FormField>

                <FormField
                  label="Description (Optional)"
                  htmlFor="create-dept-desc"
                  error={createDescError ?? undefined}
                  hint="Summarize this department’s operational scope or focus."
                >
                  <Textarea
                    id="create-dept-desc"
                    value={createDescription}
                    onChange={(e) => setCreateDescription(e.target.value)}
                    placeholder="e.g. Software engineering, cloud infrastructure, and product systems."
                    maxLength={DESCRIPTION_MAX_LENGTH}
                    rows={4}
                    disabled={creatingSubmitting}
                  />
                </FormField>

                <div
                  style={{
                    padding: 'var(--space-3)',
                    borderRadius: 'var(--radius-card)',
                    backgroundColor: 'color-mix(in srgb, var(--color-brand) 6%, var(--color-surface))',
                    border: '1px solid color-mix(in srgb, var(--color-brand) 20%, transparent)',
                    fontSize: 'var(--font-size-metadata)',
                    color: 'var(--color-text)',
                    lineHeight: 1.5,
                  }}
                >
                  💡 <strong>Creator auto-assignment:</strong> You will automatically be assigned as a member of this department upon creation (primary if you have no current department, or secondary).
                </div>
              </form>
            </Drawer>
          )}

          {/* Edit Department Modal */}
          <Modal
            isOpen={editingDept !== null}
            onClose={() => setEditingDept(null)}
            title="Edit Department"
            subtitle={editingDept ? `Update details for ${editingDept.name}` : undefined}
            variant="dialog"
            footer={
              <div style={{ display: 'flex', justifyContent: 'flex-end', gap: 'var(--space-3)' }}>
                <Button variant="ghost" onClick={() => setEditingDept(null)}>
                  Cancel
                </Button>
                <Button
                  variant="primary"
                  disabled={editSubmitting || editName.trim().length === 0}
                  onClick={handleEdit}
                >
                  {editSubmitting ? 'Saving…' : 'Save Changes'}
                </Button>
              </div>
            }
          >
            {editingDept && (
              <form onSubmit={handleEdit} style={{ display: 'flex', flexDirection: 'column', gap: 'var(--space-4)' }}>
                <FormField
                  label="Department Name"
                  htmlFor="edit-dept-name"
                  required
                  error={editNameError ?? undefined}
                >
                  <Input
                    id="edit-dept-name"
                    value={editName}
                    onChange={(e) => setEditName(e.target.value)}
                    maxLength={NAME_MAX_LENGTH}
                    disabled={editSubmitting}
                  />
                </FormField>

                <FormField
                  label="Description (Optional)"
                  htmlFor="edit-dept-desc"
                  error={editDescError ?? undefined}
                >
                  <Textarea
                    id="edit-dept-desc"
                    value={editDescription}
                    onChange={(e) => setEditDescription(e.target.value)}
                    maxLength={DESCRIPTION_MAX_LENGTH}
                    rows={3}
                    disabled={editSubmitting}
                  />
                </FormField>
              </form>
            )}
          </Modal>

          {/* Status Toggle Confirmation Dialog */}
          <ConfirmationDialog
            isOpen={pendingStatusDept !== null}
            onClose={() => setPendingStatusDept(null)}
            onConfirm={handleConfirmStatusToggle}
            isLoading={statusSubmitting}
            title={
              pendingStatusDept?.status === 'active'
                ? 'Deactivate Department'
                : 'Reactivate Department'
            }
            message={
              pendingStatusDept?.status === 'active'
                ? `Deactivating ${pendingStatusDept.name} prevents creating new collections under this department. Existing memberships and collections remain intact.`
                : `Reactivating ${pendingStatusDept?.name} restores normal operation and allows new collection assignments.`
            }
            confirmLabel={
              pendingStatusDept?.status === 'active'
                ? 'Deactivate'
                : 'Reactivate'
            }
            variant={pendingStatusDept?.status === 'active' ? 'danger' : 'primary'}
          />

          {/* Leave Secondary Department Confirmation Dialog */}
          <ConfirmationDialog
            isOpen={pendingLeaveDept !== null}
            onClose={() => setPendingLeaveDept(null)}
            onConfirm={handleConfirmLeave}
            isLoading={leaveSubmitting}
            title={`Leave ${pendingLeaveDept?.name ?? 'Department'}`}
            message={
              pendingLeaveDept
                ? `Are you sure you want to leave ${pendingLeaveDept.name}? You will lose access to its exclusive collections and documents.`
                : ''
            }
            confirmLabel="Leave Department"
            variant="warning"
          />

          {/* Department Members Drawer */}
          <Drawer
            isOpen={membersDrawerDept !== null}
            onClose={() => setMembersDrawerDept(null)}
            title={membersDrawerDept ? `${membersDrawerDept.name} Members` : 'Department Members'}
            subtitle="Manage memberships and primary assignment"
            width="32rem"
          >
            {membersDrawerDept && (
              <div style={{ display: 'flex', flexDirection: 'column', gap: 'var(--space-5)' }}>
                {drawerError && <Alert tone="error">{drawerError}</Alert>}

                {/* Add Member Section (Managers only) */}
                {data.canManage && (
                  <div
                    style={{
                      display: 'flex',
                      flexDirection: 'column',
                      gap: 'var(--space-3)',
                      padding: 'var(--space-4)',
                      borderRadius: 'var(--radius-card)',
                      backgroundColor: 'var(--color-surface)',
                      border: '1px solid var(--color-border)',
                    }}
                  >
                    <span style={{ fontWeight: 600, fontSize: 'var(--font-size-body)', color: 'var(--color-ink)' }}>
                      Add Member to Department
                    </span>
                    <div style={{ display: 'flex', gap: 'var(--space-2)' }}>
                      <div style={{ flex: 1 }}>
                        <Select
                          value={selectedAddMemberId}
                          onChange={(e) => setSelectedAddMemberId(e.target.value)}
                          options={[
                            { value: '', label: 'Select a colleague…' },
                            ...availableOrgMembers.map((m) => ({
                              value: m.id,
                              label: `${orgMemberDisplayName(m)} (${m.role_name})`,
                            })),
                          ]}
                          disabled={addingMember || availableOrgMembers.length === 0}
                        />
                      </div>
                      <Button
                        variant="primary"
                        iconLeft={<UserPlus size={15} />}
                        disabled={addingMember || !selectedAddMemberId}
                        onClick={handleAddDrawerMember}
                      >
                        {addingMember ? 'Adding…' : 'Add'}
                      </Button>
                    </div>
                  </div>
                )}

                {/* Members List */}
                <div style={{ display: 'flex', flexDirection: 'column', gap: 'var(--space-3)' }}>
                  <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                    <span style={{ fontWeight: 600, fontSize: 'var(--font-size-metadata)', color: 'var(--color-muted)', textTransform: 'uppercase', letterSpacing: '0.05em' }}>
                      Members ({drawerMembers.length})
                    </span>
                  </div>

                  {drawerLoading ? (
                    <p style={{ color: 'var(--color-muted)', margin: 'var(--space-4) 0' }}>
                      Loading members…
                    </p>
                  ) : drawerMembers.length === 0 ? (
                    <div style={{ padding: 'var(--space-4) 0', color: 'var(--color-muted)', fontStyle: 'italic' }}>
                      No members currently assigned to this department.
                    </div>
                  ) : (
                    <>
                      <div style={{ display: 'flex', flexDirection: 'column', gap: 'var(--space-2)' }}>
                        {paginatedRoster.map((member) => {
                          const name = deptMemberDisplayName(member)
                          const isSelf = member.user_id === data.currentUserId

                          return (
                            <div
                              key={member.membership_id}
                              style={{
                                display: 'flex',
                                alignItems: 'center',
                                justifyContent: 'space-between',
                                padding: 'var(--space-3) var(--space-4)',
                                borderRadius: 'var(--radius-card)',
                                backgroundColor: 'var(--color-surface)',
                                border: '1px solid var(--color-border)',
                                gap: 'var(--space-3)',
                              }}
                            >
                              <div style={{ display: 'flex', alignItems: 'center', gap: 'var(--space-3)', minWidth: 0 }}>
                                <Avatar name={name} size="sm" />
                                <div style={{ display: 'flex', flexDirection: 'column', gap: '0.125rem', minWidth: 0 }}>
                                  <div style={{ display: 'flex', alignItems: 'center', gap: 'var(--space-2)', flexWrap: 'wrap' }}>
                                    <span style={{ fontWeight: 600, color: 'var(--color-ink)', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                                      {name}
                                    </span>
                                    {isSelf && (
                                      <Badge variant="outline" size="sm">
                                        You
                                      </Badge>
                                    )}
                                    {member.is_primary ? (
                                      <Badge tone="brand" variant="subtle" size="sm">
                                        Primary
                                      </Badge>
                                    ) : (
                                      <Badge tone="neutral" variant="outline" size="sm">
                                        Secondary
                                      </Badge>
                                    )}
                                  </div>
                                  {member.email ? (
                                    <span style={{ color: 'var(--color-muted)', fontSize: 'var(--font-size-metadata)', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                                      {member.email}
                                    </span>
                                  ) : (
                                    <span style={{ color: 'var(--color-muted)', fontSize: 'var(--font-size-metadata)', fontStyle: 'italic' }}>
                                      Directory Colleague
                                    </span>
                                  )}
                                </div>
                              </div>

                              {data.canManage && (
                                <div style={{ display: 'flex', alignItems: 'center', gap: 'var(--space-2)', flexShrink: 0 }}>
                                  {!member.is_primary && (
                                    <Button
                                      variant="ghost"
                                      size="sm"
                                      disabled={settingPrimaryMembershipId === member.membership_id}
                                      onClick={() => handleSetPrimary(member)}
                                      title="Set as this member's primary department"
                                    >
                                      {settingPrimaryMembershipId === member.membership_id ? 'Setting…' : 'Set Primary'}
                                    </Button>
                                  )}
                                  <Button
                                    variant="ghost"
                                    size="sm"
                                    disabled={removingMembershipId === member.membership_id}
                                    onClick={() => setPendingRemoveMember(member)}
                                    aria-label={`Remove ${name} from department`}
                                    style={{ color: 'var(--color-critical)' }}
                                  >
                                    <Trash2 size={14} />
                                  </Button>
                                </div>
                              )}
                            </div>
                          )
                        })}
                      </div>

                      {/* Roster Pagination if > 10 members */}
                      {drawerMembers.length > rosterPageSize && (
                        <div style={{ marginTop: 'var(--space-2)' }}>
                          <Pagination
                            currentPage={rosterPage}
                            totalPages={rosterTotalPages}
                            totalItems={drawerMembers.length}
                            pageSize={rosterPageSize}
                            onPageChange={setRosterPage}
                          />
                        </div>
                      )}
                    </>
                  )}
                </div>
              </div>
            )}
          </Drawer>

          {/* Remove Member from Department Confirmation */}
          <ConfirmationDialog
            isOpen={pendingRemoveMember !== null}
            onClose={() => setPendingRemoveMember(null)}
            onConfirm={handleConfirmRemoveMember}
            isLoading={removingMembershipId !== null}
            title="Remove Member from Department"
            message={
              pendingRemoveMember && membersDrawerDept
                ? `Remove ${deptMemberDisplayName(pendingRemoveMember)} from ${membersDrawerDept.name}? They will lose access to department-exclusive collections.`
                : ''
            }
            confirmLabel="Remove Member"
            variant="danger"
          />
        </>
      )}
    </PageContainer>
  )
}

export default DepartmentsPage
