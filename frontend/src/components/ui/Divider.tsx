import type { HTMLAttributes } from 'react'

export interface DividerProps extends HTMLAttributes<HTMLHRElement | HTMLDivElement> {
  orientation?: 'horizontal' | 'vertical'
  spacing?: 'sm' | 'md' | 'lg' | 'none'
  label?: string
  className?: string
}

export function Divider({
  orientation = 'horizontal',
  spacing = 'md',
  label,
  className = '',
  ...props
}: DividerProps) {
  if (orientation === 'vertical') {
    return (
      <div
        role="separator"
        aria-orientation="vertical"
        className={`cc-divider-vertical cc-divider-spacing-${spacing} ${className}`.trim()}
        {...props}
      />
    )
  }

  if (label) {
    return (
      <div
        role="separator"
        aria-orientation="horizontal"
        className={`cc-divider-with-label cc-divider-spacing-${spacing} ${className}`.trim()}
        {...props}
      >
        <span className="cc-divider-line" />
        <span className="cc-divider-text">{label}</span>
        <span className="cc-divider-line" />
      </div>
    )
  }

  return (
    <hr
      className={`cc-divider cc-divider-spacing-${spacing} ${className}`.trim()}
      {...props}
    />
  )
}
