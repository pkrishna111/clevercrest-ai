import { useEffect, type ReactNode } from 'react'
import { CheckCircle2, AlertTriangle, AlertCircle, Info, X } from 'lucide-react'

export type ToastTone = 'info' | 'success' | 'warning' | 'error'

export interface ToastItem {
  id: string
  title?: ReactNode
  message: ReactNode
  tone?: ToastTone
  durationMs?: number
}

export interface ToastProps {
  toast: ToastItem
  onDismiss: (id: string) => void
}

function getToastIcon(tone: ToastTone = 'info') {
  switch (tone) {
    case 'success':
      return <CheckCircle2 size={18} className="cc-toast-icon is-success" />
    case 'warning':
      return <AlertTriangle size={18} className="cc-toast-icon is-warning" />
    case 'error':
      return <AlertCircle size={18} className="cc-toast-icon is-error" />
    case 'info':
    default:
      return <Info size={18} className="cc-toast-icon is-info" />
  }
}

export function Toast({ toast, onDismiss }: ToastProps) {
  const { id, title, message, tone = 'info', durationMs = 5000 } = toast

  useEffect(() => {
    if (durationMs <= 0) return
    const timer = setTimeout(() => {
      onDismiss(id)
    }, durationMs)
    return () => clearTimeout(timer)
  }, [id, durationMs, onDismiss])

  return (
    <div
      role="status"
      aria-live="polite"
      className={`cc-toast cc-toast-${tone}`}
    >
      <div className="cc-toast-icon-wrap" aria-hidden="true">
        {getToastIcon(tone)}
      </div>

      <div className="cc-toast-body">
        {title && <h5 className="cc-toast-title">{title}</h5>}
        <div className="cc-toast-message">{message}</div>
      </div>

      <button
        type="button"
        onClick={() => onDismiss(id)}
        className="cc-toast-close-btn"
        aria-label="Dismiss notification"
      >
        <X size={14} />
      </button>
    </div>
  )
}
