import type { HTMLAttributes, ReactNode } from 'react'

export interface CardProps extends HTMLAttributes<HTMLDivElement> {
  children: ReactNode
  header?: ReactNode
  footer?: ReactNode
  variant?: 'default' | 'elevated' | 'sunken' | 'accent' | 'critical' | 'ghost'
  padding?: 'none' | 'sm' | 'md' | 'lg'
  interactive?: boolean
  className?: string
}

export function Card({
  children,
  header,
  footer,
  variant = 'default',
  padding = 'md',
  interactive = false,
  className = '',
  ...props
}: CardProps) {
  return (
    <article
      className={`cc-card cc-card-${variant} cc-card-pad-${padding} ${interactive ? 'is-interactive' : ''} ${className}`.trim()}
      {...props}
    >
      {header && <div className="cc-card-header">{header}</div>}
      <div className="cc-card-body">{children}</div>
      {footer && <div className="cc-card-footer">{footer}</div>}
    </article>
  )
}
