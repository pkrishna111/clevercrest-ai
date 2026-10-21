import { useCallback, useEffect, useState, type PropsWithChildren, type ReactElement } from 'react'
import { Link, NavLink, useNavigate } from 'react-router-dom'
import { authenticatedNavigation, routePaths } from './router/routes'
import { useAuth } from './auth/useAuth'
import { CrestMark } from '../components/brand/CrestMark'
import { ThemeToggle } from '../components/theme/ThemeToggle'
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
  Settings,
  Menu,
  X,
} from 'lucide-react'
import {
  getOrganizations,
  resolveActiveOrganization,
  setActiveOrganizationId,
  type OrganizationMembershipSummary,
} from '../features/roles-permissions/rolesPermissionsApi'
import {
  getMyPendingInvitations,
  acceptInvitationById,
  type PendingUserInvitation,
} from '../features/members/membersApi'

const navItemPermissions: Record<string, string[]> = {
  [routePaths.approvalQueue]: ['documents.review', 'documents.approve', 'documents.manage'],
  [routePaths.processingJobs]: ['documents.view', 'documents.manage', 'documents.upload'],
  [routePaths.rolesPermissions]: ['roles.view', 'roles.manage'],
  [routePaths.auditLogs]: ['audit_logs.view'],
  [routePaths.members]: ['members.view', 'members.manage'],
  [routePaths.departments]: ['departments.view', 'departments.manage'],
  [routePaths.collections]: ['collections.view', 'collections.manage'],
  [routePaths.documents]: ['documents.view', 'documents.manage', 'documents.upload'],
  [routePaths.settings]: ['settings.view', 'settings.manage'],
  [routePaths.search]: ['documents.view', 'documents.manage'],
  [routePaths.aiAssistant]: ['documents.view', 'documents.manage'],
  [routePaths.accessRequests]: ['members.manage', 'organization.manage'],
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
    case routePaths.settings:
      return <Settings size={18} strokeWidth={2} />
    default:
      return null
  }
}

function isNavAllowed(path: string, activeOrg: OrganizationMembershipSummary | null): boolean {
  if (!activeOrg) return true
  // Owners and Admins have full access
  if (activeOrg.role_is_system && (activeOrg.role_name === 'owner' || activeOrg.role_name === 'admin')) {
    return true
  }
  const required = navItemPermissions[path]
  if (!required) return true
  const perms = activeOrg.permissions ?? []
  return required.some((p) => perms.includes(p))
}

export function AppShell({ children }: PropsWithChildren) {
  const navigate = useNavigate()
  const { currentUser, logout: authLogout } = useAuth()
  const [isLoggingOut, setIsLoggingOut] = useState(false)
  const [organizations, setOrganizations] = useState<OrganizationMembershipSummary[]>([])
  const [activeOrg, setActiveOrg] = useState<OrganizationMembershipSummary | null>(null)
  const [pendingInvitations, setPendingInvitations] = useState<PendingUserInvitation[]>([])
  const [acceptingInvId, setAcceptingInvId] = useState<string | null>(null)
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false)

  useEffect(() => {
    let cancelled = false
    void (async () => {
      const res = await getOrganizations()
      if (cancelled) return
      if (res.kind === 'success' && res.organizations.length > 0) {
        setOrganizations(res.organizations)
        setActiveOrg(resolveActiveOrganization(res.organizations) ?? null)
      } else if (res.kind === 'success' && res.organizations.length === 0) {
        const pendingRes = await getMyPendingInvitations()
        if (cancelled) return
        if (pendingRes.kind === 'success') {
          setPendingInvitations(pendingRes.invitations)
        }
      }
    })()
    return () => {
      cancelled = true
    }
  }, [])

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

  const buildNavElements = (onItemClick?: () => void) => {
    let lastGroup: string | null = null
    const elements: ReactElement[] = []
    for (const item of authenticatedNavigation) {
      if (!isNavAllowed(item.path, activeOrg)) {
        continue
      }
      if (item.eyebrow !== lastGroup) {
        elements.push(
          <li className="navigation-group" key={`group-${item.eyebrow}`}>
            <span className="navigation-group-label">{item.eyebrow}</span>
          </li>
        )
        lastGroup = item.eyebrow
      }
      elements.push(
        <li key={item.path}>
          <NavLink
            to={item.path}
            end={item.path !== routePaths.collections && item.path !== routePaths.documents}
            className={({ isActive }) => `navigation-item${isActive ? ' is-active' : ''}`}
            onClick={onItemClick}
          >
            {getNavIcon(item.path)}
            <span>{item.label}</span>
          </NavLink>
        </li>
      )
    }
    return elements
  }

  const navItems = buildNavElements()
  const mobileNavItems = buildNavElements(() => setMobileMenuOpen(false))

  return (
    <div className="app-shell">
      {/* Desktop Navigation Rail */}
      <aside className="navigation-rail" aria-label="CleverCrest navigation">
        <Link className="brand" to={routePaths.app} aria-label="CleverCrest">
          <CrestMark />
          <span>CleverCrest</span>
        </Link>
        <nav className="navigation-list" aria-label="Product modules">
          <ul>{navItems}</ul>
        </nav>
        <p className="navigation-caption">Crested Intelligence</p>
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
            <CrestMark />
            <span>CleverCrest</span>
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

      <div className="app-frame">
        <header className="app-header">
          <div className="app-header-left">
            <button
              type="button"
              className="mobile-menu-toggle"
              aria-label={mobileMenuOpen ? 'Close menu' : 'Open menu'}
              aria-expanded={mobileMenuOpen}
              onClick={() => setMobileMenuOpen(!mobileMenuOpen)}
            >
              {mobileMenuOpen ? <X size={20} /> : <Menu size={20} />}
            </button>
            <p className="eyebrow">
              {activeOrg ? `${activeOrg.name} · ${activeOrg.role_name}` : 'Product foundation'}
            </p>
            {currentUser && (
              <p className="app-header-user" aria-live="polite">
                Signed in as <span>{[currentUser.first_name, currentUser.last_name].filter(Boolean).join(' ').trim() || currentUser.email}</span>
              </p>
            )}
            {organizations.length > 1 && (
              <div className="app-header-org-switch" style={{ marginTop: '0.25rem' }}>
                <label htmlFor="active-org-select" className="members-sr-only">
                  Switch organization
                </label>
                <select
                  id="active-org-select"
                  value={activeOrg?.id ?? ''}
                  onChange={(e) => handleOrgChange(e.target.value)}
                  style={{
                    fontSize: '0.75rem',
                    padding: '0.15rem 0.4rem',
                    background: 'var(--color-surface, #1e1e24)',
                    color: 'var(--color-foreground, #f0f0f0)',
                    border: '1px solid var(--color-border, #333)',
                    borderRadius: '4px',
                  }}
                >
                  {organizations.map((org) => (
                    <option key={org.id} value={org.id}>
                      {org.name} ({org.role_name})
                    </option>
                  ))}
                </select>
              </div>
            )}
          </div>
          <div className="app-header-actions">
            <ThemeToggle />
            <button
              className="app-logout"
              type="button"
              onClick={handleLogout}
              disabled={isLoggingOut}
              aria-label="Sign out of CleverCrest"
            >
              {isLoggingOut ? 'Signing out…' : 'Sign out'}
            </button>
          </div>
        </header>

        {pendingInvitations.length > 0 && (
          <aside
            className="app-pending-invitations-banner"
            style={{
              padding: '1rem 1.5rem',
              background: 'var(--color-surface, #1e1e24)',
              borderBottom: '1px solid var(--color-border, #333)',
              display: 'flex',
              flexDirection: 'column',
              gap: '0.75rem',
            }}
            aria-label="Pending invitations"
          >
            {pendingInvitations.map((inv) => (
              <div
                key={inv.id}
                style={{
                  display: 'flex',
                  alignItems: 'center',
                  justifyContent: 'space-between',
                  gap: '1rem',
                  flexWrap: 'wrap',
                }}
              >
                <div>
                  <p style={{ margin: 0, fontWeight: 600, fontSize: '0.9rem' }}>
                    You have an invitation to join <strong>{inv.organization_name}</strong> as <strong>{inv.role_name}</strong>.
                  </p>
                  <p style={{ margin: '0.2rem 0 0', fontSize: '0.8rem', color: 'var(--color-muted, #888)' }}>
                    Invited by {inv.invited_by_email || 'an organization administrator'}.
                  </p>
                </div>
                <button
                  type="button"
                  className="members-button-primary"
                  onClick={() => void handleAcceptPending(inv.id)}
                  disabled={acceptingInvId === inv.id}
                  style={{ whiteSpace: 'nowrap', padding: '0.4rem 0.8rem', fontSize: '0.85rem' }}
                >
                  {acceptingInvId === inv.id ? 'Accepting…' : 'Accept invitation'}
                </button>
              </div>
            ))}
          </aside>
        )}
        <main className="main-content">{children}</main>
      </div>
    </div>
  )
}
