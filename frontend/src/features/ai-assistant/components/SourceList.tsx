import { useState } from 'react'
import { Link } from 'react-router-dom'
import { BookOpen, ChevronDown, ChevronUp, FileText } from 'lucide-react'
import type { Source } from '../../../app/ai-assistant/aiAssistantApi'
import { routePaths } from '../../../app/router/routes'

export interface SourceListProps {
  sources: Source[]
}

interface DisplayedDocument {
  key: string
  documentId?: string
  name: string
}

export function SourceList({ sources }: SourceListProps) {
  const [isExpanded, setIsExpanded] = useState(false)

  if (sources.length === 0) return null

  const countLabel = sources.length === 1 ? '1 Source' : `${sources.length} Sources`

  // Deduplicate documents: If multiple citations refer to different pages or chunks
  // of the same document, show that document only once in the dropdown.
  const uniqueDocuments: DisplayedDocument[] = Array.from(
    sources.reduce((map, source) => {
      const name = (
        source.documentName ||
        source.title.replace(/\s*\(p\.\s*[^)]+\)$/, '').trim() ||
        'Document'
      )
      const key = source.documentId || name
      if (!map.has(key)) {
        map.set(key, {
          key,
          documentId: source.documentId,
          name,
        })
      }
      return map
    }, new Map<string, DisplayedDocument>()).values()
  )

  return (
    <section className="ai-sources" aria-label="Sources used">
      <button
        type="button"
        className="ai-sources-toggle"
        onClick={() => setIsExpanded((prev) => !prev)}
        aria-expanded={isExpanded}
        aria-controls="ai-sources-details"
      >
        <BookOpen size={14} className="ai-sources-icon" aria-hidden="true" />
        <span className="ai-sources-count">{countLabel}</span>
        {isExpanded ? (
          <ChevronUp size={14} className="ai-sources-chevron" aria-hidden="true" />
        ) : (
          <ChevronDown size={14} className="ai-sources-chevron" aria-hidden="true" />
        )}
      </button>

      {isExpanded && (
        <div id="ai-sources-details" className="ai-sources-expanded-panel">
          <ul className="ai-sources-list" role="list">
            {uniqueDocuments.map((doc) => (
              <li key={doc.key} className="ai-source-item">
                {doc.documentId ? (
                  <Link
                    to={`${routePaths.documents}/${doc.documentId}`}
                    className="ai-source-link"
                    title={`Open ${doc.name}`}
                  >
                    <FileText size={15} className="ai-source-file-icon" aria-hidden="true" />
                    <span className="ai-source-name">{doc.name}</span>
                  </Link>
                ) : (
                  <div className="ai-source-link ai-source-link-disabled">
                    <FileText size={15} className="ai-source-file-icon" aria-hidden="true" />
                    <span className="ai-source-name">{doc.name}</span>
                  </div>
                )}
              </li>
            ))}
          </ul>
        </div>
      )}
    </section>
  )
}
