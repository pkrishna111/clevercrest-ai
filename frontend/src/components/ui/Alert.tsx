import type { HTMLAttributes, ReactNode } from 'react'
import { CheckCircle2, AlertTriangle, AlertCircle, Info, X } from 'lucide-react'

export type AlertTone = 'info' | 'success' | 'warning' | 'error'

export interface AlertProps extends Omit<HTMLAttributes<HTMLDivElement>, 'title'> {
  tone?: AlertTone
  title?: ReactNode
  children: ReactNode
  icon?: ReactNode
  onClose?: () => void
  action?: ReactNode
  className?: string
}

function getDefaultIcon(tone: AlertTone) {
  switch (tone) {
    case 'success':
      return <CheckCircle2 size={18} className="cc-alert-icon" />
    case 'warning':
      return <AlertTriangle size={18} className="cc-alert-icon" />
    case 'error':
      return <AlertCircle size={18} className="cc-alert-icon" />
    case 'info':
    default:
      return <Info size={18} className="cc-alert-icon" />
  }
}

export function Alert({
  tone = 'info',
  title,
  children,
  icon,
  onClose,
  action,
  className = '',
  ...props
}: AlertProps) {
  const alertIcon = icon ?? getDefaultIcon(tone)

  return (
    <div
      role={tone === 'error' ? 'alert' : 'status'}
      className={`cc-alert cc-alert-${tone} ${className}`.trim()}
      {...props}
    >
      <div className="cc-alert-icon-wrap" aria-hidden="true">
        {alertIcon}
      </div>

      <div className="cc-alert-content">
        {title && <h4 className="cc-alert-title">{title}</h4>}
        <div className="cc-alert-message">{children}</div>
        {action && <div className="cc-alert-action">{action}</div>}
      </div>

      {onClose && (
        <button
          type="button"
          onClick={onClose}
          className="cc-alert-close-btn"
          aria-label="Dismiss alert"
        >
          <X size={15} />
        </button>
      )}
    </div>
  )
}
