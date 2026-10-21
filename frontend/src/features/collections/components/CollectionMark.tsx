import type { CollectionMarkVariant } from '../../../app/collections/collectionsApi'

export interface CollectionMarkProps {
  variant: CollectionMarkVariant
  className?: string
}

export function CollectionMark({ variant, className }: CollectionMarkProps) {
  const classes = ['collection-mark', `collection-mark-${variant}`]
  if (className) classes.push(className)

  return (
    <span className={classes.join(' ')} aria-hidden="true">
      <i /><i /><i /><i />
    </span>
  )
}
