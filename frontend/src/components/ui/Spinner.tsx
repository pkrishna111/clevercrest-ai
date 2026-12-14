import type { HTMLAttributes } from 'react'

export interface SpinnerProps extends HTMLAttributes<HTMLSpanElement> {
  size?: 'sm' | 'md' | 'lg' | number
  ariaLabel?: string
  className?: string
}

export function Spinner({
  size = 'md',
  ariaLabel = 'Loading…',
  className = '',
  style,
  ...props
}: SpinnerProps) {
  const pixelSize = typeof size === 'number'
    ? size
    : size === 'sm'
      ? 16
      : size === 'lg'
        ? 32
        : 22

  return (
    <span
      className={`cc-spinner ${className}`.trim()}
      role="status"
      aria-label={ariaLabel}
      style={{
        width: pixelSize,
        height: pixelSize,
        ...style,
      }}
      {...props}
    >
      <svg viewBox="0 0 24 24" fill="none" xmlns="http://www.w3.org/2000/svg">
        <circle cx="12" cy="12" r="10" stroke="currentColor" strokeWidth="3" opacity="0.2" />
        <path d="M12 2a10 10 0 0 1 10 10" stroke="currentColor" strokeWidth="3" strokeLinecap="round" />
      </svg>
    </span>
  )
}
