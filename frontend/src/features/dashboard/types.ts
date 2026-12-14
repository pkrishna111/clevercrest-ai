export type WidgetLoadStatus = 'idle' | 'loading' | 'success' | 'error' | 'forbidden'

export interface WidgetSlice<T> {
  status: WidgetLoadStatus
  data: T | null
  errorMessage?: string
}

export function initialSlice<T>(enabled: boolean): WidgetSlice<T> {
  return enabled ? { status: 'loading', data: null } : { status: 'idle', data: null }
}

export interface DashboardPermissions {
  isOwner: boolean
  canViewOrg: boolean
  canManageOrg: boolean
  canAccessSettings: boolean
  canViewMembers: boolean
  canManageMembers: boolean
  canViewCollections: boolean
  canManageCollections: boolean
  canViewDocuments: boolean
  canUploadDocuments: boolean
  canManageDocuments: boolean
  canReviewDocuments: boolean
  canViewProcessing: boolean
  canViewAuditLogs: boolean
  canViewDepartments: boolean
  canViewAllDepartments: boolean
  canManageDepartments: boolean
}

export function resolveDashboardPermissions(
  permissions: readonly string[] | undefined,
  roleName: string | undefined,
  roleIsSystem: boolean | undefined,
): DashboardPermissions {
  const perms = new Set(permissions ?? [])
  const isOwner = Boolean(roleIsSystem && roleName === 'owner')
  const isAdmin = Boolean(roleIsSystem && roleName === 'admin')
  const canViewOrg = perms.has('organization.view')
  const canManageOrg = perms.has('organization.manage') || isOwner

  return {
    isOwner,
    canViewOrg,
    canManageOrg,
    canAccessSettings: canViewOrg && (canManageOrg || perms.has('settings.manage')),
    canViewMembers: perms.has('members.view'),
    canManageMembers: perms.has('members.manage') || isOwner,
    canViewCollections: perms.has('collections.view'),
    canManageCollections: perms.has('collections.manage') || perms.has('organization.manage'),
    canViewDocuments: perms.has('documents.view'),
    canUploadDocuments: perms.has('documents.upload') || perms.has('documents.manage'),
    canManageDocuments: perms.has('documents.manage') || perms.has('organization.manage'),
    canReviewDocuments:
      perms.has('documents.review') || perms.has('documents.approve') || perms.has('documents.manage'),
    canViewProcessing: perms.has('processing.view') || perms.has('processing.manage'),
    canViewAuditLogs: perms.has('audit_logs.view'),
    canViewDepartments: perms.has('departments.view'),
    canViewAllDepartments:
      isOwner || isAdmin || perms.has('organization.manage') || perms.has('members.manage'),
    canManageDepartments: perms.has('departments.manage') || isOwner,
  }
}

export function formatRelativeTime(isoString?: string | null): string {
  if (!isoString) return 'Recently'
  const parsed = new Date(isoString)
  if (Number.isNaN(parsed.getTime())) return isoString

  const diffMs = Date.now() - parsed.getTime()
  const diffMin = Math.floor(diffMs / 60000)
  if (diffMin < 1) return 'Just now'
  if (diffMin < 60) return `${diffMin}m ago`
  const diffHours = Math.floor(diffMin / 60)
  if (diffHours < 24) return `${diffHours}h ago`
  const diffDays = Math.floor(diffHours / 24)
  if (diffDays < 7) return `${diffDays}d ago`
  return parsed.toLocaleDateString(undefined, { month: 'short', day: 'numeric', year: 'numeric' })
}

export function formatRoleDisplayName(roleName?: string | null): string {
  if (!roleName) return 'Member'
  return roleName
    .split(/[_-]+/)
    .map((part) => part.charAt(0).toUpperCase() + part.slice(1))
    .join(' ')
}
