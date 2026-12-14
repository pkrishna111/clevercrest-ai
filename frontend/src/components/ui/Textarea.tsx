import { forwardRef, type TextareaHTMLAttributes } from 'react'

export interface TextareaProps extends TextareaHTMLAttributes<HTMLTextAreaElement> {
  isInvalid?: boolean
  showCharacterCount?: boolean
  className?: string
}

export const Textarea = forwardRef<HTMLTextAreaElement, TextareaProps>(function Textarea(
  {
    isInvalid = false,
    showCharacterCount = false,
    disabled = false,
    maxLength,
    value,
    className = '',
    ...props
  },
  ref,
) {
  const currentLength = typeof value === 'string' ? value.length : 0

  return (
    <div
      className={`cc-textarea-container ${isInvalid ? 'is-invalid' : ''} ${disabled ? 'is-disabled' : ''} ${className}`.trim()}
    >
      <textarea
        ref={ref}
        disabled={disabled}
        maxLength={maxLength}
        value={value}
        aria-invalid={isInvalid ? 'true' : undefined}
        className="cc-textarea"
        {...props}
      />
      {showCharacterCount && maxLength !== undefined && (
        <div className="cc-textarea-counter" aria-live="polite">
          {currentLength} / {maxLength}
        </div>
      )}
    </div>
  )
})
