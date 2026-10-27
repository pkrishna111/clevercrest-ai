import type { MessageRole, Source } from '../../../app/ai-assistant/aiAssistantApi'
import { MarkdownContent } from './MarkdownContent'
import { SourceList } from './SourceList'

export interface MessageRowProps {
  role: MessageRole
  content: string
  sources?: Source[]
}

export function MessageRow({ role, content, sources }: MessageRowProps) {
  if (role === 'user') {
    return (
      <div className="ai-message-row ai-message-row-user">
        <div className="ai-user-message">
          <div className="ai-user-content-wrapper">
            <MarkdownContent content={content} role={role} />
          </div>
        </div>
      </div>
    )
  }

  return (
    <div className="ai-message-row ai-message-row-assistant">
      <div className="ai-assistant-message" aria-label="CleverCrest response">
        <div className="ai-message-content-wrapper">
          <MarkdownContent content={content} role={role} />
        </div>
        <SourceList sources={sources ?? []} />
      </div>
    </div>
  )
}
