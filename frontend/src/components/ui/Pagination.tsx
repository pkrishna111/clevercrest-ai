import { ChevronLeft, ChevronRight } from 'lucide-react'

export interface PaginationProps {
  currentPage: number
  totalPages: number
  totalItems?: number
  pageSize?: number
  pageSizeOptions?: number[]
  onPageChange: (page: number) => void
  onPageSizeChange?: (pageSize: number) => void
  className?: string
}

export function Pagination({
  currentPage,
  totalPages,
  totalItems,
  pageSize,
  pageSizeOptions = [10, 25, 50],
  onPageChange,
  onPageSizeChange,
  className = '',
}: PaginationProps) {
  if (totalPages <= 1 && !totalItems) return null

  const canPrev = currentPage > 1
  const canNext = currentPage < totalPages

  // Generate page numbers with ellipses
  const getPageNumbers = () => {
    const pages: (number | 'ellipsis')[] = []
    if (totalPages <= 7) {
      for (let i = 1; i <= totalPages; i++) pages.push(i)
    } else {
      pages.push(1)
      if (currentPage > 3) pages.push('ellipsis')
      const start = Math.max(2, currentPage - 1)
      const end = Math.min(totalPages - 1, currentPage + 1)
      for (let i = start; i <= end; i++) pages.push(i)
      if (currentPage < totalPages - 2) pages.push('ellipsis')
      pages.push(totalPages)
    }
    return pages
  }

  return (
    <nav className={`cc-pagination ${className}`.trim()} aria-label="Pagination Navigation">
      {totalItems !== undefined && (
        <div className="cc-pagination-summary">
          Showing {pageSize ? Math.min((currentPage - 1) * pageSize + 1, totalItems) : 1} to{' '}
          {pageSize ? Math.min(currentPage * pageSize, totalItems) : totalItems} of {totalItems} items
        </div>
      )}

      <div className="cc-pagination-controls">
        {onPageSizeChange && pageSize && (
          <div className="cc-pagination-size-select">
            <label htmlFor="pagination-page-size" className="cc-pagination-label">Rows:</label>
            <select
              id="pagination-page-size"
              value={pageSize}
              onChange={(e) => onPageSizeChange(Number(e.target.value))}
              className="cc-pagination-select"
            >
              {pageSizeOptions.map((opt) => (
                <option key={opt} value={opt}>
                  {opt}
                </option>
              ))}
            </select>
          </div>
        )}

        <button
          type="button"
          onClick={() => onPageChange(currentPage - 1)}
          disabled={!canPrev}
          aria-label="Previous page"
          className="cc-pagination-btn cc-pagination-prev"
        >
          <ChevronLeft size={16} />
          <span>Previous</span>
        </button>

        <div className="cc-pagination-pages">
          {getPageNumbers().map((p, idx) => {
            if (p === 'ellipsis') {
              return (
                <span key={`ellipsis-${idx}`} className="cc-pagination-ellipsis" aria-hidden="true">
                  …
                </span>
              )
            }
            const isCurrent = p === currentPage
            return (
              <button
                key={p}
                type="button"
                onClick={() => onPageChange(p)}
                aria-current={isCurrent ? 'page' : undefined}
                className={`cc-pagination-page-btn ${isCurrent ? 'is-active' : ''}`}
              >
                {p}
              </button>
            )
          })}
        </div>

        <button
          type="button"
          onClick={() => onPageChange(currentPage + 1)}
          disabled={!canNext}
          aria-label="Next page"
          className="cc-pagination-btn cc-pagination-next"
        >
          <span>Next</span>
          <ChevronRight size={16} />
        </button>
      </div>
    </nav>
  )
}
