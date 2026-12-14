import { forwardRef, type SelectHTMLAttributes } from 'react'
import { ChevronDown } from 'lucide-react'

export interface SelectOption {
  value: string
  label: string
  disabled?: boolean
}

export interface SelectProps extends Omit<SelectHTMLAttributes<HTMLSelectElement>, 'size'> {
  options?: SelectOption[]
  placeholder?: string
  isInvalid?: boolean
  size?: 'sm' | 'md' | 'lg'
  className?: string
}

export const Select = forwardRef<HTMLSelectElement, SelectProps>(function Select(
  {
    options = [],
    placeholder,
    isInvalid = false,
    size = 'md',
    disabled = false,
    className = '',
    children,
    ...props
  },
  ref,
) {
  return (
    <div
      className={`cc-select-container cc-select-${size} ${isInvalid ? 'is-invalid' : ''} ${disabled ? 'is-disabled' : ''} ${className}`.trim()}
    >
      <select
        ref={ref}
        disabled={disabled}
        aria-invalid={isInvalid ? 'true' : undefined}
        className="cc-select"
        {...props}
      >
        {placeholder && (
          <option value="" disabled>
            {placeholder}
          </option>
        )}
        {options.map((opt) => (
          <option key={opt.value} value={opt.value} disabled={opt.disabled}>
            {opt.label}
          </option>
        ))}
        {children}
      </select>
      <span className="cc-select-chevron" aria-hidden="true">
        <ChevronDown size={16} />
      </span>
    </div>
  )
})
