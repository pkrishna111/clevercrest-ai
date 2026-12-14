import { type ReactNode } from 'react'
import { useActiveOrg } from './ActiveOrgContext'
import { AccessDenied } from './AccessDenied'

export interface RequirePermissionProps {
  permissions: string | string[]
  children: ReactNode
}

export function RequirePermission({ permissions, children }: RequirePermissionProps) {
  const { activeOrg, loading } = useActiveOrg()

  if (loading) {
    return (
      <div className="auth-loading-shell" aria-live="polite" role="status">
        <div className="auth-loading-indicator" aria-hidden="true" />
        <p>Verifying permissions…</p>
      </div>
    )
  }

  const requiredList = Array.isArray(permissions) ? permissions : [permissions]
  const userPerms = activeOrg?.permissions ?? []
  const hasPermission = requiredList.some((p) => userPerms.includes(p))

  if (!hasPermission) {
    return <AccessDenied requiredPermissions={requiredList} />
  }

  return <>{children}</>
}
