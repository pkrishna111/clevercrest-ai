import type { ReactNode } from 'react'
import { Skeleton } from './Skeleton'
import { EmptyState } from './EmptyState'

export interface ColumnDef<T> {
  key: string
  header: ReactNode
  cell?: (row: T, index: number) => ReactNode
  accessor?: keyof T
  width?: string | number
  align?: 'left' | 'center' | 'right'
  headerAlign?: 'left' | 'center' | 'right'
}

export interface DataTableProps<T> {
  columns: ColumnDef<T>[]
  data: T[]
  keyExtractor: (row: T, index: number) => string
  isLoading?: boolean
  emptyState?: ReactNode
  emptyTitle?: string
  emptyDescription?: string
  onRowClick?: (row: T) => void
  rowActions?: (row: T) => ReactNode
  ariaLabel?: string
  striped?: boolean
  dense?: boolean
  stickyHeader?: boolean
  className?: string
}

export function DataTable<T>({
  columns,
  data,
  keyExtractor,
  isLoading = false,
  emptyState,
  emptyTitle = 'No records found',
  emptyDescription = 'There are no items to display in this table.',
  onRowClick,
  rowActions,
  ariaLabel = 'Data table',
  striped = false,
  dense = false,
  stickyHeader = false,
  className = '',
}: DataTableProps<T>) {
  const colSpan = columns.length + (rowActions ? 1 : 0)

  return (
    <div className={`cc-table-container ${stickyHeader ? 'is-sticky-header' : ''} ${className}`.trim()}>
      <table className={`cc-table ${striped ? 'is-striped' : ''} ${dense ? 'is-dense' : ''}`} aria-label={ariaLabel}>
        <thead>
          <tr>
            {columns.map((col) => (
              <th
                key={col.key}
                scope="col"
                style={{
                  width: col.width,
                  textAlign: col.headerAlign || col.align || 'left',
                }}
              >
                {col.header}
              </th>
            ))}
            {rowActions && (
              <th scope="col" style={{ width: '4rem', textAlign: 'right' }}>
                <span className="cc-sr-only">Actions</span>
              </th>
            )}
          </tr>
        </thead>

        <tbody>
          {isLoading ? (
            // Skeleton loader rows
            Array.from({ length: 4 }).map((_, rIdx) => (
              <tr key={`skeleton-row-${rIdx}`}>
                {columns.map((_col, cIdx) => (
                  <td key={`skeleton-cell-${cIdx}`}>
                    <Skeleton height="1.25rem" width={cIdx === 0 ? '70%' : '50%'} />
                  </td>
                ))}
                {rowActions && (
                  <td>
                    <Skeleton height="1.25rem" width="2rem" style={{ marginLeft: 'auto' }} />
                  </td>
                )}
              </tr>
            ))
          ) : data.length === 0 ? (
            // Empty state row
            <tr>
              <td colSpan={colSpan} className="cc-table-empty-cell">
                {emptyState || (
                  <EmptyState
                    title={emptyTitle}
                    description={emptyDescription}
                    showCrestMark={false}
                  />
                )}
              </td>
            </tr>
          ) : (
            // Populated rows
            data.map((row, index) => {
              const rowKey = keyExtractor(row, index)
              const isClickable = Boolean(onRowClick)

              return (
                <tr
                  key={rowKey}
                  onClick={isClickable ? () => onRowClick?.(row) : undefined}
                  className={isClickable ? 'is-clickable' : undefined}
                  tabIndex={isClickable ? 0 : undefined}
                  onKeyDown={
                    isClickable
                      ? (e) => {
                          if (e.key === 'Enter' || e.key === ' ') {
                            e.preventDefault()
                            onRowClick?.(row)
                          }
                        }
                      : undefined
                  }
                >
                  {columns.map((col) => {
                    const content = col.cell
                      ? col.cell(row, index)
                      : col.accessor
                        ? (row[col.accessor] as ReactNode)
                        : null

                    return (
                      <td
                        key={`${rowKey}-${col.key}`}
                        data-label={typeof col.header === 'string' ? col.header : col.key}
                        style={{ textAlign: col.align || 'left' }}
                      >
                        {content}
                      </td>
                    )
                  })}

                  {rowActions && (
                    <td className="cc-table-actions-cell" style={{ textAlign: 'right' }}>
                      {rowActions(row)}
                    </td>
                  )}
                </tr>
              )
            })
          )}
        </tbody>
      </table>
    </div>
  )
}
