import { Link } from 'react-router-dom'
import { Settings, LogOut, ChevronDown } from 'lucide-react'
import type { CurrentUser } from '../auth/authApi'
import type { OrganizationMembershipSummary } from '../../features/roles-permissions/rolesPermissionsApi'
import { Avatar } from '../../components/ui/Avatar'
import { Badge } from '../../components/ui/Badge'
import { DropdownMenu, type DropdownMenuItem } from '../../components/ui/DropdownMenu'
import { routePaths } from '../router/routes'

export interface UserProfileMenuProps {
  currentUser: CurrentUser | null
  activeOrg: OrganizationMembershipSummary | null
  onLogout: () => void
  isLoggingOut?: boolean
}

export function UserProfileMenu({
  currentUser,
  activeOrg,
  onLogout,
  isLoggingOut = false,
}: UserProfileMenuProps) {
  if (!currentUser) return null

  const fullName = [currentUser.first_name, currentUser.last_name].filter(Boolean).join(' ').trim() || currentUser.email
  const firstName = currentUser.first_name?.trim() || fullName.split(' ')[0]

  const items: DropdownMenuItem[] = [
    {
      id: 'profile-header',
      label: (
        <div className="cc-profile-menu-header" onClick={(e) => e.stopPropagation()}>
          <div className="cc-profile-menu-user-row">
            <span className="cc-profile-menu-name">{fullName}</span>
            <Badge
              size="sm"
              tone={currentUser.is_email_verified ? 'success' : 'warning'}
              variant="subtle"
            >
              {currentUser.is_email_verified ? 'Verified' : 'Unverified'}
            </Badge>
          </div>
          <span className="cc-profile-menu-email">{currentUser.email}</span>
          {activeOrg && (
            <div className="cc-profile-menu-org-pill">
              <span className="cc-profile-menu-org-name">{activeOrg.name}</span>
              <span className="cc-profile-menu-dot">·</span>
              <span className="cc-profile-menu-org-role">{activeOrg.role_name}</span>
            </div>
          )}
        </div>
      ),
      disabled: true,
      dividerAfter: true,
    },
    {
      id: 'settings',
      label: <Link to={routePaths.settings} className="cc-profile-menu-link">Account Settings</Link>,
      icon: <Settings size={15} />,
    },
    {
      id: 'signout',
      label: isLoggingOut ? 'Signing out…' : 'Sign out',
      icon: <LogOut size={15} />,
      danger: true,
      disabled: isLoggingOut,
      onClick: onLogout,
    },
  ]

  return (
    <DropdownMenu
      trigger={
        <button
          type="button"
          className="cc-user-profile-btn"
          aria-label={`User account: ${fullName}. Click for settings and sign out.`}
        >
          <Avatar
            name={fullName}
            size="sm"
            statusIndicator="online"
            className="cc-header-avatar"
          />
          <span className="cc-user-name-label">{firstName}</span>
          <ChevronDown size={14} className="cc-user-chevron" />
        </button>
      }
      items={items}
      align="right"
      width="17rem"
      className="cc-user-profile-dropdown"
    />
  )
}
