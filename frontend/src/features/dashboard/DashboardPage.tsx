import { useCallback, useEffect, useMemo, useState } from 'react'
import { useAuth } from '../../app/auth/useAuth'
import { useActiveOrg } from '../../app/auth/ActiveOrgContext'
import type { OrganizationMembershipSummary } from '../roles-permissions/rolesPermissionsApi'
import { getOrganization, type Organization } from '../../app/organizations/organizationsApi'
import { getCollections, type CollectionSummary } from '../../app/collections/collectionsApi'
import { getDepartments, type Department } from '../../app/departments/departmentsApi'
import { getActiveDocumentCount, getMySubmissions, type GetDocumentsResult } from '../../app/documents/documentsApi'
import { listConversations, type ConversationListResult } from '../../app/conversations/conversationsApi'
import { getApprovalQueue, type GetApprovalQueueResult } from '../approval-queue/approvalQueueApi'
import { getProcessingJobs, type GetProcessingJobsResult } from '../processing-jobs/processingJobsApi'
import { getAuditEvents, type GetAuditEventsResult } from '../audit-logs/auditLogsApi'
import { getNotifications, type GetNotificationsResult } from '../notifications/notificationsApi'
import { listAccessRequests, type ListAccessRequestsResult } from '../access-requests/accessRequestsApi'
import { EmptyState, PageContainer, Skeleton } from '../../components/ui'
import { DashboardHeader } from './components/DashboardHeader'
import { DashboardMetricsGrid } from './components/DashboardMetricsGrid'
import { QuickActionsWidget } from './components/widgets/QuickActionsWidget'
import { ApprovalsWidget } from './components/widgets/ApprovalsWidget'
import { ProcessingWidget } from './components/widgets/ProcessingWidget'
import { AuditActivityWidget } from './components/widgets/AuditActivityWidget'
import { MySubmissionsWidget } from './components/widgets/MySubmissionsWidget'
import { AccessRequestsWidget } from './components/widgets/AccessRequestsWidget'
import { KnowledgeShelvesWidget } from './components/widgets/KnowledgeShelvesWidget'
import { DepartmentShelvesWidget } from './components/widgets/DepartmentShelvesWidget'
import { NotificationsWidget } from './components/widgets/NotificationsWidget'
import { GovernanceWidget } from './components/widgets/GovernanceWidget'
import {
  initialSlice,
  resolveDashboardPermissions,
  type DashboardPermissions,
  type WidgetSlice,
} from './types'

interface DashboardState {
  orgProfile: WidgetSlice<Organization>
  collections: WidgetSlice<CollectionSummary[]>
  departments: WidgetSlice<Department[]>
  approvals: WidgetSlice<Extract<GetApprovalQueueResult, { kind: 'success' }>>
  processing: WidgetSlice<Extract<GetProcessingJobsResult, { kind: 'success' }>>
  auditLogs: WidgetSlice<Extract<GetAuditEventsResult, { kind: 'success' }>>
  mySubmissions: WidgetSlice<Extract<GetDocumentsResult, { kind: 'success' }>>
  documentCount: WidgetSlice<number>
  accessRequests: WidgetSlice<Extract<ListAccessRequestsResult, { kind: 'success' }>>
  notifications: WidgetSlice<Extract<GetNotificationsResult, { kind: 'success' }>>
  conversations: WidgetSlice<Extract<ConversationListResult, { kind: 'success' }>>
  lastUpdatedAt: string | null
}

function createInitialState(permissions: DashboardPermissions): DashboardState {
  return {
    orgProfile: initialSlice(permissions.canViewOrg),
    collections: initialSlice(permissions.canViewCollections),
    departments: initialSlice(permissions.canViewDepartments),
    approvals: initialSlice(permissions.canReviewDocuments),
    processing: initialSlice(permissions.canViewProcessing),
    auditLogs: initialSlice(permissions.canViewAuditLogs),
    mySubmissions: initialSlice(permissions.canUploadDocuments || permissions.canViewDocuments),
    documentCount: initialSlice(permissions.canViewDocuments && !permissions.canViewCollections),
    accessRequests: initialSlice(permissions.canViewCollections),
    notifications: initialSlice(true),
    conversations: initialSlice(permissions.canViewDocuments),
    lastUpdatedAt: null,
  }
}

async function fetchAllAuthorizedSlices(
  orgId: string,
  permissions: DashboardPermissions,
): Promise<DashboardState> {
  const next = createInitialState(permissions)

  const tasks: Promise<void>[] = []

  if (permissions.canViewOrg) {
    tasks.push(
      getOrganization(orgId).then((res) => {
        if (res.kind === 'success') {
          next.orgProfile = { status: 'success', data: res.organization }
        } else if (res.kind === 'forbidden') {
          next.orgProfile = { status: 'forbidden', data: null }
        } else {
          next.orgProfile = { status: 'error', data: null, errorMessage: 'Could not load organization details.' }
        }
      }),
    )
  }

  if (permissions.canViewCollections) {
    tasks.push(
      getCollections(orgId).then((res) => {
        if (res.kind === 'success') {
          next.collections = { status: 'success', data: res.collections }
        } else if (res.kind === 'forbidden') {
          next.collections = { status: 'forbidden', data: null }
        } else {
          next.collections = {
            status: 'error',
            data: null,
            errorMessage: (res.kind === 'error' && res.message) || 'Could not load collections.',
          }
        }
      }),
    )

    tasks.push(
      listAccessRequests(undefined, orgId, 5).then((res) => {
        if (res.kind === 'success') {
          next.accessRequests = { status: 'success', data: res }
        } else if (res.kind === 'forbidden') {
          next.accessRequests = { status: 'forbidden', data: null }
        } else {
          next.accessRequests = { status: 'error', data: null, errorMessage: 'Could not load access requests.' }
        }
      }),
    )
  }

  if (permissions.canViewDocuments && !permissions.canViewCollections) {
    tasks.push(
      getActiveDocumentCount(orgId).then((res) => {
        if (res.kind === 'success') {
          next.documentCount = { status: 'success', data: res.total }
        } else if (res.kind === 'forbidden') {
          next.documentCount = { status: 'forbidden', data: null }
        } else {
          next.documentCount = { status: 'error', data: null, errorMessage: 'Could not load document count.' }
        }
      }),
    )
  }

  if (permissions.canViewDepartments) {
    tasks.push(
      getDepartments(orgId).then((res) => {
        if (res.kind === 'success') {
          next.departments = { status: 'success', data: res.departments }
        } else if (res.kind === 'forbidden') {
          next.departments = { status: 'forbidden', data: null }
        } else {
          next.departments = { status: 'error', data: null, errorMessage: 'Could not load departments.' }
        }
      }),
    )
  }

  if (permissions.canReviewDocuments) {
    tasks.push(
      getApprovalQueue(undefined, orgId, 5).then((res) => {
        if (res.kind === 'success') {
          next.approvals = { status: 'success', data: res }
        } else if (res.kind === 'forbidden') {
          next.approvals = { status: 'forbidden', data: null }
        } else {
          next.approvals = { status: 'error', data: null, errorMessage: 'Could not load approval queue.' }
        }
      }),
    )
  }

  if (permissions.canViewProcessing) {
    tasks.push(
      getProcessingJobs(undefined, orgId, 5).then((res) => {
        if (res.kind === 'success') {
          next.processing = { status: 'success', data: res }
        } else if (res.kind === 'forbidden') {
          next.processing = { status: 'forbidden', data: null }
        } else {
          next.processing = { status: 'error', data: null, errorMessage: res.message || 'Could not load processing jobs.' }
        }
      }),
    )
  }

  if (permissions.canViewAuditLogs) {
    tasks.push(
      getAuditEvents(orgId, { skip: 0, limit: 5 }).then((res) => {
        if (res.kind === 'success') {
          next.auditLogs = { status: 'success', data: res }
        } else if (res.kind === 'forbidden') {
          next.auditLogs = { status: 'forbidden', data: null }
        } else {
          next.auditLogs = { status: 'error', data: null, errorMessage: 'Could not load audit events.' }
        }
      }),
    )
  }

  if (permissions.canUploadDocuments || permissions.canViewDocuments) {
    tasks.push(
      getMySubmissions(orgId, 5).then((res) => {
        if (res.kind === 'success') {
          next.mySubmissions = { status: 'success', data: res }
        } else if (res.kind === 'forbidden') {
          next.mySubmissions = { status: 'forbidden', data: null }
        } else {
          next.mySubmissions = { status: 'error', data: null, errorMessage: 'Could not load submissions.' }
        }
      }),
    )
  }

  if (permissions.canViewDocuments) {
    tasks.push(
      listConversations(orgId, 0, 1).then((res) => {
        if (res.kind === 'success') {
          next.conversations = { status: 'success', data: res }
        } else if (res.kind === 'forbidden') {
          next.conversations = { status: 'forbidden', data: null }
        } else {
          next.conversations = { status: 'error', data: null }
        }
      }),
    )
  }

  tasks.push(
    getNotifications(orgId, 5).then((res) => {
      if (res.kind === 'success') {
        next.notifications = { status: 'success', data: res }
      } else if (res.kind === 'forbidden') {
        next.notifications = { status: 'forbidden', data: null }
      } else {
        next.notifications = { status: 'error', data: null, errorMessage: 'Could not load notifications.' }
      }
    }),
  )

  await Promise.allSettled(tasks)
  if (permissions.canViewDocuments && permissions.canViewCollections && next.collections.status !== 'success') {
    const countRes = await getActiveDocumentCount(orgId)
    if (countRes.kind === 'success') {
      next.documentCount = { status: 'success', data: countRes.total }
    } else if (countRes.kind === 'forbidden') {
      next.documentCount = { status: 'forbidden', data: null }
    } else {
      next.documentCount = { status: 'error', data: null, errorMessage: 'Could not load document count.' }
    }
  }
  next.lastUpdatedAt = new Date().toISOString()
  return next
}

interface DashboardWorkspaceProps {
  activeOrg: OrganizationMembershipSummary
}

function DashboardWorkspace({ activeOrg }: DashboardWorkspaceProps) {
  const { currentUser } = useAuth()

  const permissions = useMemo(
    () =>
      resolveDashboardPermissions(
        activeOrg.permissions,
        activeOrg.role_name,
        activeOrg.role_is_system,
      ),
    [activeOrg.permissions, activeOrg.role_name, activeOrg.role_is_system],
  )

  const [state, setState] = useState<DashboardState>(() => createInitialState(permissions))
  const [isRefreshing, setIsRefreshing] = useState(false)

  useEffect(() => {
    let cancelled = false
    void (async () => {
      const next = await fetchAllAuthorizedSlices(activeOrg.id, permissions)
      if (!cancelled) {
        setState(next)
      }
    })()

    return () => {
      cancelled = true
    }
  }, [activeOrg.id, permissions])

  const handleRefresh = useCallback(async () => {
    setIsRefreshing(true)
    try {
      const next = await fetchAllAuthorizedSlices(activeOrg.id, permissions)
      setState(next)
    } finally {
      setIsRefreshing(false)
    }
  }, [activeOrg.id, permissions])

  const assignedDepartments = useMemo(() => {
    if (permissions.canViewAllDepartments) return []
    return state.departments.data ?? []
  }, [permissions.canViewAllDepartments, state.departments.data])

  const hasOperationalWidgets =
    permissions.canReviewDocuments || permissions.canViewProcessing || permissions.canViewAuditLogs

  return (
    <PageContainer className="cc-dash-page">
      <DashboardHeader
        currentUser={currentUser}
        activeOrg={activeOrg}
        orgProfile={state.orgProfile.data}
        assignedDepartments={assignedDepartments}
        isOwner={permissions.isOwner}
        isRefreshing={isRefreshing}
        lastUpdatedAt={state.lastUpdatedAt}
        onRefresh={() => void handleRefresh()}
      />

      <QuickActionsWidget permissions={permissions} />

      <DashboardMetricsGrid
        permissions={permissions}
        collections={state.collections}
        documentCount={state.documentCount}
        departments={state.departments}
        approvals={state.approvals}
        processing={state.processing}
        notifications={state.notifications}
        conversations={state.conversations}
      />

      <div className="cc-dash-workspace-grid">
        <div className="cc-dash-col-primary">
          {permissions.canReviewDocuments && <ApprovalsWidget slice={state.approvals} />}
          {permissions.canViewProcessing && <ProcessingWidget slice={state.processing} />}
          {(permissions.canUploadDocuments || permissions.canViewDocuments) && (
            <MySubmissionsWidget
              slice={state.mySubmissions}
              canUpload={permissions.canUploadDocuments}
              canViewDocuments={permissions.canViewDocuments}
            />
          )}
          {permissions.canViewCollections && (
            <KnowledgeShelvesWidget
              slice={state.collections}
              canManageCollections={permissions.canManageCollections}
            />
          )}
          {!hasOperationalWidgets && permissions.canViewCollections && (
            <AccessRequestsWidget
              slice={state.accessRequests}
              canManageCollections={permissions.canManageCollections}
            />
          )}
          {permissions.canViewAuditLogs && <AuditActivityWidget slice={state.auditLogs} />}
        </div>

        <div className="cc-dash-col-secondary">
          {permissions.isOwner && (
            <GovernanceWidget slice={state.orgProfile} isOwner={permissions.isOwner} />
          )}
          <NotificationsWidget slice={state.notifications} />
          {hasOperationalWidgets && permissions.canViewCollections && (
            <AccessRequestsWidget
              slice={state.accessRequests}
              canManageCollections={permissions.canManageCollections}
            />
          )}
          {permissions.canViewDepartments && (
            <DepartmentShelvesWidget
              slice={state.departments}
              canViewAllDepartments={permissions.canViewAllDepartments}
              canManageDepartments={permissions.canManageDepartments}
            />
          )}
        </div>
      </div>
    </PageContainer>
  )
}

export function DashboardPage() {
  const { activeOrg, loading: orgLoading } = useActiveOrg()

  if (orgLoading) {
    return (
      <PageContainer className="cc-dash-page">
        <div className="cc-dash-loading-stack" aria-live="polite" aria-label="Loading dashboard">
          <Skeleton width="35%" height="1rem" />
          <Skeleton width="55%" height="2.25rem" style={{ marginTop: '0.5rem' }} />
          <Skeleton width="100%" height="5.5rem" variant="rectangular" style={{ marginTop: '1.25rem' }} />
          <div className="cc-dash-metrics-grid" style={{ marginTop: '1.5rem' }}>
            {[1, 2, 3, 4].map((idx) => (
              <Skeleton key={idx} width="100%" height="8.5rem" variant="card" />
            ))}
          </div>
        </div>
      </PageContainer>
    )
  }

  if (!activeOrg) {
    return (
      <PageContainer className="cc-dash-page">
        <EmptyState
          title="No active organization selected"
          description="Join or accept an organization invitation to access your workspace dashboard."
        />
      </PageContainer>
    )
  }

  return <DashboardWorkspace key={activeOrg.id} activeOrg={activeOrg} />
}

export default DashboardPage
