import { forwardRef, type ChangeEvent, type InputHTMLAttributes, type ReactNode } from 'react'
import { X } from 'lucide-react'

export interface InputProps extends Omit<InputHTMLAttributes<HTMLInputElement>, 'size'> {
  size?: 'sm' | 'md' | 'lg'
  iconLeft?: ReactNode
  iconRight?: ReactNode
  isInvalid?: boolean
  clearable?: boolean
  onClear?: () => void
  className?: string
}

export const Input = forwardRef<HTMLInputElement, InputProps>(function Input(
  {
    size = 'md',
    iconLeft,
    iconRight,
    isInvalid = false,
    clearable = false,
    onClear,
    disabled = false,
    value,
    className = '',
    style,
    onChange,
    ...props
  },
  ref,
) {
  const showClear = clearable && !disabled && Boolean(value && String(value).length > 0)

  const handleClear = () => {
    if (onClear) {
      onClear()
    } else if (onChange) {
      onChange({ target: { value: '' } } as ChangeEvent<HTMLInputElement>)
    }
  }

  return (
    <div
      className={`cc-input-container cc-input-${size} ${isInvalid ? 'is-invalid' : ''} ${disabled ? 'is-disabled' : ''} ${className}`.trim()}
      style={style}
    >
      {iconLeft && <span className="cc-input-icon cc-input-icon-left" aria-hidden="true">{iconLeft}</span>}
      <input
        ref={ref}
        disabled={disabled}
        aria-invalid={isInvalid ? 'true' : undefined}
        value={value}
        onChange={onChange}
        className="cc-input"
        {...props}
      />
      {showClear && (
        <button
          type="button"
          onClick={handleClear}
          tabIndex={-1}
          className="cc-input-clear-btn"
          aria-label="Clear input"
        >
          <X size={14} />
        </button>
      )}
      {!showClear && iconRight && (
        <span className="cc-input-icon cc-input-icon-right" aria-hidden="true">{iconRight}</span>
      )}
    </div>
  )
})
