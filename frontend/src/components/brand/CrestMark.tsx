import { Shield } from 'lucide-react'

export function CrestMark() {
  return (
    <span className="crest-mark" aria-hidden="true" style={{ display: 'inline-flex', alignItems: 'center', justifyContent: 'center' }}>
      <Shield size={20} strokeWidth={2.2} />
    </span>
  )
}
