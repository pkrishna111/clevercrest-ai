import { FolderKanban } from 'lucide-react'

export interface CollectionMarkProps {
  variant?: string
  size?: 'sm' | 'md' | 'lg'
  className?: string
}

export function CollectionMark({ size = 'md', className = '' }: CollectionMarkProps) {
  const pixelSize = size === 'sm' ? 16 : size === 'lg' ? 24 : 20

  return (
    <div
      className={`collection-mark-badge size-${size} ${className}`.trim()}
      aria-hidden="true"
    >
      <FolderKanban size={pixelSize} className="collection-mark-icon" />
    </div>
  )
}
