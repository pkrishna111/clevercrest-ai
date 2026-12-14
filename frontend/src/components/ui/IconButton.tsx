import type { ButtonHTMLAttributes, ReactNode } from 'react'

export interface IconButtonProps extends Omit<ButtonHTMLAttributes<HTMLButtonElement>, 'aria-label'> {
  icon: ReactNode
  ariaLabel: string
  variant?: 'default' | 'outline' | 'ghost' | 'danger'
  size?: 'sm' | 'md' | 'lg'
  isLoading?: boolean
  tooltip?: string
  className?: string
}

export function IconButton({
  icon,
  ariaLabel,
  variant = 'ghost',
  size = 'md',
  isLoading = false,
  tooltip,
  disabled = false,
  type = 'button',
  className = '',
  ...props
}: IconButtonProps) {
  const isDisabled = disabled || isLoading

  return (
    <button
      type={type}
      aria-label={ariaLabel}
      title={tooltip || ariaLabel}
      disabled={isDisabled}
      aria-busy={isLoading ? 'true' : undefined}
      className={`cc-icon-btn cc-icon-btn-${variant} cc-icon-btn-${size} ${isLoading ? 'is-loading' : ''} ${className}`.trim()}
      {...props}
    >
      {isLoading ? (
        <span className="cc-btn-spinner" aria-hidden="true">
          <svg viewBox="0 0 24 24" fill="none" xmlns="http://www.w3.org/2000/svg">
            <circle cx="12" cy="12" r="10" stroke="currentColor" strokeWidth="3" opacity="0.25" />
            <path d="M12 2a10 10 0 0 1 10 10" stroke="currentColor" strokeWidth="3" strokeLinecap="round" />
          </svg>
        </span>
      ) : (
        icon
      )}
    </button>
  )
}
