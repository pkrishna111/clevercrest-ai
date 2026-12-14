import type { HTMLAttributes, ReactNode } from 'react'
import { CrestDivider } from './CrestDivider'

export interface PageHeaderProps extends Omit<HTMLAttributes<HTMLElement>, 'title'> {
  title: ReactNode
  eyebrow?: ReactNode
  description?: ReactNode
  breadcrumbs?: ReactNode
  actions?: ReactNode
  contextPill?: ReactNode
  showCrestDivider?: boolean
  compact?: boolean
  className?: string
}

export function PageHeader({
  title,
  eyebrow,
  description,
  breadcrumbs,
  actions,
  contextPill,
  showCrestDivider = true,
  compact = false,
  className = '',
  ...props
}: PageHeaderProps) {
  return (
    <header className={`cc-page-header ${compact ? 'is-compact' : ''} ${className}`.trim()} {...props}>
      {breadcrumbs && <nav className="cc-page-header-breadcrumbs" aria-label="Breadcrumb">{breadcrumbs}</nav>}
      {showCrestDivider && <CrestDivider />}
      
      <div className="cc-page-header-row">
        <div className="cc-page-header-main">
          {eyebrow && <p className="eyebrow cc-page-header-eyebrow">{eyebrow}</p>}
          <div className="cc-page-header-title-wrap">
            <h1 className="cc-page-header-title">{title}</h1>
            {contextPill && <div className="cc-page-header-pill">{contextPill}</div>}
          </div>
          {description && <p className="cc-page-header-description">{description}</p>}
        </div>

        {actions && <div className="cc-page-header-actions">{actions}</div>}
      </div>
    </header>
  )
}
