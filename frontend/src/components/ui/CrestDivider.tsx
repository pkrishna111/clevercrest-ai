import type { HTMLAttributes } from 'react'

export interface CrestDividerProps extends HTMLAttributes<HTMLDivElement> {
  className?: string
}

/**
 * Geometric dual-bar accent divider that visually anchors page and section headers.
 * Replaces copy-pasted `<div className="crest-divider"><span/><span/></div>` markup.
 */
export function CrestDivider({ className = '', ...props }: CrestDividerProps) {
  return (
    <div className={`crest-divider ${className}`.trim()} aria-hidden="true" {...props}>
      <span />
      <span />
    </div>
  )
}
