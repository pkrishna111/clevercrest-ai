import { useCallback, useEffect, useMemo, useState, type FormEvent } from 'react'
import {
  Building2,
  Shield,
  LogOut,
  Save,
  CheckCircle2,
  AlertTriangle,
  Copy,
  Check,
  Sun,
  Moon,
  Info,
} from 'lucide-react'
import { useAuth } from '../../app/auth/useAuth'
import { useTheme } from '../../app/theme/useTheme'
import { useToast } from '../../components/ui/useToast'
import { getOrganizations, resolveActiveOrganization } from '../members/membersApi'
import {
  type Organization,
  getOrganization,
  getOrganizationSettings,
  updateOrganization,
  updateOrganizationSettings,
  updateOrganizationStatus,
} from '../../app/organizations/organizationsApi'
import {
  PageContainer,
  PageHeader,
  SegmentedControl,
  Button,
  FormField,
  Input,
  Textarea,
  Select,
  StatusChip,
  Badge,
  Avatar,
  ConfirmationDialog,
  Alert,
  Skeleton,
} from '../../components/ui'

type SettingsTab = 'profile' | 'preferences' | 'personal' | 'account' | 'governance' | 'security'

type SettingsRenderState =
  | { kind: 'loading' }
  | { kind: 'forbidden'; message: string | null }
  | { kind: 'not_found' }
  | { kind: 'error' }
  | { kind: 'success' }

const TIMEZONE_OPTIONS = [
  { value: 'UTC', label: 'UTC — Coordinated Universal Time' },
  { value: 'America/New_York', label: 'America/New_York — Eastern Time (US & Canada)' },
  { value: 'America/Chicago', label: 'America/Chicago — Central Time (US & Canada)' },
  { value: 'America/Denver', label: 'America/Denver — Mountain Time (US & Canada)' },
  { value: 'America/Los_Angeles', label: 'America/Los_Angeles — Pacific Time (US & Canada)' },
  { value: 'Europe/London', label: 'Europe/London — Greenwich Mean Time / BST' },
  { value: 'Europe/Paris', label: 'Europe/Paris — Central European Time' },
  { value: 'Asia/Dubai', label: 'Asia/Dubai — Gulf Standard Time' },
  { value: 'Asia/Kolkata', label: 'Asia/Kolkata — India Standard Time' },
  { value: 'Asia/Singapore', label: 'Asia/Singapore — Singapore / Hong Kong Time' },
  { value: 'Asia/Tokyo', label: 'Asia/Tokyo — Japan Standard Time' },
  { value: 'Australia/Sydney', label: 'Australia/Sydney — Australian Eastern Time' },
]

const LOCALE_OPTIONS = [
  { value: 'en', label: 'English (Default / Universal)' },
  { value: 'en-US', label: 'English (United States)' },
  { value: 'en-GB', label: 'English (United Kingdom)' },
  { value: 'en-CA', label: 'English (Canada)' },
  { value: 'en-AU', label: 'English (Australia)' },
]

export function SettingsPage() {
  const toast = useToast()
  const { currentUser, logout } = useAuth()
  const { theme, toggleTheme } = useTheme()

  const [activeTab, setActiveTab] = useState<SettingsTab>('profile')
  const [state, setState] = useState<SettingsRenderState>({ kind: 'loading' })

  // Organization data
  const [organization, setOrganization] = useState<Organization | null>(null)
  const [organizationId, setOrganizationId] = useState<string | null>(null)
  const [userRoleName, setUserRoleName] = useState<string>('')
  const [isOwner, setIsOwner] = useState(false)
  const [canManageOrg, setCanManageOrg] = useState(false)

  // Profile Form state
  const [name, setName] = useState('')
  const [description, setDescription] = useState('')
  const [logoUrl, setLogoUrl] = useState('')
  const [savingProfile, setSavingProfile] = useState(false)
  const [profileErrors, setProfileErrors] = useState<Record<string, string>>({})

  // Preferences Form state
  const [timezone, setTimezone] = useState('UTC')
  const [locale, setLocale] = useState('en')
  const [savingPreferences, setSavingPreferences] = useState(false)

  // Governance state
  const [pendingLifecycleStatus, setPendingLifecycleStatus] = useState<'suspended' | 'inactive' | 'active' | null>(null)
  const [changingStatus, setChangingStatus] = useState(false)

  // Security state
  const [showSignoutDialog, setShowSignoutDialog] = useState(false)

  // Copied slug indicator
  const [copiedSlug, setCopiedSlug] = useState(false)

  const loadData = useCallback(async () => {
    try {
      const orgsRes = await getOrganizations()
      if (orgsRes.kind !== 'success') {
        setState({ kind: 'error' })
        return
      }

      const activeOrg = resolveActiveOrganization(orgsRes.organizations)
      if (!activeOrg) {
        setState({ kind: 'not_found' })
        return
      }

      setOrganizationId(activeOrg.id)
      setUserRoleName(activeOrg.role_name)

      const perms = activeOrg.permissions ?? []
      const ownerFlag = activeOrg.role_is_system && activeOrg.role_name === 'owner'
      const manageFlag = perms.includes('organization.manage') || ownerFlag

      setIsOwner(ownerFlag)
      setCanManageOrg(manageFlag)

      const [orgResult, settingsResult] = await Promise.all([
        getOrganization(activeOrg.id),
        getOrganizationSettings(activeOrg.id),
      ])

      if (orgResult.kind === 'forbidden') {
        setState({ kind: 'forbidden', message: orgResult.message })
        return
      }

      if (orgResult.kind === 'not_found') {
        setState({ kind: 'not_found' })
        return
      }

      if (orgResult.kind !== 'success') {
        setState({ kind: 'error' })
        return
      }

      setOrganization(orgResult.organization)
      setName(orgResult.organization.name || '')
      setDescription(orgResult.organization.description || '')
      setLogoUrl(orgResult.organization.logo_url || '')

      if (settingsResult.kind === 'success' && settingsResult.settings) {
        if (typeof settingsResult.settings.timezone === 'string') {
          setTimezone(settingsResult.settings.timezone)
        }
        if (typeof settingsResult.settings.locale === 'string') {
          setLocale(settingsResult.settings.locale)
        }
      }

      setState({ kind: 'success' })
    } catch {
      setState({ kind: 'error' })
    }
  }, [])

  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect
    void loadData()
  }, [loadData])

  // Profile Save
  const handleProfileSave = async (e?: FormEvent) => {
    if (e) e.preventDefault()
    if (!organizationId || !canManageOrg) return

    const errors: Record<string, string> = {}
    if (!name.trim()) {
      errors.name = 'Organization name cannot be empty.'
    }
    if (name.trim().length > 255) {
      errors.name = 'Organization name cannot exceed 255 characters.'
    }
    if (logoUrl.trim() && logoUrl.trim().length > 500) {
      errors.logoUrl = 'Logo URL cannot exceed 500 characters.'
    }

    if (Object.keys(errors).length > 0) {
      setProfileErrors(errors)
      return
    }
    setProfileErrors({})

    setSavingProfile(true)
    try {
      const result = await updateOrganization(organizationId, {
        name: name.trim(),
        description: description.trim() || null,
        logo_url: logoUrl.trim() || null,
      })

      if (result.kind === 'success') {
        setOrganization(result.organization)
        setName(result.organization.name)
        setDescription(result.organization.description || '')
        setLogoUrl(result.organization.logo_url || '')
        toast.success('Organization profile updated successfully.')
      } else if (result.kind === 'forbidden') {
        toast.error(result.message || 'You lack permission to update the organization profile.')
      } else if (result.kind === 'validation') {
        toast.error(result.message || 'Validation error while saving profile.')
      } else {
        toast.error('Could not update the organization profile.')
      }
    } catch {
      toast.error('Network error while saving profile.')
    } finally {
      setSavingProfile(false)
    }
  }

  // Preferences Save
  const handlePreferencesSave = async (e?: FormEvent) => {
    if (e) e.preventDefault()
    if (!organizationId || !canManageOrg) return

    setSavingPreferences(true)
    try {
      const result = await updateOrganizationSettings(organizationId, {
        timezone,
        locale,
      })

      if (result.kind === 'success') {
        toast.success('Organization preferences saved.')
      } else if (result.kind === 'forbidden') {
        toast.error(result.message || 'You lack permission to update organization preferences.')
      } else {
        toast.error('Could not save organization preferences.')
      }
    } catch {
      toast.error('Network error while saving organization preferences.')
    } finally {
      setSavingPreferences(false)
    }
  }

  // Lifecycle Status Transition
  const handleConfirmLifecycleStatus = async () => {
    if (!organizationId || !pendingLifecycleStatus || !isOwner) return

    setChangingStatus(true)
    try {
      const result = await updateOrganizationStatus(organizationId, pendingLifecycleStatus)
      if (result.kind === 'success') {
        setOrganization(result.organization)
        toast.success(`Organization status changed to ${result.organization.status}.`)
      } else if (result.kind === 'forbidden') {
        toast.error(result.message || 'Forbidden from changing organization status.')
      } else {
        toast.error('Could not change organization status.')
      }
    } catch {
      toast.error('Network error during organization status transition.')
    } finally {
      setChangingStatus(false)
      setPendingLifecycleStatus(null)
    }
  }

  // Copy Slug
  const handleCopySlug = () => {
    if (organization?.slug) {
      void navigator.clipboard.writeText(organization.slug)
      setCopiedSlug(true)
      setTimeout(() => setCopiedSlug(false), 2000)
    }
  }

  // Profile dirty check
  const isProfileDirty = useMemo(() => {
    if (!organization) return false
    return (
      name.trim() !== (organization.name || '').trim() ||
      description.trim() !== (organization.description || '').trim() ||
      logoUrl.trim() !== (organization.logo_url || '').trim()
    )
  }, [organization, name, description, logoUrl])

  // Navigation tabs definition
  const tabOptions = useMemo(() => {
    const list: { value: SettingsTab; label: string }[] = [
      { value: 'profile', label: 'Organization Profile' },
      { value: 'preferences', label: 'Organization Preferences' },
      { value: 'personal', label: 'Personal Preferences' },
      { value: 'account', label: 'Account & Identity' },
    ]
    if (isOwner) {
      list.push({ value: 'governance', label: 'Organization Governance' })
    }
    list.push({ value: 'security', label: 'Security & Session' })
    return list
  }, [isOwner])

  return (
    <PageContainer>
      <PageHeader
        eyebrow="System Configuration"
        title="Settings"
        description="Organization profile, regional preferences, theme mode, and personal account management."
      />

      {state.kind === 'loading' && (
        <div style={{ display: 'flex', flexDirection: 'column', gap: 'var(--space-4)' }}>
          <Skeleton height="3.5rem" />
          <Skeleton height="18rem" />
        </div>
      )}

      {state.kind === 'error' && (
        <Alert
          tone="error"
          title="Settings Unavailable"
          action={
            <Button variant="outline" size="sm" onClick={() => void loadData()}>
              Try Again
            </Button>
          }
        >
          Could not load the settings workspace. Please check your connection or sign in again.
        </Alert>
      )}

      {state.kind === 'forbidden' && (
        <Alert tone="warning" title="Access Restricted">
          {state.message || 'You do not have permission to view organization settings.'}
        </Alert>
      )}

      {state.kind === 'success' && organization && (
        <div style={{ display: 'flex', flexDirection: 'column', gap: 'var(--space-6)' }}>
          {/* Workspace Tab Navigation */}
          <div style={{ overflowX: 'auto', paddingBottom: '0.25rem' }}>
            <SegmentedControl
              options={tabOptions}
              value={activeTab}
              onChange={(val) => setActiveTab(val as SettingsTab)}
              size="md"
            />
          </div>

          {/* TAB 1: Organization Profile */}
          {activeTab === 'profile' && (
            <div
              style={{
                display: 'flex',
                flexDirection: 'column',
                gap: 'var(--space-5)',
                backgroundColor: 'var(--color-surface)',
                border: '1px solid var(--color-border)',
                borderRadius: 'var(--radius-card)',
                padding: 'var(--space-6)',
                boxShadow: 'var(--shadow-soft)',
              }}
            >
              <div>
                <h2 style={{ margin: 0, fontSize: 'var(--font-size-section-title)', fontWeight: 600, color: 'var(--color-ink)' }}>
                  Organization Profile
                </h2>
                <p style={{ margin: '0.25rem 0 0', color: 'var(--color-muted)', fontSize: 'var(--font-size-body)' }}>
                  Core public metadata and branding attributes for this organization.
                </p>
              </div>

              {!canManageOrg && (
                <div
                  style={{
                    display: 'flex',
                    alignItems: 'center',
                    gap: 'var(--space-2)',
                    padding: 'var(--space-3) var(--space-4)',
                    borderRadius: 'var(--radius-button)',
                    backgroundColor: 'var(--color-surface-secondary)',
                    border: '1px solid var(--color-border)',
                    fontSize: 'var(--font-size-metadata)',
                    color: 'var(--color-muted)',
                  }}
                >
                  <Info size={16} style={{ color: 'var(--color-sage)', flexShrink: 0 }} />
                  <span>
                    Viewing in read-only mode. Editing organization profile requires the <code>organization.manage</code> permission.
                  </span>
                </div>
              )}

              {/* Read-Only System Metadata Grid */}
              <div
                style={{
                  display: 'grid',
                  gridTemplateColumns: 'repeat(auto-fit, minmax(200px, 1fr))',
                  gap: 'var(--space-3)',
                  padding: 'var(--space-4)',
                  borderRadius: 'var(--radius-card)',
                  backgroundColor: 'var(--color-surface-secondary)',
                  border: '1px solid var(--color-border)',
                }}
              >
                <div>
                  <span style={{ fontSize: '0.75rem', color: 'var(--color-muted)', textTransform: 'uppercase', letterSpacing: '0.04em' }}>
                    Organization ID
                  </span>
                  <div style={{ fontFamily: 'monospace', fontSize: '0.8125rem', color: 'var(--color-ink)', marginTop: '0.25rem', overflowWrap: 'anywhere' }}>
                    {organization.id}
                  </div>
                </div>

                <div>
                  <span style={{ fontSize: '0.75rem', color: 'var(--color-muted)', textTransform: 'uppercase', letterSpacing: '0.04em' }}>
                    Slug Identifier
                  </span>
                  <div style={{ display: 'flex', alignItems: 'center', gap: 'var(--space-2)', marginTop: '0.25rem' }}>
                    <code style={{ fontSize: '0.8125rem', color: 'var(--color-brand-strong)' }}>{organization.slug}</code>
                    <button
                      type="button"
                      onClick={handleCopySlug}
                      style={{ background: 'none', border: 'none', padding: '2px', cursor: 'pointer', color: 'var(--color-muted)' }}
                      title="Copy slug"
                      aria-label="Copy slug"
                    >
                      {copiedSlug ? <Check size={14} style={{ color: 'var(--color-success)' }} /> : <Copy size={14} />}
                    </button>
                  </div>
                </div>

                <div>
                  <span style={{ fontSize: '0.75rem', color: 'var(--color-muted)', textTransform: 'uppercase', letterSpacing: '0.04em' }}>
                    Lifecycle Status
                  </span>
                  <div style={{ marginTop: '0.25rem' }}>
                    <StatusChip status={organization.status} />
                  </div>
                </div>

                <div>
                  <span style={{ fontSize: '0.75rem', color: 'var(--color-muted)', textTransform: 'uppercase', letterSpacing: '0.04em' }}>
                    Created Date
                  </span>
                  <div style={{ fontSize: '0.8125rem', color: 'var(--color-ink)', marginTop: '0.25rem' }}>
                    {new Date(organization.created_at).toLocaleDateString(undefined, { dateStyle: 'medium' })}
                  </div>
                </div>
              </div>

              {/* Form Controls */}
              <form onSubmit={handleProfileSave} style={{ display: 'flex', flexDirection: 'column', gap: 'var(--space-4)' }}>
                <FormField
                  label="Organization Name"
                  htmlFor="org-name-input"
                  error={profileErrors.name}
                  hint="The authoritative display name of the tenant."
                  required
                >
                  <Input
                    id="org-name-input"
                    value={name}
                    onChange={(e) => setName(e.target.value)}
                    disabled={!canManageOrg || savingProfile}
                    maxLength={255}
                    placeholder="e.g. Crestline Technologies"
                  />
                </FormField>

                <FormField
                  label="Description"
                  htmlFor="org-description-input"
                  hint="A summary of the organization, purpose, or departmental scope."
                >
                  <Textarea
                    id="org-description-input"
                    value={description}
                    onChange={(e) => setDescription(e.target.value)}
                    disabled={!canManageOrg || savingProfile}
                    rows={3}
                    placeholder="Enter organization bio or description…"
                  />
                </FormField>

                <div style={{ display: 'flex', flexDirection: 'column', gap: 'var(--space-2)' }}>
                  <FormField
                    label="Organization Logo URL"
                    htmlFor="org-logo-input"
                    error={profileErrors.logoUrl}
                    hint="A public HTTPS link to your organization's logo image."
                  >
                    <Input
                      id="org-logo-input"
                      value={logoUrl}
                      onChange={(e) => setLogoUrl(e.target.value)}
                      disabled={!canManageOrg || savingProfile}
                      maxLength={500}
                      placeholder="https://example.com/logo.png"
                    />
                  </FormField>

                  {/* Logo Preview Box */}
                  <div style={{ display: 'flex', alignItems: 'center', gap: 'var(--space-3)', marginTop: '0.25rem' }}>
                    <div
                      style={{
                        width: '3.5rem',
                        height: '3.5rem',
                        borderRadius: 'var(--radius-button)',
                        border: '1px solid var(--color-border)',
                        backgroundColor: 'var(--color-surface-secondary)',
                        display: 'flex',
                        alignItems: 'center',
                        justifyContent: 'center',
                        overflow: 'hidden',
                        flexShrink: 0,
                      }}
                    >
                      {logoUrl.trim() ? (
                        <img
                          src={logoUrl.trim()}
                          alt="Organization Logo Preview"
                          style={{ width: '100%', height: '100%', objectFit: 'contain' }}
                          onError={(e) => {
                            ;(e.target as HTMLElement).style.display = 'none'
                          }}
                        />
                      ) : (
                        <Building2 size={24} style={{ color: 'var(--color-muted)' }} />
                      )}
                    </div>
                    <span style={{ fontSize: '0.75rem', color: 'var(--color-muted)' }}>
                      {logoUrl.trim() ? 'Logo preview (HTTPS public asset)' : 'No logo URL currently configured.'}
                    </span>
                  </div>
                </div>

                {canManageOrg && (
                  <div style={{ display: 'flex', justifyContent: 'flex-end', marginTop: 'var(--space-3)' }}>
                    <Button
                      type="submit"
                      variant="primary"
                      disabled={!isProfileDirty || savingProfile}
                      iconLeft={<Save size={16} />}
                    >
                      {savingProfile ? 'Saving profile…' : 'Save Profile'}
                    </Button>
                  </div>
                )}
              </form>
            </div>
          )}

          {/* TAB 2: Organization Preferences */}
          {activeTab === 'preferences' && (
            <div
              style={{
                display: 'flex',
                flexDirection: 'column',
                gap: 'var(--space-5)',
                backgroundColor: 'var(--color-surface)',
                border: '1px solid var(--color-border)',
                borderRadius: 'var(--radius-card)',
                padding: 'var(--space-6)',
                boxShadow: 'var(--shadow-soft)',
              }}
            >
              <div>
                <h2 style={{ margin: 0, fontSize: 'var(--font-size-section-title)', fontWeight: 600, color: 'var(--color-ink)' }}>
                  Organization Preferences
                </h2>
                <p style={{ margin: '0.25rem 0 0', color: 'var(--color-muted)', fontSize: 'var(--font-size-body)' }}>
                  Configure regional and localization defaults applied across this tenant.
                </p>
              </div>

              {!canManageOrg && (
                <div
                  style={{
                    display: 'flex',
                    alignItems: 'center',
                    gap: 'var(--space-2)',
                    padding: 'var(--space-3) var(--space-4)',
                    borderRadius: 'var(--radius-button)',
                    backgroundColor: 'var(--color-surface-secondary)',
                    border: '1px solid var(--color-border)',
                    fontSize: 'var(--font-size-metadata)',
                    color: 'var(--color-muted)',
                  }}
                >
                  <Info size={16} style={{ color: 'var(--color-sage)', flexShrink: 0 }} />
                  <span>
                    Viewing in read-only mode. Updating organization preferences requires the <code>organization.manage</code> permission.
                  </span>
                </div>
              )}

              <form onSubmit={handlePreferencesSave} style={{ display: 'flex', flexDirection: 'column', gap: 'var(--space-4)' }}>
                <FormField
                  label="Default Organization Timezone"
                  htmlFor="org-timezone-select"
                  hint="Used for scheduling, processing timestamps, and reporting events."
                >
                  <Select
                    id="org-timezone-select"
                    value={timezone}
                    onChange={(e) => setTimezone(e.target.value)}
                    options={TIMEZONE_OPTIONS}
                    disabled={!canManageOrg || savingPreferences}
                  />
                </FormField>

                <FormField
                  label="Default Language & Locale"
                  htmlFor="org-locale-select"
                  hint="Sets standard numerical, date, and currency conventions for organization reports."
                >
                  <Select
                    id="org-locale-select"
                    value={locale}
                    onChange={(e) => setLocale(e.target.value)}
                    options={LOCALE_OPTIONS}
                    disabled={!canManageOrg || savingPreferences}
                  />
                </FormField>

                {canManageOrg && (
                  <div style={{ display: 'flex', justifyContent: 'flex-end', marginTop: 'var(--space-3)' }}>
                    <Button
                      type="submit"
                      variant="primary"
                      disabled={savingPreferences}
                      iconLeft={<Save size={16} />}
                    >
                      {savingPreferences ? 'Saving preferences…' : 'Save Preferences'}
                    </Button>
                  </div>
                )}
              </form>
            </div>
          )}

          {/* TAB 3: Personal Preferences */}
          {activeTab === 'personal' && (
            <div
              style={{
                display: 'flex',
                flexDirection: 'column',
                gap: 'var(--space-5)',
                backgroundColor: 'var(--color-surface)',
                border: '1px solid var(--color-border)',
                borderRadius: 'var(--radius-card)',
                padding: 'var(--space-6)',
                boxShadow: 'var(--shadow-soft)',
              }}
            >
              <div>
                <h2 style={{ margin: 0, fontSize: 'var(--font-size-section-title)', fontWeight: 600, color: 'var(--color-ink)' }}>
                  Personal Preferences
                </h2>
                <p style={{ margin: '0.25rem 0 0', color: 'var(--color-muted)', fontSize: 'var(--font-size-body)' }}>
                  Visual theme and presentation preferences stored for your device session.
                </p>
              </div>

              {/* Theme Mode Selection Cards */}
              <div style={{ display: 'flex', flexDirection: 'column', gap: 'var(--space-3)' }}>
                <span style={{ fontSize: 'var(--font-size-body)', fontWeight: 600, color: 'var(--color-ink)' }}>
                  Theme Mode
                </span>
                <p style={{ margin: 0, color: 'var(--color-muted)', fontSize: 'var(--font-size-metadata)' }}>
                  CleverCrest offers two carefully balanced visual identities.
                </p>

                <div
                  style={{
                    display: 'grid',
                    gridTemplateColumns: 'repeat(auto-fit, minmax(240px, 1fr))',
                    gap: 'var(--space-4)',
                    marginTop: 'var(--space-2)',
                  }}
                >
                  {/* Light Theme Card */}
                  <button
                    type="button"
                    onClick={() => {
                      if (theme !== 'light') toggleTheme()
                    }}
                    style={{
                      display: 'flex',
                      flexDirection: 'column',
                      gap: 'var(--space-3)',
                      padding: 'var(--space-4)',
                      borderRadius: 'var(--radius-card)',
                      backgroundColor: '#fbfaf8',
                      border: theme === 'light' ? '2px solid var(--color-brand)' : '1px solid var(--color-border)',
                      boxShadow: theme === 'light' ? '0 0 0 1px var(--color-brand)' : 'var(--shadow-soft)',
                      cursor: 'pointer',
                      textAlign: 'left',
                      color: '#1e2420',
                    }}
                  >
                    <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', width: '100%' }}>
                      <div style={{ display: 'flex', alignItems: 'center', gap: 'var(--space-2)' }}>
                        <Sun size={18} style={{ color: 'var(--color-brand)' }} />
                        <span style={{ fontWeight: 600, fontSize: 'var(--font-size-body)' }}>Light Theme</span>
                      </div>
                      {theme === 'light' && (
                        <CheckCircle2 size={18} style={{ color: 'var(--color-brand)' }} />
                      )}
                    </div>
                    <p style={{ margin: 0, fontSize: 'var(--font-size-metadata)', color: '#68736b', lineHeight: 1.4 }}>
                      Warm stone canvas with sage accents and crisp high-contrast typography.
                    </p>
                  </button>

                  {/* Dark Theme Card */}
                  <button
                    type="button"
                    onClick={() => {
                      if (theme !== 'dark') toggleTheme()
                    }}
                    style={{
                      display: 'flex',
                      flexDirection: 'column',
                      gap: 'var(--space-3)',
                      padding: 'var(--space-4)',
                      borderRadius: 'var(--radius-card)',
                      backgroundColor: '#121714',
                      border: theme === 'dark' ? '2px solid var(--color-brand)' : '1px solid var(--color-border)',
                      boxShadow: theme === 'dark' ? '0 0 0 1px var(--color-brand)' : 'var(--shadow-soft)',
                      cursor: 'pointer',
                      textAlign: 'left',
                      color: '#e4eae5',
                    }}
                  >
                    <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', width: '100%' }}>
                      <div style={{ display: 'flex', alignItems: 'center', gap: 'var(--space-2)' }}>
                        <Moon size={18} style={{ color: 'var(--color-brand)' }} />
                        <span style={{ fontWeight: 600, fontSize: 'var(--font-size-body)' }}>Dark Theme</span>
                      </div>
                      {theme === 'dark' && (
                        <CheckCircle2 size={18} style={{ color: 'var(--color-brand)' }} />
                      )}
                    </div>
                    <p style={{ margin: 0, fontSize: 'var(--font-size-metadata)', color: '#8d9c91', lineHeight: 1.4 }}>
                      Deep charcoal-green surfaces engineered for prolonged operational focus.
                    </p>
                  </button>
                </div>
              </div>
            </div>
          )}

          {/* TAB 4: Account & Identity */}
          {activeTab === 'account' && (
            <div
              style={{
                display: 'flex',
                flexDirection: 'column',
                gap: 'var(--space-5)',
                backgroundColor: 'var(--color-surface)',
                border: '1px solid var(--color-border)',
                borderRadius: 'var(--radius-card)',
                padding: 'var(--space-6)',
                boxShadow: 'var(--shadow-soft)',
              }}
            >
              <div>
                <h2 style={{ margin: 0, fontSize: 'var(--font-size-section-title)', fontWeight: 600, color: 'var(--color-ink)' }}>
                  Account & Identity
                </h2>
                <p style={{ margin: '0.25rem 0 0', color: 'var(--color-muted)', fontSize: 'var(--font-size-body)' }}>
                  Personal profile details and account verification status for the signed-in user.
                </p>
              </div>

              {currentUser && (
                <div style={{ display: 'flex', flexDirection: 'column', gap: 'var(--space-4)' }}>
                  {/* User Profile Header Box */}
                  <div
                    style={{
                      display: 'flex',
                      alignItems: 'center',
                      gap: 'var(--space-4)',
                      padding: 'var(--space-4)',
                      borderRadius: 'var(--radius-card)',
                      backgroundColor: 'var(--color-surface-secondary)',
                      border: '1px solid var(--color-border)',
                      flexWrap: 'wrap',
                    }}
                  >
                    <Avatar
                      name={`${currentUser.first_name || ''} ${currentUser.last_name || ''}`.trim() || currentUser.email}
                      size="lg"
                    />

                    <div>
                      <div style={{ fontSize: 'var(--font-size-section-title)', fontWeight: 600, color: 'var(--color-ink)' }}>
                        {currentUser.first_name} {currentUser.last_name}
                      </div>
                      <div style={{ fontSize: 'var(--font-size-body)', color: 'var(--color-muted)' }}>
                        {currentUser.email}
                      </div>
                    </div>

                    <div style={{ display: 'flex', alignItems: 'center', gap: 'var(--space-2)', marginLeft: 'auto', flexWrap: 'wrap' }}>
                      <StatusChip status={currentUser.is_email_verified ? 'verified' : 'unverified'} />
                      <StatusChip status={currentUser.status} />
                    </div>
                  </div>

                  {/* Metadata fields */}
                  <div
                    style={{
                      display: 'grid',
                      gridTemplateColumns: 'repeat(auto-fit, minmax(220px, 1fr))',
                      gap: 'var(--space-3)',
                      padding: 'var(--space-4)',
                      borderRadius: 'var(--radius-card)',
                      backgroundColor: 'var(--color-surface)',
                      border: '1px solid var(--color-border)',
                    }}
                  >
                    <div>
                      <span style={{ fontSize: '0.75rem', color: 'var(--color-muted)', textTransform: 'uppercase', letterSpacing: '0.04em' }}>
                        User Account ID
                      </span>
                      <div style={{ fontFamily: 'monospace', fontSize: '0.8125rem', color: 'var(--color-ink)', marginTop: '0.25rem' }}>
                        {currentUser.id}
                      </div>
                    </div>

                    <div>
                      <span style={{ fontSize: '0.75rem', color: 'var(--color-muted)', textTransform: 'uppercase', letterSpacing: '0.04em' }}>
                        Verified Email
                      </span>
                      <div style={{ fontSize: '0.8125rem', color: 'var(--color-ink)', marginTop: '0.25rem' }}>
                        {currentUser.email}
                      </div>
                    </div>

                    <div>
                      <span style={{ fontSize: '0.75rem', color: 'var(--color-muted)', textTransform: 'uppercase', letterSpacing: '0.04em' }}>
                        Active Organization Role
                      </span>
                      <div style={{ marginTop: '0.25rem' }}>
                        <Badge tone="brand" variant="outline" size="sm">
                          {userRoleName}
                        </Badge>
                      </div>
                    </div>
                  </div>
                </div>
              )}
            </div>
          )}

          {/* TAB 5: Organization Governance (Owner Only) */}
          {activeTab === 'governance' && isOwner && (
            <div
              style={{
                display: 'flex',
                flexDirection: 'column',
                gap: 'var(--space-5)',
                backgroundColor: 'var(--color-surface)',
                border: '1px solid var(--color-border)',
                borderRadius: 'var(--radius-card)',
                padding: 'var(--space-6)',
                boxShadow: 'var(--shadow-soft)',
              }}
            >
              <div>
                <h2 style={{ margin: 0, fontSize: 'var(--font-size-section-title)', fontWeight: 600, color: 'var(--color-ink)' }}>
                  Organization Governance
                </h2>
                <p style={{ margin: '0.25rem 0 0', color: 'var(--color-muted)', fontSize: 'var(--font-size-body)' }}>
                  Manage the lifecycle state of this organization. These controls are strictly reserved for organization owners.
                </p>
              </div>

              {/* Status warning box */}
              <div
                style={{
                  display: 'flex',
                  alignItems: 'flex-start',
                  gap: 'var(--space-3)',
                  padding: 'var(--space-4)',
                  borderRadius: 'var(--radius-card)',
                  backgroundColor: 'color-mix(in srgb, var(--color-critical) 8%, var(--color-surface))',
                  border: '1px solid color-mix(in srgb, var(--color-critical) 30%, var(--color-border))',
                }}
              >
                <AlertTriangle size={20} style={{ color: 'var(--color-critical)', flexShrink: 0, marginTop: '2px' }} />
                <div>
                  <h4 style={{ margin: 0, fontSize: 'var(--font-size-body)', fontWeight: 600, color: 'var(--color-critical)' }}>
                    Critical Lifecycle Boundaries
                  </h4>
                  <p style={{ margin: '0.25rem 0 0', fontSize: 'var(--font-size-metadata)', color: 'var(--color-text)', lineHeight: 1.5 }}>
                    Suspending or deactivating this organization immediately locks access for all team members, prevents document uploads and AI orchestration, and suspends public invitations until reactivated.
                  </p>
                </div>
              </div>

              <div style={{ display: 'flex', alignItems: 'center', gap: 'var(--space-3)', flexWrap: 'wrap' }}>
                <span style={{ fontSize: 'var(--font-size-body)', fontWeight: 600, color: 'var(--color-ink)' }}>
                  Current Lifecycle State:
                </span>
                <StatusChip status={organization.status} />
              </div>

              {/* Lifecycle Actions */}
              <div style={{ display: 'flex', gap: 'var(--space-3)', flexWrap: 'wrap', marginTop: 'var(--space-2)' }}>
                {organization.status === 'active' ? (
                  <>
                    <Button
                      variant="outline"
                      onClick={() => setPendingLifecycleStatus('suspended')}
                      disabled={changingStatus}
                    >
                      Suspend Organization
                    </Button>
                    <Button
                      variant="danger"
                      onClick={() => setPendingLifecycleStatus('inactive')}
                      disabled={changingStatus}
                    >
                      Deactivate Organization
                    </Button>
                  </>
                ) : (
                  <Button
                    variant="primary"
                    onClick={() => setPendingLifecycleStatus('active')}
                    disabled={changingStatus}
                  >
                    Reactivate Organization
                  </Button>
                )}
              </div>
            </div>
          )}

          {/* TAB 6: Security & Session */}
          {activeTab === 'security' && (
            <div
              style={{
                display: 'flex',
                flexDirection: 'column',
                gap: 'var(--space-5)',
                backgroundColor: 'var(--color-surface)',
                border: '1px solid var(--color-border)',
                borderRadius: 'var(--radius-card)',
                padding: 'var(--space-6)',
                boxShadow: 'var(--shadow-soft)',
              }}
            >
              <div>
                <h2 style={{ margin: 0, fontSize: 'var(--font-size-section-title)', fontWeight: 600, color: 'var(--color-ink)' }}>
                  Security & Session
                </h2>
                <p style={{ margin: '0.25rem 0 0', color: 'var(--color-muted)', fontSize: 'var(--font-size-body)' }}>
                  Inspect your active cryptographic session and terminate access on this device.
                </p>
              </div>

              <div
                style={{
                  display: 'grid',
                  gridTemplateColumns: 'repeat(auto-fit, minmax(220px, 1fr))',
                  gap: 'var(--space-4)',
                  padding: 'var(--space-4)',
                  borderRadius: 'var(--radius-card)',
                  backgroundColor: 'var(--color-surface-secondary)',
                  border: '1px solid var(--color-border)',
                }}
              >
                <div>
                  <span style={{ fontSize: '0.75rem', color: 'var(--color-muted)', textTransform: 'uppercase', letterSpacing: '0.04em' }}>
                    Authenticated Identity
                  </span>
                  <div style={{ fontSize: '0.875rem', fontWeight: 600, color: 'var(--color-ink)', marginTop: '0.25rem' }}>
                    {currentUser?.email}
                  </div>
                </div>

                <div>
                  <span style={{ fontSize: '0.75rem', color: 'var(--color-muted)', textTransform: 'uppercase', letterSpacing: '0.04em' }}>
                    Tenant Context
                  </span>
                  <div style={{ fontSize: '0.875rem', fontWeight: 600, color: 'var(--color-ink)', marginTop: '0.25rem' }}>
                    {organization.name}
                  </div>
                </div>

                <div>
                  <span style={{ fontSize: '0.75rem', color: 'var(--color-muted)', textTransform: 'uppercase', letterSpacing: '0.04em' }}>
                    Session Security
                  </span>
                  <div style={{ fontSize: '0.8125rem', color: 'var(--color-success)', marginTop: '0.25rem', display: 'flex', alignItems: 'center', gap: '0.25rem' }}>
                    <Shield size={14} />
                    <span>HttpOnly Cookie Session (Secure)</span>
                  </div>
                </div>
              </div>

              {/* Sign out section */}
              <div
                style={{
                  display: 'flex',
                  alignItems: 'center',
                  justifyContent: 'space-between',
                  padding: 'var(--space-4)',
                  borderRadius: 'var(--radius-card)',
                  border: '1px solid var(--color-border)',
                  backgroundColor: 'var(--color-surface)',
                  flexWrap: 'wrap',
                  gap: 'var(--space-3)',
                }}
              >
                <div>
                  <h4 style={{ margin: 0, fontSize: 'var(--font-size-body)', fontWeight: 600, color: 'var(--color-ink)' }}>
                    Terminate Active Session
                  </h4>
                  <p style={{ margin: '0.125rem 0 0', fontSize: 'var(--font-size-metadata)', color: 'var(--color-muted)' }}>
                    Clears the authentication token on this device. You will need to sign in again to access the platform.
                  </p>
                </div>

                <Button
                  variant="danger"
                  iconLeft={<LogOut size={16} />}
                  onClick={() => setShowSignoutDialog(true)}
                >
                  Sign Out
                </Button>
              </div>
            </div>
          )}

          {/* Lifecycle Status Confirmation Dialog */}
          <ConfirmationDialog
            isOpen={pendingLifecycleStatus !== null}
            onClose={() => setPendingLifecycleStatus(null)}
            onConfirm={handleConfirmLifecycleStatus}
            isLoading={changingStatus}
            title={
              pendingLifecycleStatus === 'active'
                ? 'Reactivate Organization'
                : pendingLifecycleStatus === 'suspended'
                  ? 'Suspend Organization'
                  : 'Deactivate Organization'
            }
            message={
              pendingLifecycleStatus === 'active'
                ? `Restore active platform access for ${organization.name}? All active members will regain access immediately.`
                : pendingLifecycleStatus === 'suspended'
                  ? `Are you sure you want to suspend ${organization.name}? All members will immediately lose platform access until reactivated.`
                  : `Are you sure you want to deactivate ${organization.name}? Access will be disabled for all users and services.`
            }
            confirmLabel={
              pendingLifecycleStatus === 'active'
                ? 'Reactivate'
                : pendingLifecycleStatus === 'suspended'
                  ? 'Suspend Organization'
                  : 'Deactivate Organization'
            }
            variant={pendingLifecycleStatus === 'active' ? 'primary' : 'danger'}
          />

          {/* Sign Out Confirmation Dialog */}
          <ConfirmationDialog
            isOpen={showSignoutDialog}
            onClose={() => setShowSignoutDialog(false)}
            onConfirm={async () => {
              setShowSignoutDialog(false)
              await logout()
            }}
            title="Sign Out of CleverCrest AI"
            message="Are you sure you want to sign out of your CleverCrest AI session on this device?"
            confirmLabel="Sign Out"
            variant="danger"
          />
        </div>
      )}
    </PageContainer>
  )
}

export default SettingsPage
