import type { ButtonHTMLAttributes, ReactNode } from 'react'

export interface ButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: 'primary' | 'secondary' | 'outline' | 'ghost' | 'danger' | 'link'
  size?: 'sm' | 'md' | 'lg'
  isLoading?: boolean
  loadingText?: string
  iconLeft?: ReactNode
  iconRight?: ReactNode
  fullWidth?: boolean
  className?: string
}

export function Button({
  children,
  variant = 'primary',
  size = 'md',
  isLoading = false,
  loadingText,
  iconLeft,
  iconRight,
  fullWidth = false,
  disabled = false,
  type = 'button',
  className = '',
  ...props
}: ButtonProps) {
  const isDisabled = disabled || isLoading

  return (
    <button
      type={type}
      disabled={isDisabled}
      aria-busy={isLoading ? 'true' : undefined}
      className={`cc-btn cc-btn-${variant} cc-btn-${size} ${fullWidth ? 'is-full-width' : ''} ${isLoading ? 'is-loading' : ''} ${className}`.trim()}
      {...props}
    >
      {isLoading ? (
        <span className="cc-btn-spinner" aria-hidden="true">
          <svg viewBox="0 0 24 24" fill="none" xmlns="http://www.w3.org/2000/svg">
            <circle cx="12" cy="12" r="10" stroke="currentColor" strokeWidth="3" opacity="0.25" />
            <path
              d="M12 2a10 10 0 0 1 10 10"
              stroke="currentColor"
              strokeWidth="3"
              strokeLinecap="round"
            />
          </svg>
        </span>
      ) : (
        iconLeft && <span className="cc-btn-icon cc-btn-icon-left" aria-hidden="true">{iconLeft}</span>
      )}

      <span className="cc-btn-content">
        {isLoading && loadingText ? loadingText : children}
      </span>

      {!isLoading && iconRight && (
        <span className="cc-btn-icon cc-btn-icon-right" aria-hidden="true">{iconRight}</span>
      )}
    </button>
  )
}
