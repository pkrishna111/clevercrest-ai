import type { InputHTMLAttributes, ReactNode } from 'react'

export interface SwitchProps extends Omit<InputHTMLAttributes<HTMLInputElement>, 'onChange' | 'size'> {
  checked: boolean
  onChange: (checked: boolean) => void
  label?: ReactNode
  description?: ReactNode
  size?: 'sm' | 'md'
  className?: string
}

export function Switch({
  checked,
  onChange,
  label,
  description,
  size = 'md',
  disabled = false,
  className = '',
  id,
  ...props
}: SwitchProps) {
  const switchId = id || (typeof label === 'string' ? `switch-${label.toLowerCase().replace(/\s+/g, '-')}` : undefined)

  return (
    <label
      htmlFor={switchId}
      className={`cc-switch-wrapper cc-switch-${size} ${disabled ? 'is-disabled' : ''} ${className}`.trim()}
    >
      <div className="cc-switch-control">
        <input
          type="checkbox"
          role="switch"
          id={switchId}
          checked={checked}
          disabled={disabled}
          aria-checked={checked}
          onChange={(e) => onChange(e.target.checked)}
          className="cc-switch-input"
          {...props}
        />
        <span className="cc-switch-slider" aria-hidden="true" />
      </div>

      {(label || description) && (
        <div className="cc-switch-content">
          {label && <span className="cc-switch-label">{label}</span>}
          {description && <span className="cc-switch-description">{description}</span>}
        </div>
      )}
    </label>
  )
}
