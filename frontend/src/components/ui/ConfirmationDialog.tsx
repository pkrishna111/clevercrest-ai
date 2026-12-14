import { useState, type ReactNode } from 'react'
import { AlertTriangle, AlertCircle, Info } from 'lucide-react'
import { Modal } from './Modal'
import { Button } from './Button'

export interface ConfirmationDialogProps {
  isOpen: boolean
  onClose: () => void
  onConfirm: () => void | Promise<void>
  title: string
  message: ReactNode
  confirmLabel?: string
  cancelLabel?: string
  variant?: 'danger' | 'warning' | 'primary'
  isLoading?: boolean
  className?: string
}

export function ConfirmationDialog({
  isOpen,
  onClose,
  onConfirm,
  title,
  message,
  confirmLabel = 'Confirm',
  cancelLabel = 'Cancel',
  variant = 'danger',
  isLoading = false,
  className = '',
}: ConfirmationDialogProps) {
  const [internalLoading, setInternalLoading] = useState(false)
  const isSubmitting = isLoading || internalLoading

  const handleConfirm = async () => {
    try {
      setInternalLoading(true)
      await onConfirm()
    } finally {
      setInternalLoading(false)
    }
  }

  const icon = variant === 'danger'
    ? <AlertCircle className="cc-confirm-icon is-danger" size={24} />
    : variant === 'warning'
      ? <AlertTriangle className="cc-confirm-icon is-warning" size={24} />
      : <Info className="cc-confirm-icon is-primary" size={24} />

  return (
    <Modal
      isOpen={isOpen}
      onClose={isSubmitting ? () => {} : onClose}
      size="sm"
      variant="dialog"
      className={`cc-confirm-dialog ${className}`.trim()}
      footer={
        <div style={{ display: 'flex', justifyContent: 'flex-end', gap: 'var(--space-3)', width: '100%' }}>
          <Button
            variant="secondary"
            onClick={onClose}
            disabled={isSubmitting}
          >
            {cancelLabel}
          </Button>
          <Button
            variant={variant === 'danger' ? 'danger' : 'primary'}
            onClick={() => void handleConfirm()}
            isLoading={isSubmitting}
          >
            {confirmLabel}
          </Button>
        </div>
      }
    >
      <div className="cc-confirm-content">
        <div className="cc-confirm-icon-wrap" aria-hidden="true">
          {icon}
        </div>
        <div className="cc-confirm-text">
          <h3 className="cc-confirm-title">{title}</h3>
          <div className="cc-confirm-message">{message}</div>
        </div>
      </div>
    </Modal>
  )
}
