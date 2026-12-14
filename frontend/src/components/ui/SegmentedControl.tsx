import type { ReactNode } from 'react'

export interface SegmentOption<T extends string = string> {
  value: T
  label: ReactNode
  icon?: ReactNode
  disabled?: boolean
}

export interface SegmentedControlProps<T extends string = string> {
  options: SegmentOption<T>[]
  value: T
  onChange: (value: T) => void
  size?: 'sm' | 'md'
  ariaLabel?: string
  className?: string
}

export function SegmentedControl<T extends string = string>({
  options,
  value,
  onChange,
  size = 'md',
  ariaLabel = 'Segment options',
  className = '',
}: SegmentedControlProps<T>) {
  return (
    <div
      role="group"
      aria-label={ariaLabel}
      className={`cc-segmented-control cc-segmented-${size} ${className}`.trim()}
    >
      {options.map((opt) => {
        const isSelected = opt.value === value

        return (
          <button
            key={opt.value}
            type="button"
            role="radio"
            aria-checked={isSelected}
            disabled={opt.disabled}
            onClick={() => onChange(opt.value)}
            className={`cc-segment-btn ${isSelected ? 'is-selected' : ''}`.trim()}
          >
            {opt.icon && <span className="cc-segment-icon" aria-hidden="true">{opt.icon}</span>}
            <span className="cc-segment-label">{opt.label}</span>
          </button>
        )
      })}
    </div>
  )
}
