import type { HTMLAttributes, ReactNode } from 'react'

export interface FormFieldProps extends HTMLAttributes<HTMLDivElement> {
  label?: ReactNode
  htmlFor?: string
  required?: boolean
  optional?: boolean
  hint?: ReactNode
  error?: string | null
  children: ReactNode
  className?: string
}

export function FormField({
  label,
  htmlFor,
  required = false,
  optional = false,
  hint,
  error,
  children,
  className = '',
  ...props
}: FormFieldProps) {
  return (
    <div className={`cc-form-field ${error ? 'has-error' : ''} ${className}`.trim()} {...props}>
      {label && (
        <div className="cc-form-field-label-row">
          <label htmlFor={htmlFor} className="cc-form-label">
            {label}
            {required && <span className="cc-form-required" aria-hidden="true">*</span>}
            {optional && <span className="cc-form-optional">(optional)</span>}
          </label>
        </div>
      )}

      <div className="cc-form-control-wrap">
        {children}
      </div>

      {hint && !error && (
        <p className="cc-form-hint" id={htmlFor ? `${htmlFor}-hint` : undefined}>
          {hint}
        </p>
      )}

      {error && (
        <p className="cc-form-error" id={htmlFor ? `${htmlFor}-error` : undefined} role="alert">
          {error}
        </p>
      )}
    </div>
  )
}
