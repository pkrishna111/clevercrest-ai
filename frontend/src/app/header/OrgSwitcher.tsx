import { Building2, Check, ChevronsUpDown } from 'lucide-react'
import type { OrganizationMembershipSummary } from '../../features/roles-permissions/rolesPermissionsApi'
import { Badge } from '../../components/ui/Badge'
import { DropdownMenu, type DropdownMenuItem } from '../../components/ui/DropdownMenu'

export interface OrgSwitcherProps {
  activeOrg: OrganizationMembershipSummary | null
  organizations: OrganizationMembershipSummary[]
  onSwitchOrg: (orgId: string) => void
}

export function OrgSwitcher({ activeOrg, organizations, onSwitchOrg }: OrgSwitcherProps) {
  if (!activeOrg) {
    return (
      <div className="cc-org-identity">
        <Building2 size={18} className="cc-org-icon" />
        <span className="cc-org-name">Product Foundation</span>
      </div>
    )
  }

  if (organizations.length <= 1) {
    return (
      <div className="cc-org-identity">
        <Building2 size={18} className="cc-org-icon" />
        <span className="cc-org-name">{activeOrg.name}</span>
        <Badge size="sm" tone="brand" variant="subtle">
          {activeOrg.role_name}
        </Badge>
      </div>
    )
  }

  const items: DropdownMenuItem[] = organizations.map((org) => {
    const isCurrent = org.id === activeOrg.id
    return {
      id: org.id,
      label: (
        <div className="cc-org-menu-item">
          <div className="cc-org-menu-item-info">
            <span className="cc-org-menu-name">{org.name}</span>
            <span className="cc-org-menu-role">{org.role_name}</span>
          </div>
          {isCurrent && <Check size={15} className="cc-org-menu-check" />}
        </div>
      ),
      icon: <Building2 size={15} />,
      onClick: () => {
        if (!isCurrent) {
          onSwitchOrg(org.id)
        }
      },
    }
  })

  return (
    <DropdownMenu
      trigger={
        <button
          type="button"
          className="cc-org-switcher-btn"
          aria-label={`Current organization: ${activeOrg.name}. Click to switch organization.`}
        >
          <Building2 size={18} className="cc-org-icon" />
          <div className="cc-org-switcher-text">
            <span className="cc-org-name">{activeOrg.name}</span>
          </div>
          <Badge size="sm" tone="brand" variant="subtle" className="cc-org-role-badge">
            {activeOrg.role_name}
          </Badge>
          <ChevronsUpDown size={14} className="cc-org-chevron" />
        </button>
      }
      items={items}
      align="left"
      width="16rem"
      className="cc-org-dropdown"
    />
  )
}
