import type { HTMLAttributes, ReactNode } from 'react'
import { CrestMark } from '../brand/CrestMark'

export interface EmptyStateProps extends Omit<HTMLAttributes<HTMLDivElement>, 'title'> {
  title: ReactNode
  description?: ReactNode
  icon?: ReactNode
  action?: ReactNode
  secondaryAction?: ReactNode
  showCrestMark?: boolean
  className?: string
}

export function EmptyState({
  title,
  description,
  icon,
  action,
  secondaryAction,
  showCrestMark = true,
  className = '',
  ...props
}: EmptyStateProps) {
  return (
    <div className={`cc-empty-state ${className}`.trim()} role="region" {...props}>
      <div className="cc-empty-state-visual">
        {icon ? (
          <div className="cc-empty-state-icon" aria-hidden="true">{icon}</div>
        ) : showCrestMark ? (
          <div className="cc-empty-state-mark" aria-hidden="true">
            <CrestMark size={36} />
          </div>
        ) : null}
      </div>

      <h3 className="cc-empty-state-title">{title}</h3>
      {description && <p className="cc-empty-state-description">{description}</p>}

      {(action || secondaryAction) && (
        <div className="cc-empty-state-actions">
          {action}
          {secondaryAction}
        </div>
      )}
    </div>
  )
}
