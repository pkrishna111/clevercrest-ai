import type { ReactNode } from 'react'
import { useActiveOrg } from './ActiveOrgContext'
import { AccessDenied } from './AccessDenied'

export function RequireOwner({ children }: { children: ReactNode }) {
  const { activeOrg, loading } = useActiveOrg()

  if (loading) {
    return null
  }

  const isSystemOwner = Boolean(
    activeOrg?.role_is_system && activeOrg?.role_name === 'owner',
  )

  if (!isSystemOwner) {
    return (
      <AccessDenied message="Only the organization Owner may access AI Analytics." />
    )
  }

  return <>{children}</>
}
