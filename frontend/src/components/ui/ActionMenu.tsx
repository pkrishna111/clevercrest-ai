import { MoreHorizontal } from 'lucide-react'
import { DropdownMenu, type DropdownMenuItem } from './DropdownMenu'

export interface ActionMenuProps {
  items: DropdownMenuItem[]
  ariaLabel?: string
  align?: 'left' | 'right'
  width?: string | number
  className?: string
}

export function ActionMenu({
  items,
  ariaLabel = 'Row actions',
  align = 'right',
  width = '11rem',
  className = '',
}: ActionMenuProps) {
  return (
    <DropdownMenu
      align={align}
      width={width}
      className={className}
      trigger={
        <button
          type="button"
          aria-label={ariaLabel}
          className="cc-icon-btn cc-icon-btn-ghost cc-icon-btn-sm"
        >
          <MoreHorizontal size={16} />
        </button>
      }
      items={items}
    />
  )
}
