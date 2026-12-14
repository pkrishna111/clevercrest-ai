import type { HTMLAttributes, ReactNode } from 'react'

export interface SectionHeaderProps extends Omit<HTMLAttributes<HTMLElement>, 'title'> {
  title: ReactNode
  eyebrow?: ReactNode
  description?: ReactNode
  actions?: ReactNode
  index?: string | number
  className?: string
}

export function SectionHeader({
  title,
  eyebrow,
  description,
  actions,
  index,
  className = '',
  ...props
}: SectionHeaderProps) {
  return (
    <div className={`cc-section-header ${className}`.trim()} {...props}>
      <div className="cc-section-header-main">
        {(eyebrow || index !== undefined) && (
          <div className="cc-section-header-top">
            {index !== undefined && <span className="card-index">{index}</span>}
            {eyebrow && <p className="eyebrow cc-section-header-eyebrow">{eyebrow}</p>}
          </div>
        )}
        <h2 className="cc-section-header-title">{title}</h2>
        {description && <p className="cc-section-header-description">{description}</p>}
      </div>
      {actions && <div className="cc-section-header-actions">{actions}</div>}
    </div>
  )
}
