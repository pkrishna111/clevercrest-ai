import { useEffect, useRef, type ReactNode } from 'react'
import { X } from 'lucide-react'

export interface ModalProps {
  isOpen: boolean
  onClose: () => void
  title?: ReactNode
  subtitle?: ReactNode
  children: ReactNode
  footer?: ReactNode
  size?: 'sm' | 'md' | 'lg' | 'xl' | 'full'
  variant?: 'drawer' | 'dialog'
  width?: string | number
  closeOnOverlayClick?: boolean
  closeOnEsc?: boolean
  className?: string
}

export function Modal({
  isOpen,
  onClose,
  title,
  subtitle,
  children,
  footer,
  size = 'md',
  variant = 'drawer',
  width,
  closeOnOverlayClick = true,
  closeOnEsc = true,
  className = '',
}: ModalProps) {
  const dialogRef = useRef<HTMLDivElement>(null)
  const prevOpenRef = useRef(false)
  const onCloseRef = useRef(onClose)
  const closeOnEscRef = useRef(closeOnEsc)

  useEffect(() => {
    onCloseRef.current = onClose
    closeOnEscRef.current = closeOnEsc
  })

  useEffect(() => {
    if (!isOpen) {
      prevOpenRef.current = false
      return
    }

    const handleKeyDown = (event: KeyboardEvent) => {
      if (closeOnEscRef.current && event.key === 'Escape') {
        onCloseRef.current()
      }
    }

    const originalOverflow = document.body.style.overflow
    document.body.style.overflow = 'hidden'
    window.addEventListener('keydown', handleKeyDown)

    // Only focus the dialog/drawer container on initial open transition, never on subsequent parent re-renders
    if (!prevOpenRef.current) {
      prevOpenRef.current = true
      dialogRef.current?.focus()
    }

    return () => {
      document.body.style.overflow = originalOverflow
      window.removeEventListener('keydown', handleKeyDown)
    }
  }, [isOpen])

  if (!isOpen) return null

  if (variant === 'dialog') {
    return (
      <div className="cc-modal-backdrop" aria-hidden="true">
        <div
          className="cc-modal-overlay"
          onClick={closeOnOverlayClick ? onClose : undefined}
        />
        <div
          ref={dialogRef}
          role="dialog"
          aria-modal="true"
          aria-labelledby={title ? 'modal-title' : undefined}
          tabIndex={-1}
          className={`cc-modal cc-modal-${size} ${className}`.trim()}
        >
          {title && (
            <div className="cc-modal-header">
              <div>
                <h2 id="modal-title" className="cc-modal-title">
                  {title}
                </h2>
                {subtitle && <p className="cc-modal-subtitle">{subtitle}</p>}
              </div>
              <button
                type="button"
                className="cc-modal-close-btn"
                onClick={onClose}
                aria-label="Close dialog"
              >
                <X size={18} />
              </button>
            </div>
          )}

          <div className="cc-modal-body">{children}</div>

          {footer && <div className="cc-modal-footer">{footer}</div>}
        </div>
      </div>
    )
  }

  const drawerWidth = width || (
    size === 'sm' ? '28rem' :
    size === 'md' ? '36rem' :
    size === 'lg' ? '46rem' :
    size === 'xl' ? '56rem' : '100vw'
  )

  return (
    <div className="cc-drawer-backdrop" aria-hidden="true">
      <div
        className="cc-drawer-overlay"
        onClick={closeOnOverlayClick ? onClose : undefined}
      />
      <div
        ref={dialogRef}
        role="dialog"
        aria-modal="true"
        aria-labelledby={title ? 'drawer-title' : undefined}
        tabIndex={-1}
        className={`cc-drawer ${className}`.trim()}
        style={{ width: typeof drawerWidth === 'number' ? `${drawerWidth}px` : drawerWidth }}
      >
        <div className="cc-drawer-header">
          <div>
            {title && <h2 id="drawer-title" className="cc-drawer-title">{title}</h2>}
            {subtitle && <p className="cc-drawer-subtitle">{subtitle}</p>}
          </div>
          <button
            type="button"
            className="cc-drawer-close-btn"
            onClick={onClose}
            aria-label="Close panel"
          >
            <X size={18} />
          </button>
        </div>

        <div className="cc-drawer-body">{children}</div>

        {footer && <div className="cc-drawer-footer">{footer}</div>}
      </div>
    </div>
  )
}
