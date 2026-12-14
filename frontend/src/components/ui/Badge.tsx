import type { HTMLAttributes, ReactNode } from 'react'

export type BadgeTone = 'brand' | 'success' | 'warning' | 'critical' | 'info' | 'neutral'
export type BadgeVariant = 'subtle' | 'solid' | 'outline'

export interface BadgeProps extends HTMLAttributes<HTMLSpanElement> {
  children?: ReactNode
  tone?: BadgeTone
  variant?: BadgeVariant
  status?: string | null
  size?: 'sm' | 'md'
  dot?: boolean
  ariaLabel?: string
  className?: string
}

function resolveToneFromStatus(status?: string | null): BadgeTone {
  if (!status) return 'neutral'
  const s = status.toLowerCase()
  if (s === 'approved' || s === 'published' || s === 'active' || s === 'completed' || s === 'verified') {
    return 'success'
  }
  if (s === 'pending' || s === 'submitted' || s === 'queued' || s === 'running' || s === 'under_review' || s === 'processing') {
    return 'warning'
  }
  if (s === 'rejected' || s === 'failed' || s === 'revoked' || s === 'suspended' || s === 'inactive') {
    return 'critical'
  }
  if (s === 'revision_requested') {
    return 'warning'
  }
  if (s === 'draft' || s === 'archived') {
    return 'neutral'
  }
  return 'brand'
}

function formatStatusText(status: string): string {
  return status
    .split('_')
    .map((w) => w.charAt(0).toUpperCase() + w.slice(1))
    .join(' ')
}

export function Badge({
  children,
  tone,
  variant = 'subtle',
  status,
  size = 'md',
  dot = false,
  ariaLabel,
  className = '',
  ...props
}: BadgeProps) {
  const resolvedTone = tone || resolveToneFromStatus(status)
  const displayText = children ?? (status ? formatStatusText(status) : null)

  return (
    <span
      className={`cc-badge cc-badge-${resolvedTone} cc-badge-${variant} cc-badge-${size} ${className}`.trim()}
      aria-label={ariaLabel ?? (status && !children ? `Status: ${displayText}` : undefined)}
      {...props}
    >
      {dot && <span className="cc-badge-dot" aria-hidden="true" />}
      {displayText}
    </span>
  )
}
