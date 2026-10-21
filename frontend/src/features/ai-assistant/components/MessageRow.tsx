import type { MessageRole, Source } from '../../../app/ai-assistant/aiAssistantApi'
import { SourceList } from './SourceList'

export interface MessageRowProps {
  role: MessageRole
  content: string
  sources?: Source[]
}

function renderContent(content: string, role: MessageRole) {
  const paragraphs = content
    .split('\n\n')
    .map((paragraph) => paragraph.trim())
    .filter(Boolean)

  if (paragraphs.length === 0) {
    return <p>{content}</p>
  }

  const className =
    role === 'assistant' ? 'ai-message-content' : 'ai-user-content'

  return (
    <>
      {paragraphs.map((paragraph, index) => (
        <p key={index} className={className}>
          {paragraph}
        </p>
      ))}
    </>
  )
}

export function MessageRow({ role, content, sources }: MessageRowProps) {
  if (role === 'user') {
    return (
      <div className="ai-message-row ai-message-row-user">
        <div className="ai-user-message">
          <div className="ai-user-content-wrapper">{renderContent(content, role)}</div>
        </div>
      </div>
    )
  }

  return (
    <div className="ai-message-row ai-message-row-assistant">
      <div className="ai-assistant-message" aria-label="CleverCrest response">
        <div className="ai-message-content-wrapper">{renderContent(content, role)}</div>
        <SourceList sources={sources ?? []} />
      </div>
    </div>
  )
}
