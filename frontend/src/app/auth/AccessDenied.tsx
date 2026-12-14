import { Link } from 'react-router-dom'
import { ShieldAlert } from 'lucide-react'
import { routePaths } from '../router/routes'

export interface AccessDeniedProps {
  requiredPermissions?: string[]
  message?: string
}

export function AccessDenied({ requiredPermissions, message }: AccessDeniedProps) {
  return (
    <section
      className="foundation-card"
      style={{
        maxWidth: '42rem',
        margin: '2rem auto',
        padding: 'var(--space-6)',
      }}
      aria-labelledby="access-denied-title"
      role="alert"
    >
      <div
        className="stat-card-top"
        style={{
          display: 'flex',
          alignItems: 'center',
          gap: '0.75rem',
          marginBottom: 'var(--space-3)',
        }}
      >
        <ShieldAlert size={28} color="var(--color-critical, #e05252)" strokeWidth={2} />
        <p className="eyebrow" style={{ margin: 0, color: 'var(--color-critical, #e05252)' }}>
          Access Restricted
        </p>
      </div>
      <h2
        id="access-denied-title"
        style={{
          marginTop: 'var(--space-2)',
          fontSize: 'clamp(1.5rem, 3vw, 1.85rem)',
          fontWeight: 600,
          color: 'var(--color-ink)',
        }}
      >
        Access Denied
      </h2>
      <p
        style={{
          marginTop: 'var(--space-3)',
          color: 'var(--color-muted)',
          fontSize: '1rem',
          lineHeight: 1.6,
        }}
      >
        {message ?? 'You do not have permission to access this section of CleverCrest.'}
      </p>
      {requiredPermissions && requiredPermissions.length > 0 && (
        <p
          style={{
            marginTop: 'var(--space-2)',
            color: 'var(--color-muted)',
            fontSize: 'var(--font-size-metadata)',
          }}
        >
          Required permission{requiredPermissions.length > 1 ? 's (any of)' : ''}:{' '}
          <code
            style={{
              color: 'var(--color-brand-strong)',
              background: 'var(--color-surface-muted)',
              padding: '0.15rem 0.4rem',
              borderRadius: '4px',
            }}
          >
            {requiredPermissions.join(', ')}
          </code>
        </p>
      )}
      <div style={{ marginTop: 'var(--space-6)', display: 'flex', gap: 'var(--space-3)' }}>
        <Link
          to={routePaths.dashboard}
          className="roles-permissions-button-primary"
          style={{
            display: 'inline-flex',
            alignItems: 'center',
            textDecoration: 'none',
          }}
        >
          Return to Dashboard
        </Link>
      </div>
    </section>
  )
}
