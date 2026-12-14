import type { ReactNode } from 'react'

export interface TabItem {
  id: string
  label: ReactNode
  count?: number | string
  icon?: ReactNode
  disabled?: boolean
}

export interface TabsProps {
  tabs: TabItem[]
  activeTab: string
  onChange: (tabId: string) => void
  variant?: 'pill' | 'underline'
  size?: 'sm' | 'md'
  fullWidth?: boolean
  ariaLabel?: string
  className?: string
}

export function Tabs({
  tabs,
  activeTab,
  onChange,
  variant = 'pill',
  size = 'md',
  fullWidth = false,
  ariaLabel = 'Navigation tabs',
  className = '',
}: TabsProps) {
  const handleKeyDown = (event: React.KeyboardEvent, index: number) => {
    const availableTabs = tabs.filter((t) => !t.disabled)
    const currentIdx = availableTabs.findIndex((t) => t.id === tabs[index].id)
    if (currentIdx === -1) return

    let nextIdx: number | null = null
    if (event.key === 'ArrowRight') {
      nextIdx = (currentIdx + 1) % availableTabs.length
    } else if (event.key === 'ArrowLeft') {
      nextIdx = (currentIdx - 1 + availableTabs.length) % availableTabs.length
    } else if (event.key === 'Home') {
      nextIdx = 0
    } else if (event.key === 'End') {
      nextIdx = availableTabs.length - 1
    }

    if (nextIdx !== null) {
      event.preventDefault()
      onChange(availableTabs[nextIdx].id)
    }
  }

  return (
    <div
      role="tablist"
      aria-label={ariaLabel}
      className={`cc-tabs cc-tabs-${variant} cc-tabs-${size} ${fullWidth ? 'cc-tabs-full-width' : ''} ${className}`.trim()}
    >
      {tabs.map((tab, idx) => {
        const isActive = tab.id === activeTab

        return (
          <button
            key={tab.id}
            role="tab"
            type="button"
            id={`tab-${tab.id}`}
            aria-selected={isActive}
            aria-controls={`panel-${tab.id}`}
            tabIndex={isActive ? 0 : -1}
            disabled={tab.disabled}
            onClick={() => onChange(tab.id)}
            onKeyDown={(e) => handleKeyDown(e, idx)}
            className={`cc-tab-button ${isActive ? 'is-active' : ''} ${tab.disabled ? 'is-disabled' : ''}`.trim()}
          >
            {tab.icon && <span className="cc-tab-icon" aria-hidden="true">{tab.icon}</span>}
            <span className="cc-tab-label">{tab.label}</span>
            {tab.count !== undefined && (
              <span className={`cc-tab-count ${isActive ? 'is-active' : ''}`}>
                {tab.count}
              </span>
            )}
          </button>
        )
      })}
    </div>
  )
}
