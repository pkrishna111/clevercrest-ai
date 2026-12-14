import type { ReactNode } from 'react'
import { Link } from 'react-router-dom'
import {
  Sparkles,
  Search,
  Upload,
  FolderKanban,
  UserPlus,
  CheckSquare,
  Cpu,
  Users,
  Building2,
  Settings,
  BarChart3,
} from 'lucide-react'
import { routePaths } from '../../../../app/router/routes'
import type { DashboardPermissions } from '../../types'

interface QuickActionDef {
  id: string
  label: string
  to: string
  icon: ReactNode
  variant: 'primary' | 'secondary'
  visible: boolean
}

export interface QuickActionsWidgetProps {
  permissions: DashboardPermissions
}

export function QuickActionsWidget({ permissions }: QuickActionsWidgetProps) {
  const actions: QuickActionDef[] = [
    {
      id: 'ask-ai',
      label: 'Ask AI Assistant',
      to: routePaths.aiAssistant,
      icon: <Sparkles size={15} />,
      variant: 'primary',
      visible: permissions.canViewDocuments,
    },
    {
      id: 'upload-doc',
      label: 'Upload Document',
      to: routePaths.documentUpload,
      icon: <Upload size={15} />,
      variant: permissions.canReviewDocuments ? 'secondary' : 'primary',
      visible: permissions.canUploadDocuments,
    },
    {
      id: 'review-queue',
      label: 'Review Approvals',
      to: routePaths.approvalQueue,
      icon: <CheckSquare size={15} />,
      variant: 'secondary',
      visible: permissions.canReviewDocuments,
    },
    {
      id: 'search',
      label: 'Search Knowledge',
      to: routePaths.search,
      icon: <Search size={15} />,
      variant: 'secondary',
      visible: permissions.canViewDocuments,
    },
    {
      id: 'collections',
      label: 'Browse Collections',
      to: routePaths.collections,
      icon: <FolderKanban size={15} />,
      variant: 'secondary',
      visible: permissions.canViewCollections,
    },
    {
      id: 'request-access',
      label: 'Request Access',
      to: routePaths.accessRequests,
      icon: <UserPlus size={15} />,
      variant: 'secondary',
      visible: permissions.canViewCollections && !permissions.canManageCollections,
    },
    {
      id: 'processing',
      label: 'Processing Jobs',
      to: routePaths.processingJobs,
      icon: <Cpu size={15} />,
      variant: 'secondary',
      visible: permissions.canViewProcessing,
    },
    {
      id: 'members',
      label: 'Manage Members',
      to: routePaths.members,
      icon: <Users size={15} />,
      variant: 'secondary',
      visible: permissions.canManageMembers && permissions.canViewMembers,
    },
    {
      id: 'departments',
      label: 'Manage Departments',
      to: routePaths.departments,
      icon: <Building2 size={15} />,
      variant: 'secondary',
      visible: permissions.canManageDepartments && permissions.canViewDepartments,
    },
    {
      id: 'settings',
      label: 'Org Settings',
      to: routePaths.settings,
      icon: <Settings size={15} />,
      variant: 'secondary',
      visible: permissions.canAccessSettings,
    },
    {
      id: 'ai-analytics',
      label: 'AI Analytics',
      to: routePaths.aiAnalytics,
      icon: <BarChart3 size={15} />,
      variant: 'secondary',
      visible: permissions.isOwner,
    },
  ]

  const visibleActions = actions.filter((a) => a.visible)
  if (visibleActions.length === 0) return null

  return (
    <section className="cc-dash-actions-bar" aria-label="Quick actions">
      <div className="cc-dash-actions-list">
        {visibleActions.map((action) => (
          <Link
            key={action.id}
            to={action.to}
            className={`cc-btn cc-btn-${action.variant} cc-btn-sm cc-dash-action-btn`}
          >
            <span className="cc-btn-icon cc-btn-icon-left" aria-hidden="true">
              {action.icon}
            </span>
            <span className="cc-btn-content">{action.label}</span>
          </Link>
        ))}
      </div>
    </section>
  )
}
