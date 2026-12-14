import { Shield } from 'lucide-react'
import type { Organization } from '../../../../app/organizations/organizationsApi'
import { routePaths } from '../../../../app/router/routes'
import { Badge, StatusChip } from '../../../../components/ui'
import { DashboardWidgetShell } from '../DashboardWidgetShell'
import type { WidgetSlice } from '../../types'

export interface GovernanceWidgetProps {
  slice: WidgetSlice<Organization>
  isOwner: boolean
}

export function GovernanceWidget({ slice, isOwner }: GovernanceWidgetProps) {
  if (!isOwner) return null

  const org = slice.data

  return (
    <DashboardWidgetShell
      eyebrow="Owner Governance"
      title="Organization Lifecycle"
      status={slice.status}
      badge={
        org ? <StatusChip status={org.status} /> : undefined
      }
      isEmpty={!org}
      emptyTitle="Organization profile unavailable"
      emptyIcon={<Shield size={24} />}
      routePath={routePaths.settings}
      routeLabel="Manage Governance & Settings"
      errorMessage={slice.errorMessage}
    >
      {org && (
        <div className="cc-dash-kv-grid">
          <div className="cc-dash-kv-row">
            <span className="cc-dash-kv-label">Lifecycle State</span>
            <Badge status={org.status} size="sm" dot />
          </div>
          <div className="cc-dash-kv-row">
            <span className="cc-dash-kv-label">Tenant Slug</span>
            <code className="cc-dash-code">{org.slug}</code>
          </div>
          <div className="cc-dash-kv-row">
            <span className="cc-dash-kv-label">Provisioned</span>
            <span className="cc-dash-kv-value">
              {new Date(org.created_at).toLocaleDateString(undefined, {
                month: 'short',
                day: 'numeric',
                year: 'numeric',
              })}
            </span>
          </div>
        </div>
      )}
    </DashboardWidgetShell>
  )
}
