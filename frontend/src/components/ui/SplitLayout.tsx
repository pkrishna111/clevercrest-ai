import type { HTMLAttributes, ReactNode } from 'react'

export interface SplitLayoutProps extends HTMLAttributes<HTMLDivElement> {
  /** The master / secondary panel */
  sidebar: ReactNode
  /** The main detail workspace */
  children: ReactNode
  /** Width of the sidebar. Default: '21rem' */
  sidebarWidth?: string
  /** Position of the sidebar. Default: 'left' */
  sidebarPosition?: 'left' | 'right'
  /** Whether the sidebar sticks while scrolling. Default: true */
  stickySidebar?: boolean
  className?: string
}

export function SplitLayout({
  sidebar,
  children,
  sidebarWidth = '21rem',
  sidebarPosition = 'left',
  stickySidebar = true,
  className = '',
  style,
  ...props
}: SplitLayoutProps) {
  const isRight = sidebarPosition === 'right'

  return (
    <div
      className={`cc-split-layout ${isRight ? 'is-sidebar-right' : ''} ${className}`.trim()}
      style={{
        display: 'flex',
        gap: 'var(--space-6)',
        alignItems: 'flex-start',
        width: '100%',
        ...style,
      }}
      {...props}
    >
      {!isRight && (
        <aside
          className={`cc-split-sidebar ${stickySidebar ? 'is-sticky' : ''}`}
          style={{ width: sidebarWidth, flexShrink: 0 }}
        >
          {sidebar}
        </aside>
      )}

      <main className="cc-split-main" style={{ flex: 1, minWidth: 0 }}>
        {children}
      </main>

      {isRight && (
        <aside
          className={`cc-split-sidebar ${stickySidebar ? 'is-sticky' : ''}`}
          style={{ width: sidebarWidth, flexShrink: 0 }}
        >
          {sidebar}
        </aside>
      )}
    </div>
  )
}
