import type { CSSProperties } from 'react'

export interface CrestMarkProps {
  /** Size variant or explicit pixel dimension */
  size?: 'sm' | 'md' | 'lg' | number
  /** Presentation variant: pure geometric mark or full logo lockup */
  variant?: 'mark' | 'lockup'
  /** Explicit toggle to include the wordmark text */
  showWordmark?: boolean
  /** Optional custom CSS classes */
  className?: string
  /** Accessible label */
  ariaLabel?: string
  /** Optional inline styles */
  style?: CSSProperties
}

/**
 * Deterministic Vector-Based Geometric Crest Logo & Lockup
 * Represents deliberate intelligence: three ascending skewed architectural bars
 * framed within an asymmetric shield geometry.
 */
export function CrestMark({
  size = 'md',
  variant = 'mark',
  showWordmark = false,
  className = '',
  ariaLabel = 'CleverCrest AI',
  style,
}: CrestMarkProps) {
  const pixelSize = typeof size === 'number'
    ? size
    : size === 'sm'
      ? 18
      : size === 'lg'
        ? 32
        : 24

  const isLockup = variant === 'lockup' || showWordmark

  const svgMark = (
    <svg
      width={pixelSize}
      height={pixelSize}
      viewBox="0 0 28 28"
      fill="none"
      xmlns="http://www.w3.org/2000/svg"
      className="crest-vector-mark"
      aria-hidden={isLockup ? 'true' : undefined}
      role={isLockup ? 'presentation' : 'img'}
      aria-label={isLockup ? undefined : ariaLabel}
    >
      {/* Outer asymmetric crest shield container */}
      <rect
        x="1.25"
        y="1.25"
        width="25.5"
        height="25.5"
        rx="7"
        ry="10"
        stroke="var(--color-brand)"
        strokeWidth="1.75"
        fill="var(--color-surface-accent, rgba(53, 92, 74, 0.08))"
      />
      {/* 3 ascending skewed geometric bars */}
      <g transform="skewX(-14) translate(3, 0)">
        {/* Left bar (42% height) */}
        <rect
          x="7.5"
          y="13.5"
          width="3.2"
          height="8.5"
          rx="1"
          fill="var(--color-brand)"
        />
        {/* Center bar (82% height) */}
        <rect
          x="12.2"
          y="6"
          width="3.2"
          height="16"
          rx="1"
          fill="var(--color-brand)"
        />
        {/* Right bar (58% height) */}
        <rect
          x="16.9"
          y="10.5"
          width="3.2"
          height="11.5"
          rx="1"
          fill="var(--color-brand)"
        />
      </g>
    </svg>
  )

  if (!isLockup) {
    return (
      <span
        className={`crest-mark-container ${className}`.trim()}
        style={{
          display: 'inline-flex',
          alignItems: 'center',
          justifyContent: 'center',
          verticalAlign: 'middle',
          lineHeight: 1,
          ...style,
        }}
      >
        {svgMark}
      </span>
    )
  }

  return (
    <span
      className={`crest-lockup ${className}`.trim()}
      role="img"
      aria-label={ariaLabel}
      style={{
        display: 'inline-flex',
        alignItems: 'center',
        gap: '0.625rem',
        textDecoration: 'none',
        ...style,
      }}
    >
      {svgMark}
      <span className="crest-lockup-text" style={{ display: 'inline-flex', flexDirection: 'column', lineHeight: 1.15 }}>
        <span
          style={{
            fontWeight: 700,
            fontSize: pixelSize >= 28 ? '1.125rem' : '1rem',
            letterSpacing: '-0.02em',
            color: 'var(--color-ink)',
          }}
        >
          CleverCrest
        </span>
        <span
          style={{
            fontSize: '0.6875rem',
            fontWeight: 600,
            letterSpacing: '0.08em',
            textTransform: 'uppercase',
            color: 'var(--color-brand)',
          }}
        >
          Intelligence
        </span>
      </span>
    </span>
  )
}
