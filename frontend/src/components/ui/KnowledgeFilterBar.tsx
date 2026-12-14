import type { HTMLAttributes, ReactNode } from 'react'

export interface KnowledgeFilterBarProps extends HTMLAttributes<HTMLDivElement> {
  /**
   * Search input element (expands to fill available space on the left of Row 1)
   */
  search?: ReactNode

  /**
   * Status filter element (typically SegmentedControl or status pills on the right of Row 1)
   */
  statusFilter?: ReactNode

  /**
   * Secondary filter element (e.g. Collection or Department Select on the left of Row 2)
   */
  filter?: ReactNode

  /**
   * Actions next to the secondary filter (e.g. "Clear filters" button)
   */
  actions?: ReactNode

  /**
   * Result count or summary display (aligned to the right of Row 2)
   */
  count?: ReactNode

  /**
   * Optional custom children if custom content or rows are needed
   */
  children?: ReactNode

  className?: string
}

/**
 * KnowledgeFilterBar
 *
 * Standardized two-row filter toolbar for Knowledge & Governance list pages.
 * - Row 1: Expansive search field (left) + Status segmented control (right)
 * - Row 2: Full-width dropdown filter + optional actions (left) + Result count (right)
 * - Responsive: Stacks cleanly on mobile without horizontal overflow
 */
export function KnowledgeFilterBar({
  search,
  statusFilter,
  filter,
  actions,
  count,
  children,
  className = '',
  ...props
}: KnowledgeFilterBarProps) {
  const hasRow1 = Boolean(search || statusFilter)
  const hasRow2 = Boolean(filter || actions || count)

  return (
    <div
      role="search"
      aria-label="Filter and search controls"
      className={`cc-knowledge-filter-bar ${className}`.trim()}
      {...props}
    >
      {hasRow1 && (
        <div className="cc-filter-bar-row cc-filter-bar-row-primary">
          {search && <div className="cc-filter-bar-search">{search}</div>}
          {statusFilter && <div className="cc-filter-bar-status">{statusFilter}</div>}
        </div>
      )}

      {hasRow2 && (
        <div className="cc-filter-bar-row cc-filter-bar-row-secondary">
          <div className="cc-filter-bar-filter-wrap">
            {filter && <div className="cc-filter-bar-filter">{filter}</div>}
            {actions && <div className="cc-filter-bar-actions">{actions}</div>}
          </div>
          {count && <div className="cc-filter-bar-count">{count}</div>}
        </div>
      )}

      {children}
    </div>
  )
}
