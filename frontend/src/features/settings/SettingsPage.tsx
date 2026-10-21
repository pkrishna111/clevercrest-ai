import { useCallback, useEffect, useState } from 'react'
import { useAuth } from '../../app/auth/useAuth'
import { ThemeToggle } from '../../components/theme/ThemeToggle'
import { StatusChip } from '../../components/ui/StatusChip'
import { getOrganizations, resolveActiveOrganization } from '../../features/members/membersApi'
import {
  type Organization,
  type OrganizationSettings,
  getOrganization,
  getOrganizationSettings,
  updateOrganization,
  updateOrganizationSettings,
  updateOrganizationStatus,
} from '../../app/organizations/organizationsApi'

function SettingsHeader() {
  return (
    <section className="settings-header" aria-labelledby="settings-title">
      <div className="crest-divider" aria-hidden="true"><span /><span /></div>
      <p className="eyebrow">Account</p>
      <h1 id="settings-title">Settings</h1>
      <p className="settings-subheading">
        Organization profile, preferences, and security configuration.
      </p>
    </section>
  )
}

function AppearanceSection() {
  return (
    <section className="foundation-card settings-card" aria-labelledby="settings-appearance-title">
      <div className="settings-card-head">
        <span className="card-index">01</span>
        <p className="eyebrow">Appearance</p>
      </div>
      <h2 id="settings-appearance-title" className="settings-card-title">Appearance</h2>
      <p className="settings-muted">Choose how CleverCrest presents to you.</p>
      <div className="settings-appearance-row">
        <div>
          <p className="settings-appearance-label">Theme</p>
          <p className="settings-muted">Light or dark presentation.</p>
        </div>
        <ThemeToggle />
      </div>
    </section>
  )
}

function capitalize(value: string): string {
  return value ? value.charAt(0).toUpperCase() + value.slice(1) : ''
}

type OrganizationRenderState =
  | { kind: 'loading' }
  | { kind: 'forbidden'; message: string | null }
  | { kind: 'not_found' }
  | { kind: 'error' }
  | { kind: 'success' }

type Notice =
  | { tone: 'success'; text: string }
  | { tone: 'error'; text: string }

function OrganizationSection() {
  const { status: authStatus } = useAuth()
  const [orgState, setOrgState] = useState<OrganizationRenderState>({ kind: 'loading' })
  const [organization, setOrganization] = useState<Organization | null>(null)
  const [organizationId, setOrganizationId] = useState<string | null>(null)
  const [isOwner, setIsOwner] = useState(false)
  const [canManageOrg, setCanManageOrg] = useState(false)
  const [notice, setNotice] = useState<Notice | null>(null)
  const [savingProfile, setSavingProfile] = useState(false)
  const [savingSettings, setSavingSettings] = useState(false)
  const [changingStatus, setChangingStatus] = useState(false)

  const [name, setName] = useState('')
  const [description, setDescription] = useState('')
  const [logoUrl, setLogoUrl] = useState('')
  const [settings, setSettings] = useState<OrganizationSettings>({})
  const [newSettingKey, setNewSettingKey] = useState('')
  const [newSettingValue, setNewSettingValue] = useState('')
  const [statusDirty, setStatusDirty] = useState(false)

  useEffect(() => {
    let cancelled = false

    void (async () => {
      const organizationsResult = await getOrganizations()

      if (cancelled) return

      if (organizationsResult.kind !== 'success') {
        setOrgState({ kind: 'error' })
        return
      }

      const currentOrganization = resolveActiveOrganization(organizationsResult.organizations)

      if (!currentOrganization) {
        setOrgState({ kind: 'not_found' })
        return
      }

      const isCurrentOwner =
        currentOrganization.role_is_system && currentOrganization.role_name === 'owner'
      const canManage =
        currentOrganization.role_is_system &&
        (currentOrganization.role_name === 'owner' || currentOrganization.role_name === 'admin')

      setIsOwner(isCurrentOwner)
      setCanManageOrg(canManage)
      setOrganizationId(currentOrganization.id)

      const orgResult = await getOrganization(currentOrganization.id)

      if (cancelled) return

      if (orgResult.kind === 'unauthenticated') {
        setOrgState({ kind: 'error' })
        return
      }

      if (orgResult.kind === 'forbidden') {
        setOrgState({ kind: 'forbidden', message: orgResult.message })
        return
      }

      if (orgResult.kind === 'not_found') {
        setOrgState({ kind: 'not_found' })
        return
      }

      if (orgResult.kind === 'error' || orgResult.kind === 'network') {
        setOrgState({ kind: 'error' })
        return
      }

      if (orgResult.kind !== 'success') {
        setOrgState({ kind: 'error' })
        return
      }

      setOrganization(orgResult.organization)
      setName(orgResult.organization.name)
      setDescription(orgResult.organization.description ?? '')
      setLogoUrl(orgResult.organization.logo_url ?? '')
      setStatusDirty(false)

      const settingsResult = await getOrganizationSettings(currentOrganization.id)

      if (cancelled) return

      if (settingsResult.kind === 'success') {
        setSettings(settingsResult.settings)
      }

      setOrgState({ kind: 'success' })
    })()

    return () => {
      cancelled = true
    }
  }, [])

  const handleProfileSave = useCallback(async () => {
    if (!organizationId) return

    setSavingProfile(true)
    setNotice(null)

    const result = await updateOrganization(organizationId, {
      name,
      description: description || null,
      logo_url: logoUrl || null,
    })

    if (result.kind === 'success') {
      setOrganization(result.organization)
      setName(result.organization.name)
      setDescription(result.organization.description ?? '')
      setLogoUrl(result.organization.logo_url ?? '')
      setNotice({ tone: 'success', text: 'Organization profile updated.' })
    } else if (result.kind === 'validation') {
      setNotice({ tone: 'error', text: result.message })
    } else if (result.kind === 'forbidden') {
      setNotice({ tone: 'error', text: result.message })
    } else {
      setNotice({ tone: 'error', text: 'Could not update the organization profile.' })
    }

    setSavingProfile(false)
  }, [organizationId, name, description, logoUrl])

  const handleSettingRemove = useCallback((key: string) => {
    setSettings((current) => {
      const next = { ...current }
      delete next[key]
      return next
    })
  }, [])

  const handleSettingChange = useCallback(
    (key: string, value: string) => {
      setSettings((current) => ({
        ...current,
        [key]: value,
      }))
    },
    [],
  )

  const handleAddSetting = useCallback(() => {
    const key = newSettingKey.trim()

    if (!key) return

    setSettings((current) => ({
      ...current,
      [key]: newSettingValue,
    }))
    setNewSettingKey('')
    setNewSettingValue('')
  }, [newSettingKey, newSettingValue])

  const handleSettingsSave = useCallback(async () => {
    if (!organizationId) return

    setSavingSettings(true)
    setNotice(null)

    const result = await updateOrganizationSettings(organizationId, settings)

    if (result.kind === 'success') {
      setSettings(result.settings)
      setNotice({ tone: 'success', text: 'Settings saved.' })
    } else if (result.kind === 'validation') {
      setNotice({ tone: 'error', text: result.message })
    } else if (result.kind === 'forbidden') {
      setNotice({ tone: 'error', text: result.message })
    } else {
      setNotice({ tone: 'error', text: 'Could not save settings.' })
    }

    setSavingSettings(false)
  }, [organizationId, settings])

  const handleStatusChange = useCallback(
    async (nextStatus: string) => {
      if (!organizationId || !organization) return

      setChangingStatus(true)
      setNotice(null)

      const result = await updateOrganizationStatus(organizationId, nextStatus)

      if (result.kind === 'success') {
        setOrganization(result.organization)
        setStatusDirty(false)
        setNotice({
          tone: 'success',
          text: `Organization status changed to ${result.organization.status}.`,
        })
      } else if (result.kind === 'conflict') {
        setNotice({ tone: 'error', text: result.message })
      } else if (result.kind === 'forbidden') {
        setNotice({ tone: 'error', text: result.message })
      } else if (result.kind === 'validation') {
        setNotice({ tone: 'error', text: result.message })
      } else {
        setNotice({ tone: 'error', text: 'Could not update the organization status.' })
      }

      setChangingStatus(false)
    },
    [organizationId, organization],
  )

  const profileDisabled =
    orgState.kind !== 'success' ||
    savingProfile ||
    authStatus !== 'authenticated' ||
    !canManageOrg

  if (orgState.kind === 'loading') {
    return (
      <section className="foundation-card settings-card" aria-labelledby="settings-organization-title">
        <div className="settings-card-head">
          <span className="card-index">02</span>
          <p className="eyebrow">Organization</p>
        </div>
        <h2 id="settings-organization-title" className="settings-card-title">Organization</h2>
        <p className="settings-muted">Loading organization data…</p>
      </section>
    )
  }

  if (orgState.kind === 'forbidden') {
    return (
      <section className="foundation-card settings-card" aria-labelledby="settings-organization-title">
        <div className="settings-card-head">
          <span className="card-index">02</span>
          <p className="eyebrow">Organization</p>
        </div>
        <h2 id="settings-organization-title" className="settings-card-title">Organization</h2>
        <p className="settings-muted">{orgState.message || 'You do not have permission to view this organization.'}</p>
      </section>
    )
  }

  if (orgState.kind === 'not_found' || orgState.kind === 'error' || !organization) {
    return (
      <section className="foundation-card settings-card" aria-labelledby="settings-organization-title">
        <div className="settings-card-head">
          <span className="card-index">02</span>
          <p className="eyebrow">Organization</p>
        </div>
        <h2 id="settings-organization-title" className="settings-card-title">Organization</h2>
        <p className="settings-muted">Organization information is not available at this time.</p>
      </section>
    )
  }

  const statusLabel = capitalize(organization.status)

  return (
    <section className="foundation-card settings-card" aria-labelledby="settings-organization-title">
      <div className="settings-card-head">
        <span className="card-index">02</span>
        <p className="eyebrow">Organization</p>
      </div>
      <h2 id="settings-organization-title" className="settings-card-title">Organization</h2>
      <p className="settings-muted">Manage your organization profile, settings, and lifecycle.</p>

      {notice && (
        <div
          className={`settings-notice ${notice.tone === 'success' ? 'settings-notice-success' : 'settings-notice-error'}`}
          role="status"
          aria-live="polite"
        >
          <p className="eyebrow">{notice.tone === 'success' ? 'Success' : 'Error'}</p>
          <p>{notice.text}</p>
        </div>
      )}

      <div className="settings-organization-readonly">
        <div className="settings-organization-row">
          <dt>Organization ID</dt>
          <dd>{organization.id}</dd>
        </div>
        <div className="settings-organization-row">
          <dt>Slug</dt>
          <dd>{organization.slug}</dd>
        </div>
        <div className="settings-organization-row">
          <dt>Status</dt>
          <dd>
            <StatusChip
              status={organization.status}
              label={statusLabel}
              ariaLabel={`Organization status: ${statusLabel}`}
            />
          </dd>
        </div>
        <div className="settings-organization-row">
          <dt>Created</dt>
          <dd>{new Date(organization.created_at).toLocaleString()}</dd>
        </div>
      </div>

      <div className="settings-organization-editor">
        <div className="settings-field">
          <label className="settings-label" htmlFor="org-name">
            Name
          </label>
          <input
            id="org-name"
            className="settings-input"
            type="text"
            value={name}
            disabled={profileDisabled}
            onChange={(event) => setName(event.target.value)}
            maxLength={255}
          />
        </div>

        <div className="settings-field">
          <label className="settings-label" htmlFor="org-description">
            Description
          </label>
          <textarea
            id="org-description"
            className="settings-textarea"
            value={description}
            disabled={profileDisabled}
            onChange={(event) => setDescription(event.target.value)}
            rows={3}
          />
        </div>

        <div className="settings-field">
          <label className="settings-label" htmlFor="org-logo-url">
            Logo URL
          </label>
          <input
            id="org-logo-url"
            className="settings-input"
            type="text"
            value={logoUrl}
            disabled={profileDisabled}
            onChange={(event) => setLogoUrl(event.target.value)}
            maxLength={500}
          />
          <p className="settings-hint">Paste a public URL for the organization logo.</p>
        </div>

        {canManageOrg ? (
          <div className="settings-actions">
            <button
              className="settings-submit"
              type="button"
              disabled={profileDisabled}
              onClick={() => void handleProfileSave()}
            >
              {savingProfile ? 'Saving…' : 'Save profile'}
            </button>
          </div>
        ) : (
          <p className="settings-hint">Organization profile is view-only for your role.</p>
        )}
      </div>

      <div className="settings-organization-settings">
        <h3 className="settings-organization-subtitle">Settings</h3>
        <p className="settings-muted">Key-value pairs stored for this organization.</p>

        <div className="settings-settings-list">
          {Object.keys(settings).length === 0 && (
            <p className="settings-muted">No settings configured.</p>
          )}
          {Object.entries(settings).map(([key, value]) => (
            <div className="settings-setting-row" key={key}>
              <span className="settings-setting-key">{key}</span>
              <input
                className="settings-input"
                type="text"
                value={String(value ?? '')}
                disabled={profileDisabled}
                onChange={(event) => handleSettingChange(key, event.target.value)}
              />
              {canManageOrg && (
                <button
                  className="settings-action-danger"
                  type="button"
                  disabled={profileDisabled}
                  onClick={() => handleSettingRemove(key)}
                >
                  Remove
                </button>
              )}
            </div>
          ))}
        </div>

        {canManageOrg && (
          <div className="settings-add-setting">
            <input
              className="settings-input"
              type="text"
              placeholder="Key"
              value={newSettingKey}
              disabled={profileDisabled}
              onChange={(event) => setNewSettingKey(event.target.value)}
              maxLength={255}
            />
            <input
              className="settings-input"
              type="text"
              placeholder="Value"
              value={newSettingValue}
              disabled={profileDisabled}
              onChange={(event) => setNewSettingValue(event.target.value)}
            />
            <button
              className="settings-action"
              type="button"
              disabled={profileDisabled || !newSettingKey.trim()}
              onClick={() => void handleAddSetting()}
            >
              Add
            </button>
          </div>
        )}

        {canManageOrg ? (
          <div className="settings-actions">
            <button
              className="settings-submit"
              type="button"
              disabled={profileDisabled || savingSettings}
              onClick={() => void handleSettingsSave()}
            >
              {savingSettings ? 'Saving…' : 'Save settings'}
            </button>
          </div>
        ) : (
          <p className="settings-hint">Organization settings are view-only for your role.</p>
        )}
      </div>

      {isOwner && (
        <div className="settings-organization-status">
          <h3 className="settings-organization-subtitle">Organization status</h3>
          <p className="settings-muted">
            Changing the status will restrict access for all members until the
            organization is reactivated.
          </p>

          {organization.status === 'active' && (
            <div className="settings-actions">
              <button
                className="settings-submit settings-submit--critical"
                type="button"
                disabled={changingStatus || statusDirty}
                onClick={() => {
                  setStatusDirty(true)
                  void handleStatusChange('suspended')
                }}
              >
                Suspend organization
              </button>
              <button
                className="settings-submit settings-submit--critical"
                type="button"
                disabled={changingStatus || statusDirty}
                onClick={() => {
                  setStatusDirty(true)
                  void handleStatusChange('inactive')
                }}
              >
                Deactivate organization
              </button>
            </div>
          )}

          {(organization.status === 'suspended' || organization.status === 'inactive') && (
            <div className="settings-actions">
              <button
                className="settings-submit"
                type="button"
                disabled={changingStatus || statusDirty}
                onClick={() => {
                  setStatusDirty(true)
                  void handleStatusChange('active')
                }}
              >
                Reactivate organization
              </button>
            </div>
          )}
        </div>
      )}
    </section>
  )
}

function AccountSection() {
  const { currentUser } = useAuth()

  if (currentUser === null) {
    return (
      <section
        className="foundation-card settings-card"
        aria-labelledby="settings-account-title"
      >
        <div className="settings-card-head">
          <span className="card-index">03</span>
          <p className="eyebrow">Account</p>
        </div>
        <h2 id="settings-account-title" className="settings-card-title">Account</h2>
        <p className="settings-muted">Account information is not available at this time.</p>
      </section>
    )
  }

  const verificationLabel = currentUser.is_email_verified ? 'Verified' : 'Unverified'
  const statusLabel = capitalize(currentUser.status)

  return (
    <section
      className="foundation-card settings-card"
      aria-labelledby="settings-account-title"
    >
      <div className="settings-card-head">
        <span className="card-index">03</span>
        <p className="eyebrow">Account</p>
      </div>
      <h2 id="settings-account-title" className="settings-card-title">Account</h2>
      <dl className="settings-account-grid">
        <div className="settings-account-row">
          <dt>First name</dt>
          <dd>{currentUser.first_name || '—'}</dd>
        </div>
        <div className="settings-account-row">
          <dt>Last name</dt>
          <dd>{currentUser.last_name || '—'}</dd>
        </div>
        <div className="settings-account-row">
          <dt>Email</dt>
          <dd>{currentUser.email || '—'}</dd>
        </div>
        <div className="settings-account-row">
          <dt>Email verification</dt>
          <dd>
            <StatusChip
              status={currentUser.is_email_verified ? 'verified' : 'unverified'}
              label={verificationLabel}
              ariaLabel={`Email verification status: ${verificationLabel}`}
            />
          </dd>
        </div>
        <div className="settings-account-row">
          <dt>Account status</dt>
          <dd>
            <StatusChip
              status={currentUser.status}
              ariaLabel={`Account status: ${statusLabel}`}
            />
          </dd>
        </div>
      </dl>
    </section>
  )
}

function SecuritySection() {
  const { logout, status } = useAuth()

  return (
    <section
      className="foundation-card settings-card"
      aria-labelledby="settings-security-title"
    >
      <div className="settings-card-head">
        <span className="card-index">04</span>
        <p className="eyebrow">Security</p>
      </div>
      <h2 id="settings-security-title" className="settings-card-title">Security</h2>
      <p className="settings-muted">
        Sign out of your CleverCrest session on this device.
      </p>
      <div className="settings-security-actions">
        <button
          className="settings-signout"
          type="button"
          disabled={status !== 'authenticated'}
          onClick={() => void logout()}
          aria-label="Sign out of CleverCrest"
        >
          Sign out
        </button>
      </div>
    </section>
  )
}

export function SettingsPage() {
  return (
    <section className="settings-page" aria-labelledby="settings-title">
      <SettingsHeader />
      <AppearanceSection />
      <OrganizationSection />
      <AccountSection />
      <SecuritySection />
    </section>
  )
}

export default SettingsPage
