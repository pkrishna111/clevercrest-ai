import { useEffect, useRef, useState, type ReactNode } from 'react'

export interface DropdownMenuItem {
  id: string
  label: ReactNode
  icon?: ReactNode
  onClick?: () => void
  disabled?: boolean
  danger?: boolean
  dividerAfter?: boolean
}

export interface DropdownMenuProps {
  /** The element that triggers the menu */
  trigger: ReactNode
  items: DropdownMenuItem[]
  align?: 'left' | 'right'
  width?: string | number
  className?: string
}

export function DropdownMenu({
  trigger,
  items,
  align = 'right',
  width = '12rem',
  className = '',
}: DropdownMenuProps) {
  const [isOpen, setIsOpen] = useState(false)
  const containerRef = useRef<HTMLDivElement>(null)

  useEffect(() => {
    if (!isOpen) return

    const handleOutsideClick = (event: MouseEvent) => {
      if (containerRef.current && !containerRef.current.contains(event.target as Node)) {
        setIsOpen(false)
      }
    }

    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        setIsOpen(false)
      }
    }

    document.addEventListener('mousedown', handleOutsideClick)
    document.addEventListener('keydown', handleKeyDown)

    return () => {
      document.removeEventListener('mousedown', handleOutsideClick)
      document.removeEventListener('keydown', handleKeyDown)
    }
  }, [isOpen])

  return (
    <div className={`cc-dropdown-container ${className}`.trim()} ref={containerRef}>
      <div
        className="cc-dropdown-trigger"
        onClick={() => setIsOpen((prev) => !prev)}
        role="button"
        tabIndex={0}
        aria-haspopup="menu"
        aria-expanded={isOpen}
        onKeyDown={(e) => {
          if (e.key === 'Enter' || e.key === ' ') {
            e.preventDefault()
            setIsOpen((prev) => !prev)
          }
        }}
      >
        {trigger}
      </div>

      {isOpen && (
        <div
          className={`cc-dropdown-menu align-${align}`}
          role="menu"
          style={{ width }}
        >
          {items.map((item) => (
            <div key={item.id} className="cc-dropdown-item-wrap">
              <button
                type="button"
                role="menuitem"
                disabled={item.disabled}
                className={`cc-dropdown-item ${item.danger ? 'is-danger' : ''}`.trim()}
                onClick={() => {
                  if (item.disabled) return
                  setIsOpen(false)
                  item.onClick?.()
                }}
              >
                {item.icon && <span className="cc-dropdown-item-icon" aria-hidden="true">{item.icon}</span>}
                <span className="cc-dropdown-item-label">{item.label}</span>
              </button>
              {item.dividerAfter && <div className="cc-dropdown-divider" role="separator" />}
            </div>
          ))}
        </div>
      )}
    </div>
  )
}
