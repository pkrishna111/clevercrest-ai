import type { Source } from '../../../app/ai-assistant/aiAssistantApi'
import { StatusChip } from '../../../components/ui/StatusChip'

export interface SourceListProps {
  sources: Source[]
}

export function SourceList({ sources }: SourceListProps) {
  if (sources.length === 0) return null

  return (
    <section className="ai-sources" aria-label="Sources used">
      <p className="eyebrow ai-sources-title">Sources used</p>
      <ul className="ai-sources-list" role="list">
        {sources.map((source) => (
          <li key={source.id} className="ai-source-item">
            <span className="ai-source-title">
              {source.title}
              {' · '}
              {source.version}
            </span>
            <StatusChip status={source.status} />
          </li>
        ))}
      </ul>
    </section>
  )
}
