import { useEffect, useRef, useState } from 'react'
import {
  AI_ASSISTANT_STATUS,
  askAssistant,
  suggestedPrompts,
  type AskAssistantResult,
  type Source,
} from '../../app/ai-assistant/aiAssistantApi'
import { COMPOSER_INPUT_ID, Composer } from './components/Composer'
import { MessageRow } from './components/MessageRow'
import { SuggestedPrompts } from './components/SuggestedPrompts'

type Turn =
  | { id: string; role: 'user'; content: string }
  | { id: string; role: 'assistant'; content: string; sources: Source[] }

type ThreadStatus = 'idle' | 'loading'

function describeError(result: AskAssistantResult | null): string {
  if (!result) return 'CleverCrest could not respond to this question.'
  if (result.kind === 'unauthenticated') {
    return 'Your session has ended. Sign in again to ask CleverCrest a question.'
  }
  if (result.kind === 'forbidden') {
    return 'You do not have permission to use the AI Assistant.'
  }
  if (result.kind === 'network') {
    return 'CleverCrest could not be reached. Check your connection and try again.'
  }
  return 'CleverCrest could not complete this request. Try again shortly.'
}

export function AIAssistantPage() {
  const [turns, setTurns] = useState<Turn[]>([])
  const [status, setStatus] = useState<ThreadStatus>('idle')
  const [error, setError] = useState<AskAssistantResult | null>(null)
  const [draft, setDraft] = useState('')

  const isActiveRef = useRef(true)
  const requestIdRef = useRef(0)
  const threadEndRef = useRef<HTMLDivElement>(null)

  useEffect(() => {
    isActiveRef.current = true
    return () => {
      isActiveRef.current = false
    }
  }, [])

  useEffect(() => {
    threadEndRef.current?.scrollIntoView({ block: 'end' })
  }, [turns, status])

  const send = async (rawQuestion: string) => {
    const question = rawQuestion.trim()
    if (!question || status === 'loading') return

    requestIdRef.current += 1
    const requestId = requestIdRef.current

    setTurns((previous) => [
      ...previous,
      { id: `user-${requestId}`, role: 'user', content: question },
    ])
    setStatus('loading')
    setError(null)

    const result = await askAssistant(question)
    if (!isActiveRef.current || requestIdRef.current !== requestId) return

    if (result.kind === 'success') {
      setTurns((previous) => [
        ...previous,
        {
          id: `assistant-${requestId}`,
          role: 'assistant',
          content: result.answer.answer,
          sources: result.answer.sources,
        },
      ])
      setStatus('idle')
      return
    }

    setStatus('idle')
    setError(result)
  }

  const handleSubmit = (message: string) => {
    setDraft('')
    void send(message)
  }

  const handleSuggestedPrompt = (prompt: string) => {
    if (status === 'loading') return
    setDraft(prompt)
    document.getElementById(COMPOSER_INPUT_ID)?.focus()
  }

  const handleRetry = () => {
    const lastQuestion = [...turns].reverse().find((turn) => turn.role === 'user')
    if (!lastQuestion) return
    setError(null)
    void send(lastQuestion.content)
  }

  const hasConversation = turns.length > 0

  return (
    <section className="ai-assistant-page" aria-labelledby="ai-assistant-title">
      <header className="ai-assistant-header">
        <div className="crest-divider" aria-hidden="true"><span /><span /></div>
        <p className="eyebrow">Knowledge</p>
        <h1 id="ai-assistant-title" className="ai-assistant-title">AI Assistant</h1>
        <p className="ai-assistant-subcopy">
          Ask about your organization&apos;s knowledge. CleverCrest answers from
          approved, fully processed documents and shows the metadata of every
          source it used.
        </p>
      </header>

      <div className="ai-thread">
        {!hasConversation && (
          <div className="ai-empty-state">
            <div className="ai-empty-mark" aria-hidden="true"><i /><i /><i /></div>
            <h2 className="ai-empty-title">CleverCrest</h2>
            <p className="ai-empty-copy">
              Ask about your organization&apos;s knowledge.
            </p>
          </div>
        )}

        {turns.map((turn) => (
          <div className="ai-turn" key={turn.id}>
            <MessageRow
              role={turn.role}
              content={turn.content}
              sources={turn.role === 'assistant' ? turn.sources : undefined}
            />
          </div>
        ))}

        {status === 'loading' && (
          <div className="ai-turn">
            <div className="ai-status" role="status" aria-live="polite">
              <span className="ai-status-bar" aria-hidden="true" />
              <p className="ai-status-text">CleverCrest is composing a response…</p>
            </div>
          </div>
        )}

        {error && (
          <div className="ai-turn">
            <div className="ai-error" role="alert" aria-live="assertive">
              <p className="eyebrow ai-error-eyebrow">Unavailable</p>
              <p className="ai-error-text">{describeError(error)}</p>
              <button type="button" className="ai-error-retry" onClick={handleRetry}>
                Try again
              </button>
            </div>
          </div>
        )}

        <div ref={threadEndRef} aria-hidden="true" />
      </div>

      {!hasConversation && (
        <SuggestedPrompts
          prompts={suggestedPrompts}
          onSelect={(prompt) => handleSuggestedPrompt(prompt.prompt)}
        />
      )}

      <p className="ai-preview-notice">{AI_ASSISTANT_STATUS.message}</p>

      <Composer
        value={draft}
        onChange={setDraft}
        onSubmit={handleSubmit}
        disabled={status === 'loading'}
      />
    </section>
  )
}

export default AIAssistantPage
