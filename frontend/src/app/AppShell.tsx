import { useCallback, useEffect, useState, type PropsWithChildren, type ReactElement } from 'react'
import { Link, NavLink, useNavigate } from 'react-router-dom'
import { authenticatedNavigation, routePaths } from './router/routes'
import { useAuth } from './auth/useAuth'
import { useActiveOrg } from './auth/ActiveOrgContext'
import { CrestMark } from '../components/brand/CrestMark'
import { ThemeToggle } from '../components/theme/ThemeToggle'
import { Tooltip } from '../components/ui/Tooltip'
import { Alert } from '../components/ui/Alert'
import { Button } from '../components/ui/Button'
import { OrgSwitcher } from './header/OrgSwitcher'
import { UserProfileMenu } from './header/UserProfileMenu'
import { NotificationBellPopover } from '../features/notifications/components/NotificationBellPopover'
import {
  LayoutDashboard,
  Search,
  Sparkles,
  FolderKanban,
  Files,
  CheckSquare,
  Cpu,
  Users,
  Building2,
  KeyRound,
  UserCheck,
  Bell,
  ScrollText,
  BarChart3,
  Settings,
  Menu,
  X,
  PanelLeftClose,
  PanelLeftOpen,
} from 'lucide-react'
import {
  setActiveOrganizationId,
  type OrganizationMembershipSummary,
} from '../features/roles-permissions/rolesPermissionsApi'
import {
  getMyPendingInvitations,
  acceptInvitationById,
  type PendingUserInvitation,
} from '../features/members/membersApi'

const SIDEBAR_COLLAPSED_STORAGE_KEY = 'clevercrest-sidebar-collapsed'

const navItemPermissions: Record<string, string[]> = {
  [routePaths.approvalQueue]: ['documents.review', 'documents.approve', 'documents.manage'],
  [routePaths.processingJobs]: ['processing.view', 'processing.manage'],
  [routePaths.rolesPermissions]: ['roles.view', 'roles.manage'],
  [routePaths.auditLogs]: ['audit_logs.view'],
  [routePaths.members]: ['members.view', 'members.manage'],
  [routePaths.departments]: ['departments.view', 'departments.manage'],
  [routePaths.collections]: ['collections.view', 'collections.manage'],
  [routePaths.documents]: ['documents.view', 'documents.manage', 'documents.upload'],
  [routePaths.settings]: ['settings.view', 'settings.manage', 'organization.view'],
  [routePaths.search]: ['documents.view', 'documents.manage'],
  [routePaths.aiAssistant]: ['documents.view', 'documents.manage'],
  [routePaths.accessRequests]: ['collections.view', 'documents.view', 'collections.manage', 'organization.manage'],
}

function getNavIcon(path: string): ReactElement | null {
  switch (path) {
    case routePaths.dashboard:
      return <LayoutDashboard size={18} strokeWidth={2} />
    case routePaths.search:
      return <Search size={18} strokeWidth={2} />
    case routePaths.aiAssistant:
      return <Sparkles size={18} strokeWidth={2} />
    case routePaths.collections:
      return <FolderKanban size={18} strokeWidth={2} />
    case routePaths.documents:
      return <Files size={18} strokeWidth={2} />
    case routePaths.approvalQueue:
      return <CheckSquare size={18} strokeWidth={2} />
    case routePaths.processingJobs:
      return <Cpu size={18} strokeWidth={2} />
    case routePaths.members:
      return <Users size={18} strokeWidth={2} />
    case routePaths.departments:
      return <Building2 size={18} strokeWidth={2} />
    case routePaths.rolesPermissions:
      return <KeyRound size={18} strokeWidth={2} />
    case routePaths.accessRequests:
      return <UserCheck size={18} strokeWidth={2} />
    case routePaths.notifications:
      return <Bell size={18} strokeWidth={2} />
    case routePaths.auditLogs:
      return <ScrollText size={18} strokeWidth={2} />
    case routePaths.aiAnalytics:
      return <BarChart3 size={18} strokeWidth={2} />
    case routePaths.settings:
      return <Settings size={18} strokeWidth={2} />
    default:
      return null
  }
}

function isNavAllowed(path: string, activeOrg: OrganizationMembershipSummary | null): boolean {
  if (path === routePaths.aiAnalytics) {
    return Boolean(activeOrg?.role_is_system && activeOrg?.role_name === 'owner')
  }
  if (!activeOrg) return true
  const required = navItemPermissions[path]
  if (!required || required.length === 0) return true
  const perms = activeOrg.permissions ?? []
  return required.some((p) => perms.includes(p))
}

export function AppShell({ children }: PropsWithChildren) {
  const navigate = useNavigate()
  const { currentUser, logout: authLogout } = useAuth()
  const [isLoggingOut, setIsLoggingOut] = useState(false)
  const { activeOrg, organizations } = useActiveOrg()
  const [pendingInvitations, setPendingInvitations] = useState<PendingUserInvitation[]>([])
  const [acceptingInvId, setAcceptingInvId] = useState<string | null>(null)
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false)

  // Persisted sidebar collapse state (default expanded)
  const [isCollapsed, setIsCollapsed] = useState<boolean>(() => {
    try {
      return localStorage.getItem(SIDEBAR_COLLAPSED_STORAGE_KEY) === 'true'
    } catch {
      return false
    }
  })

  const toggleSidebar = () => {
    setIsCollapsed((prev) => {
      const next = !prev
      try {
        localStorage.setItem(SIDEBAR_COLLAPSED_STORAGE_KEY, String(next))
      } catch {
        // Ignore storage errors in restrictive environments
      }
      return next
    })
  }

  useEffect(() => {
    let cancelled = false
    if (organizations.length === 0) {
      void (async () => {
        const pendingRes = await getMyPendingInvitations()
        if (cancelled) return
        if (pendingRes.kind === 'success') {
          setPendingInvitations(pendingRes.invitations)
        }
      })()
    }
    return () => {
      cancelled = true
    }
  }, [organizations])

  // Handle Escape key and body scroll lock for mobile drawer
  useEffect(() => {
    if (!mobileMenuOpen) return
    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setMobileMenuOpen(false)
    }
    window.addEventListener('keydown', handleKeyDown)
    document.body.style.overflow = 'hidden'
    return () => {
      window.removeEventListener('keydown', handleKeyDown)
      document.body.style.overflow = ''
    }
  }, [mobileMenuOpen])

  const handleOrgChange = (orgId: string) => {
    setActiveOrganizationId(orgId)
    window.location.reload()
  }

  const handleAcceptPending = async (invId: string) => {
    setAcceptingInvId(invId)
    try {
      const result = await acceptInvitationById(invId)
      if (result.kind === 'success') {
        setActiveOrganizationId(result.accepted.organization_id)
        window.location.reload()
      }
    } finally {
      setAcceptingInvId(null)
    }
  }

  const handleLogout = useCallback(async () => {
    if (isLoggingOut) return
    setIsLoggingOut(true)
    try {
      await authLogout()
    } finally {
      navigate(routePaths.login, { replace: true })
    }
  }, [authLogout, isLoggingOut, navigate])

  const buildNavElements = (collapsed: boolean, onItemClick?: () => void) => {
    let lastGroup: string | null = null
    const elements: ReactElement[] = []

    for (const item of authenticatedNavigation) {
      if (!isNavAllowed(item.path, activeOrg)) {
        continue
      }
      if (item.eyebrow !== lastGroup) {
        elements.push(
          <li className="navigation-group" key={`group-${item.eyebrow}-${item.path}`}>
            <span className="navigation-group-label">{item.eyebrow}</span>
          </li>
        )
        lastGroup = item.eyebrow
      }

      const navLink = (
        <NavLink
          to={item.path}
          end={item.path !== routePaths.collections && item.path !== routePaths.documents}
          className={({ isActive }) => `navigation-item${isActive ? ' is-active' : ''}`}
          onClick={onItemClick}
          aria-label={collapsed ? item.label : undefined}
        >
          <span className="navigation-item-icon">{getNavIcon(item.path)}</span>
          {!collapsed && <span className="navigation-item-label">{item.label}</span>}
        </NavLink>
      )

      elements.push(
        <li key={item.path}>
          {collapsed ? (
            <Tooltip content={item.label} position="right">
              {navLink}
            </Tooltip>
          ) : (
            navLink
          )}
        </li>
      )
    }
    return elements
  }

  const desktopNavItems = buildNavElements(isCollapsed)
  const mobileNavItems = buildNavElements(false, () => setMobileMenuOpen(false))

  return (
    <div className={`app-shell ${isCollapsed ? 'is-collapsed' : ''}`}>
      {/* Desktop Navigation Rail */}
      <aside
        className={`navigation-rail ${isCollapsed ? 'is-collapsed' : ''}`}
        aria-label="CleverCrest navigation"
      >
        <div className="navigation-rail-header">
          <Link
            className="brand"
            to={routePaths.app}
            aria-label="CleverCrest Home"
          >
            <CrestMark
              size={isCollapsed ? 28 : 26}
              variant={isCollapsed ? 'mark' : 'lockup'}
            />
          </Link>
          {isCollapsed ? (
            <Tooltip content="Expand sidebar" position="right">
              <button
                type="button"
                className="navigation-collapse-toggle-btn"
                onClick={toggleSidebar}
                aria-label="Expand navigation sidebar"
                title="Expand navigation sidebar"
              >
                <PanelLeftOpen size={16} />
              </button>
            </Tooltip>
          ) : (
            <button
              type="button"
              className="navigation-collapse-toggle-btn"
              onClick={toggleSidebar}
              aria-label="Collapse navigation sidebar to rail"
              title="Collapse navigation sidebar"
            >
              <PanelLeftClose size={16} />
            </button>
          )}
        </div>

        <nav className="navigation-list" aria-label="Product modules">
          <ul>{desktopNavItems}</ul>
        </nav>
      </aside>

      {/* Mobile Drawer Backdrop */}
      {mobileMenuOpen && (
        <div
          className="mobile-nav-backdrop"
          onClick={() => setMobileMenuOpen(false)}
          aria-hidden="true"
        />
      )}

      {/* Mobile Drawer */}
      <aside
        className={`mobile-navigation-drawer ${mobileMenuOpen ? 'is-open' : ''}`}
        aria-label="Mobile navigation drawer"
        aria-hidden={!mobileMenuOpen}
      >
        <div className="mobile-drawer-header">
          <Link
            className="brand"
            to={routePaths.app}
            aria-label="CleverCrest"
            onClick={() => setMobileMenuOpen(false)}
          >
            <CrestMark size={26} variant="lockup" />
          </Link>
          <button
            type="button"
            className="mobile-drawer-close"
            aria-label="Close menu"
            onClick={() => setMobileMenuOpen(false)}
          >
            <X size={20} />
          </button>
        </div>
        <nav className="mobile-navigation-list" aria-label="Mobile product modules">
          <ul>{mobileNavItems}</ul>
        </nav>
      </aside>

      {/* Main Application Frame */}
      <div className="app-frame">
        <header className="app-header">
          <div className="app-header-left">
            <button
              type="button"
              className="mobile-menu-toggle"
              aria-label={mobileMenuOpen ? 'Close navigation menu' : 'Open navigation menu'}
              aria-expanded={mobileMenuOpen}
              onClick={() => setMobileMenuOpen(!mobileMenuOpen)}
            >
              {mobileMenuOpen ? <X size={20} /> : <Menu size={20} />}
            </button>

            {/* Organization Identity / Switcher */}
            <OrgSwitcher
              activeOrg={activeOrg}
              organizations={organizations}
              onSwitchOrg={handleOrgChange}
            />
          </div>

          <div className="app-header-actions">
            {/* Header Notification Popover */}
            <NotificationBellPopover organizationId={activeOrg?.id} />

            {/* Theme Toggle */}
            <ThemeToggle />

            {/* User Profile Dropdown */}
            <UserProfileMenu
              currentUser={currentUser}
              activeOrg={activeOrg}
              onLogout={handleLogout}
              isLoggingOut={isLoggingOut}
            />
          </div>
        </header>

        {/* Modernized Pending Invitations Banner */}
        {pendingInvitations.length > 0 && (
          <aside className="cc-pending-invitations-banner" aria-label="Pending invitations">
            {pendingInvitations.map((inv) => (
              <Alert
                key={inv.id}
                tone="info"
                title={`Invitation to join ${inv.organization_name}`}
                action={
                  <Button
                    size="sm"
                    variant="primary"
                    isLoading={acceptingInvId === inv.id}
                    onClick={() => void handleAcceptPending(inv.id)}
                  >
                    Accept invitation
                  </Button>
                }
              >
                You have an invitation to join <strong>{inv.organization_name}</strong> as <strong>{inv.role_name}</strong>.
                {inv.invited_by_email ? ` Invited by ${inv.invited_by_email}.` : ''}
              </Alert>
            ))}
          </aside>
        )}

        <main className="main-content">{children}</main>
      </div>
    </div>
  )
}
