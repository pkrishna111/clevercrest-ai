import { RefreshCw, Building2, ShieldCheck } from 'lucide-react'
import type { CurrentUser } from '../../../app/auth/authApi'
import type { Organization } from '../../../app/organizations/organizationsApi'
import type { OrganizationMembershipSummary } from '../../roles-permissions/rolesPermissionsApi'
import type { Department } from '../../../app/departments/departmentsApi'
import { Badge, Button, CrestDivider } from '../../../components/ui'
import { OrganizationLogo } from './OrganizationLogo'
import { formatRoleDisplayName } from '../types'

export interface DashboardHeaderProps {
  currentUser: CurrentUser | null
  activeOrg: OrganizationMembershipSummary
  orgProfile: Organization | null
  assignedDepartments: Department[]
  isOwner: boolean
  isRefreshing: boolean
  lastUpdatedAt: string | null
  onRefresh: () => void
}

function getGreetingFromHour(hour: number): string {
  if (hour >= 5 && hour < 12) return 'Good morning'
  if (hour >= 12 && hour < 17) return 'Good afternoon'
  return 'Good evening'
}

export function DashboardHeader({
  currentUser,
  activeOrg,
  orgProfile,
  assignedDepartments,
  isOwner,
  isRefreshing,
  lastUpdatedAt,
  onRefresh,
}: DashboardHeaderProps) {
  const greetingBase = getGreetingFromHour(new Date().getHours())
  const firstName = currentUser?.first_name?.trim()
  const greeting = firstName ? `${greetingBase}, ${firstName}.` : `${greetingBase}.`

  const orgName = orgProfile?.name || activeOrg.name
  const logoUrl = orgProfile?.logo_url ?? activeOrg.logo_url ?? null
  const orgDescription = orgProfile?.description?.trim() || null
  const orgStatus = orgProfile?.status || activeOrg.status
  const roleLabel = formatRoleDisplayName(activeOrg.role_name)
  const primaryDepartmentLabel =
    assignedDepartments.length === 1
      ? assignedDepartments[0].name
      : assignedDepartments.length > 1
        ? `${assignedDepartments[0].name} +${assignedDepartments.length - 1}`
        : null

  return (
    <header className="cc-dash-hero" aria-labelledby="dashboard-greeting-title">
      <div className="cc-dash-hero-top">
        <div className="cc-dash-hero-intro">
          <CrestDivider />
          <p className="eyebrow cc-dash-eyebrow">Workspace Overview</p>
          <h1 id="dashboard-greeting-title" className="cc-dash-greeting">
            {greeting}
          </h1>
          <p className="cc-dash-subtitle">
            Operational readiness, knowledge access, and activity scoped to your permissions in{' '}
            <strong>{orgName}</strong>.
          </p>
        </div>

        <div className="cc-dash-hero-actions">
          {lastUpdatedAt && (
            <span className="cc-dash-updated-at">
              Updated {new Date(lastUpdatedAt).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })}
            </span>
          )}
          <Button
            variant="outline"
            size="sm"
            onClick={onRefresh}
            isLoading={isRefreshing}
            loadingText="Refreshing..."
            iconLeft={<RefreshCw size={14} />}
          >
            Refresh
          </Button>
        </div>
      </div>

      <div className="cc-dash-identity-bar" aria-label="Organization identity">
        <div className="cc-dash-identity-main">
          <OrganizationLogo name={orgName} logoUrl={logoUrl} size="lg" />
          <div className="cc-dash-identity-text">
            <div className="cc-dash-identity-title-row">
              <h2 className="cc-dash-org-name">{orgName}</h2>
              <Badge status={orgStatus} size="sm" dot />
            </div>
            <p className="cc-dash-org-meta">
              {orgDescription || `Tenant slug: ${activeOrg.slug}`}
            </p>
          </div>
        </div>

        <div className="cc-dash-identity-pills">
          <Badge tone={isOwner ? 'brand' : 'neutral'} variant="subtle" size="md">
            <ShieldCheck size={13} style={{ marginRight: '0.3rem', verticalAlign: '-2px' }} />
            Role: {roleLabel}
          </Badge>
          {primaryDepartmentLabel && (
            <Badge tone="info" variant="subtle" size="md">
              <Building2 size={13} style={{ marginRight: '0.3rem', verticalAlign: '-2px' }} />
              {primaryDepartmentLabel}
            </Badge>
          )}
        </div>
      </div>
    </header>
  )
}
