import type { HTMLAttributes, ReactNode } from 'react'

export interface DetailHeroProps extends Omit<HTMLAttributes<HTMLElement>, 'title'> {
  /**
   * Primary title of the detail record (e.g. document name or collection name)
   */
  title: ReactNode

  /**
   * Optional leading icon or type indicator (e.g. FileText icon or CollectionMark)
   */
  icon?: ReactNode

  /**
   * Optional descriptive text or summary
   */
  description?: ReactNode

  /**
   * Metadata badges and status chips grouped adjacent to the title
   */
  badges?: ReactNode

  /**
   * Right-aligned action buttons or links
   */
  actions?: ReactNode

  className?: string
}

/**
 * DetailHero
 *
 * Card-style header section for detail and review pages (Document Details, Approval Review, etc.).
 * Standardizes the visual treatment across the Knowledge & Governance workspace.
 */
export function DetailHero({
  title,
  icon,
  description,
  badges,
  actions,
  className = '',
  ...props
}: DetailHeroProps) {
  return (
    <header className={`cc-detail-hero ${className}`.trim()} {...props}>
      <div className="cc-detail-hero-left">
        {icon && (
          <div className="cc-detail-hero-icon" aria-hidden="true">
            {icon}
          </div>
        )}
        <div className="cc-detail-hero-info">
          <div className="cc-detail-hero-title-row">
            <h1 className="cc-detail-hero-title">{title}</h1>
            {badges && <div className="cc-detail-hero-badges">{badges}</div>}
          </div>
          {description && <p className="cc-detail-hero-desc">{description}</p>}
        </div>
      </div>

      {actions && <div className="cc-detail-hero-actions">{actions}</div>}
    </header>
  )
}
