import { useEffect, useRef, type ReactNode } from 'react'
import { X } from 'lucide-react'

export interface DrawerProps {
  isOpen: boolean
  onClose: () => void
  title?: ReactNode
  subtitle?: ReactNode
  children: ReactNode
  footer?: ReactNode
  width?: string | number
  closeOnOverlayClick?: boolean
  closeOnEsc?: boolean
  className?: string
}

export function Drawer({
  isOpen,
  onClose,
  title,
  subtitle,
  children,
  footer,
  width = '28rem',
  closeOnOverlayClick = true,
  closeOnEsc = true,
  className = '',
}: DrawerProps) {
  const drawerRef = useRef<HTMLDivElement>(null)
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

    // Only focus the drawer container on initial open transition, never on subsequent parent re-renders
    if (!prevOpenRef.current) {
      prevOpenRef.current = true
      drawerRef.current?.focus()
    }

    return () => {
      document.body.style.overflow = originalOverflow
      window.removeEventListener('keydown', handleKeyDown)
    }
  }, [isOpen])

  if (!isOpen) return null

  return (
    <div className="cc-drawer-backdrop" aria-hidden="true">
      <div
        className="cc-drawer-overlay"
        onClick={closeOnOverlayClick ? onClose : undefined}
      />
      <div
        ref={drawerRef}
        role="dialog"
        aria-modal="true"
        aria-labelledby={title ? 'drawer-title' : undefined}
        tabIndex={-1}
        className={`cc-drawer ${className}`.trim()}
        style={{ width: typeof width === 'number' ? `${width}px` : width }}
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
