import { useEffect, useRef, type InputHTMLAttributes, type ReactNode } from 'react'
import { Check, Minus } from 'lucide-react'

export interface CheckboxProps extends Omit<InputHTMLAttributes<HTMLInputElement>, 'onChange'> {
  checked: boolean
  onChange: (checked: boolean) => void
  label?: ReactNode
  description?: ReactNode
  indeterminate?: boolean
  isInvalid?: boolean
  className?: string
}

export function Checkbox({
  checked,
  onChange,
  label,
  description,
  indeterminate = false,
  isInvalid = false,
  disabled = false,
  className = '',
  id,
  ...props
}: CheckboxProps) {
  const inputRef = useRef<HTMLInputElement>(null)
  const checkboxId = id || (typeof label === 'string' ? `cb-${label.toLowerCase().replace(/\s+/g, '-')}` : undefined)

  useEffect(() => {
    if (inputRef.current) {
      inputRef.current.indeterminate = indeterminate
    }
  }, [indeterminate])

  return (
    <label
      htmlFor={checkboxId}
      className={`cc-checkbox-wrapper ${disabled ? 'is-disabled' : ''} ${isInvalid ? 'is-invalid' : ''} ${className}`.trim()}
    >
      <div className="cc-checkbox-control">
        <input
          ref={inputRef}
          type="checkbox"
          id={checkboxId}
          checked={checked}
          disabled={disabled}
          aria-checked={indeterminate ? 'mixed' : checked}
          aria-invalid={isInvalid ? 'true' : undefined}
          onChange={(e) => onChange(e.target.checked)}
          className="cc-checkbox-input"
          {...props}
        />
        <span className="cc-checkbox-box" aria-hidden="true">
          {indeterminate ? (
            <Minus size={13} strokeWidth={3} className="cc-checkbox-icon" />
          ) : checked ? (
            <Check size={13} strokeWidth={3} className="cc-checkbox-icon" />
          ) : null}
        </span>
      </div>

      {(label || description) && (
        <div className="cc-checkbox-content">
          {label && <span className="cc-checkbox-label">{label}</span>}
          {description && <span className="cc-checkbox-description">{description}</span>}
        </div>
      )}
    </label>
  )
}
