import {
  FolderKanban,
  FileText,
  Building2,
  CheckSquare,
  Cpu,
  Bell,
  Sparkles,
} from 'lucide-react'
import type { CollectionSummary } from '../../../app/collections/collectionsApi'
import type { Department } from '../../../app/departments/departmentsApi'
import type { GetApprovalQueueResult } from '../../approval-queue/approvalQueueApi'
import type { GetProcessingJobsResult } from '../../processing-jobs/processingJobsApi'
import type { GetNotificationsResult } from '../../notifications/notificationsApi'
import type { ConversationListResult } from '../../../app/conversations/conversationsApi'
import { routePaths } from '../../../app/router/routes'
import { Skeleton, StatCard, type StatCardProps } from '../../../components/ui'
import type { DashboardPermissions, WidgetSlice } from '../types'

export interface DashboardMetricsGridProps {
  permissions: DashboardPermissions
  collections: WidgetSlice<CollectionSummary[]>
  documentCount: WidgetSlice<number>
  departments: WidgetSlice<Department[]>
  approvals: WidgetSlice<Extract<GetApprovalQueueResult, { kind: 'success' }>>
  processing: WidgetSlice<Extract<GetProcessingJobsResult, { kind: 'success' }>>
  notifications: WidgetSlice<Extract<GetNotificationsResult, { kind: 'success' }>>
  conversations: WidgetSlice<Extract<ConversationListResult, { kind: 'success' }>>
}

export function DashboardMetricsGrid({
  permissions,
  collections,
  documentCount,
  departments,
  approvals,
  processing,
  notifications,
  conversations,
}: DashboardMetricsGridProps) {
  const isInitialLoading =
    (permissions.canViewCollections && collections.status === 'loading') ||
    (permissions.canViewDocuments && documentCount.status === 'loading') ||
    (permissions.canViewDepartments && departments.status === 'loading') ||
    (permissions.canReviewDocuments && approvals.status === 'loading') ||
    (permissions.canViewProcessing && processing.status === 'loading') ||
    notifications.status === 'loading'

  if (isInitialLoading) {
    return (
      <section className="cc-dash-metrics-section" aria-label="Loading workspace metrics">
        <div className="cc-dash-metrics-grid">
          {[1, 2, 3, 4].map((idx) => (
            <div key={idx} className="foundation-card cc-dash-metric-skeleton">
              <Skeleton width="45%" height="0.75rem" />
              <Skeleton width="65%" height="1.15rem" style={{ marginTop: '0.75rem' }} />
              <Skeleton width="35%" height="2rem" style={{ marginTop: '0.5rem' }} />
              <Skeleton width="90%" height="0.85rem" style={{ marginTop: '0.75rem' }} />
            </div>
          ))}
        </div>
      </section>
    )
  }

  const cards: StatCardProps[] = []

  const activeCollections =
    permissions.canViewCollections && collections.status === 'success' && collections.data
      ? collections.data.filter((col) => col.status === 'active')
      : null

  if (activeCollections) {
    cards.push({
      id: 'collections',
      cardIndex: String(cards.length + 1).padStart(2, '0'),
      eyebrow: 'Knowledge',
      label: permissions.canManageCollections ? 'Collections' : 'Accessible Collections',
      value: activeCollections.length,
      summary: permissions.canManageCollections
        ? 'Active knowledge shelves organizing organizational documents.'
        : 'Knowledge shelves you are authorized to access.',
      icon: <FolderKanban size={18} />,
      link: { label: 'Browse collections', routePath: routePaths.collections },
    })
  }

  if (permissions.canViewDocuments) {
    let docTotal: number | null = null
    if (activeCollections) {
      docTotal = permissions.canManageDocuments
        ? activeCollections.reduce((acc, col) => acc + col.documentCount, 0)
        : activeCollections.reduce((acc, col) => acc + col.approvedCount, 0)
    } else if (documentCount.status === 'success' && documentCount.data !== null) {
      docTotal = documentCount.data
    }

    if (docTotal !== null) {
      cards.push({
        id: 'documents',
        cardIndex: String(cards.length + 1).padStart(2, '0'),
        eyebrow: 'Knowledge',
        label: permissions.canManageDocuments ? 'Documents' : 'Accessible Documents',
        value: docTotal,
        summary: permissions.canManageDocuments
          ? 'Controlled documents across active organization collections.'
          : 'Published documents available in your accessible shelves.',
        icon: <FileText size={18} />,
        link: { label: 'View documents', routePath: routePaths.documents },
      })
    }
  }

  if (permissions.canViewDepartments && departments.status === 'success' && departments.data) {
    cards.push({
      id: 'departments',
      cardIndex: String(cards.length + 1).padStart(2, '0'),
      eyebrow: 'Organization',
      label: permissions.canViewAllDepartments ? 'Departments' : 'My Departments',
      value: departments.data.length,
      summary: permissions.canViewAllDepartments
        ? 'Active and configured departments in the organization.'
        : 'Departments you belong to within the organization.',
      icon: <Building2 size={18} />,
      link: {
        label: permissions.canManageDepartments ? 'Manage departments' : 'View departments',
        routePath: routePaths.departments,
      },
    })
  }

  if (permissions.canReviewDocuments && approvals.status === 'success' && approvals.data) {
    cards.push({
      id: 'pending_approvals',
      cardIndex: String(cards.length + 1).padStart(2, '0'),
      eyebrow: 'Governance',
      label: 'Pending Approvals',
      value: approvals.data.total,
      summary: 'Submitted documents awaiting reviewer verification and decision.',
      icon: <CheckSquare size={18} />,
      link: { label: 'Open approval queue', routePath: routePaths.approvalQueue },
    })
  }

  if (permissions.canViewProcessing && processing.status === 'success' && processing.data) {
    const activeCount = processing.data.queuedCount + processing.data.runningCount
    cards.push({
      id: 'processing_jobs',
      cardIndex: String(cards.length + 1).padStart(2, '0'),
      eyebrow: 'Operations',
      label: 'Active Processing Jobs',
      value: activeCount,
      summary: `${processing.data.completedCount} completed, ${processing.data.failedCount} failed across the pipeline.`,
      icon: <Cpu size={18} />,
      link: { label: 'Inspect jobs', routePath: routePaths.processingJobs },
    })
  }

  if (permissions.canViewDocuments && conversations.status === 'success' && conversations.data) {
    cards.push({
      id: 'ai_conversations',
      cardIndex: String(cards.length + 1).padStart(2, '0'),
      eyebrow: 'Intelligence',
      label: 'My AI Conversations',
      value: conversations.data.total,
      summary: 'Your private conversational sessions grounded in approved knowledge.',
      icon: <Sparkles size={18} />,
      link: { label: 'Open AI Assistant', routePath: routePaths.aiAssistant },
    })
  }

  if (notifications.status === 'success' && notifications.data) {
    cards.push({
      id: 'unread_notifications',
      cardIndex: String(cards.length + 1).padStart(2, '0'),
      eyebrow: 'Alerts',
      label: 'Unread Notifications',
      value: notifications.data.unreadCount,
      summary: 'Recent status updates and workflow alerts for your account.',
      icon: <Bell size={18} />,
      link: { label: 'View notifications', routePath: routePaths.notifications },
    })
  }

  if (cards.length === 0) {
    return null
  }

  return (
    <section className="cc-dash-metrics-section" aria-label="Workspace key metrics">
      <div className="cc-dash-metrics-grid">
        {cards.map((card) => (
          <StatCard key={card.id} {...card} />
        ))}
      </div>
    </section>
  )
}
