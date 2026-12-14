import type { HTMLAttributes, ReactNode } from 'react'

export interface PageContainerProps extends HTMLAttributes<HTMLDivElement> {
  children: ReactNode
  /** Maximum container width constraint. Defaults to '86rem' */
  maxWidth?: string | number
  /** Whether to add standard top and bottom page padding */
  padded?: boolean
  className?: string
}

export function PageContainer({
  children,
  maxWidth = '100%',
  padded = true,
  className = '',
  style,
  ...props
}: PageContainerProps) {
  return (
    <div
      className={`cc-page-container ${padded ? 'is-padded' : ''} ${className}`.trim()}
      style={{
        maxWidth,
        margin: '0 auto',
        width: '100%',
        ...style,
      }}
      {...props}
    >
      {children}
    </div>
  )
}
