import type { HTMLAttributes } from 'react'

export interface AvatarProps extends HTMLAttributes<HTMLDivElement> {
  name?: string
  src?: string
  size?: 'xs' | 'sm' | 'md' | 'lg' | 'xl'
  statusIndicator?: 'online' | 'offline' | 'busy' | 'away'
  className?: string
}

function getInitials(name?: string): string {
  if (!name) return '?'
  const parts = name.trim().split(/\s+/)
  if (parts.length >= 2) {
    return (parts[0][0] + parts[parts.length - 1][0]).toUpperCase()
  }
  return name.slice(0, 2).toUpperCase()
}

export function Avatar({
  name,
  src,
  size = 'md',
  statusIndicator,
  className = '',
  ...props
}: AvatarProps) {
  const initials = getInitials(name)

  return (
    <div
      className={`cc-avatar cc-avatar-${size} ${className}`.trim()}
      role="img"
      aria-label={name ? `Avatar of ${name}` : 'User avatar'}
      {...props}
    >
      {src ? (
        <img src={src} alt={name || 'Avatar'} className="cc-avatar-image" />
      ) : (
        <span className="cc-avatar-initials" aria-hidden="true">{initials}</span>
      )}

      {statusIndicator && (
        <span
          className={`cc-avatar-status cc-avatar-status-${statusIndicator}`}
          aria-label={`Status: ${statusIndicator}`}
        />
      )}
    </div>
  )
}
