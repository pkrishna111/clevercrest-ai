import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useState,
  type PropsWithChildren,
} from 'react'
import {
  getOrganizations,
  resolveActiveOrganization,
  setActiveOrganizationId,
  type OrganizationMembershipSummary,
} from '../../features/roles-permissions/rolesPermissionsApi'

export interface ActiveOrgContextValue {
  activeOrg: OrganizationMembershipSummary | null
  organizations: OrganizationMembershipSummary[]
  loading: boolean
  switchOrganization: (orgId: string) => void
  refreshOrganizations: () => Promise<void>
}

export const ActiveOrgContext = createContext<ActiveOrgContextValue | null>(null)

export function ActiveOrgProvider({ children }: PropsWithChildren) {
  const [loading, setLoading] = useState(true)
  const [organizations, setOrganizations] = useState<OrganizationMembershipSummary[]>([])
  const [activeOrg, setActiveOrg] = useState<OrganizationMembershipSummary | null>(null)

  const refreshOrganizations = useCallback(async () => {
    try {
      const res = await getOrganizations()
      if (res.kind === 'success') {
        setOrganizations(res.organizations)
        const resolved = resolveActiveOrganization(res.organizations) ?? null
        setActiveOrg(resolved)
      } else {
        setOrganizations([])
        setActiveOrg(null)
      }
    } finally {
      setLoading(false)
    }
  }, [])

  const switchOrganization = useCallback(
    (orgId: string) => {
      setActiveOrganizationId(orgId)
      const match = organizations.find((o) => o.id === orgId)
      if (match) {
        setActiveOrg(match)
      }
    },
    [organizations],
  )

  useEffect(() => {
    void refreshOrganizations()
  }, [refreshOrganizations])

  return (
    <ActiveOrgContext.Provider
      value={{
        activeOrg,
        organizations,
        loading,
        switchOrganization,
        refreshOrganizations,
      }}
    >
      {children}
    </ActiveOrgContext.Provider>
  )
}

export function useActiveOrg(): ActiveOrgContextValue {
  const context = useContext(ActiveOrgContext)
  if (!context) {
    throw new Error('useActiveOrg must be used within an ActiveOrgProvider')
  }
  return context
}
