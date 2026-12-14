import { useCallback, useEffect, useRef, useState } from 'react'
import {
  AI_ASSISTANT_STATUS,
  suggestedPrompts,
  type Source,
} from '../../app/ai-assistant/aiAssistantApi'
import {
  listConversations,
  createConversation,
  updateConversationTitle,
  deleteConversation,
  listMessages,
  sendChatMessage,
  type Conversation,
  type MessageSourceCitation,
  type ChatMessageResult,
} from '../../app/conversations/conversationsApi'
import { getActiveOrganizationId } from '../../features/roles-permissions/rolesPermissionsApi'
import { COMPOSER_INPUT_ID, Composer } from './components/Composer'
import { MessageRow } from './components/MessageRow'
import { SuggestedPrompts } from './components/SuggestedPrompts'
import { ConversationList } from './components/ConversationList'

type Turn =
  | { id: string; role: 'user'; content: string }
  | { id: string; role: 'assistant'; content: string; sources: Source[] }

type ThreadStatus = 'idle' | 'loading'

function mapCitationToSource(c: MessageSourceCitation, index: number): Source {
  const pageLabel = c.page_number != null ? ` (p. ${c.page_number})` : ''
  return {
    id: `${c.document_id}-${c.document_version_id}-${c.page_number ?? index}`,
    title: `${c.document_name}${pageLabel}`,
    documentName: c.document_name,
    version: `v${c.version_number}`,
    collectionName: c.collection_name,
    pageNumber: c.page_number,
    snippet: c.snippet,
    documentId: c.document_id,
    documentVersionId: c.document_version_id,
  }
}

function generateTurnId(): string {
  if (typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function') {
    return crypto.randomUUID()
  }
  return `turn-${Date.now()}-${Math.random().toString(36).substring(2, 9)}`
}

function describeError(result: ChatMessageResult | null): string {
  if (!result) return 'CleverCrest could not respond to this question.'
  if (result.kind === 'unauthenticated') {
    return 'Your session has ended. Sign in again to ask CleverCrest a question.'
  }
  if (result.kind === 'forbidden') {
    return result.message || 'You do not have permission to use the AI Assistant.'
  }
  if (result.kind === 'network') {
    return 'CleverCrest could not be reached. Check your connection and try again.'
  }
  if (result.kind === 'error') {
    return result.message || 'CleverCrest could not complete this request. Try again shortly.'
  }
  return 'CleverCrest could not complete this request. Try again shortly.'
}

export function AIAssistantPage() {
  const [turns, setTurns] = useState<Turn[]>([])
  const [status, setStatus] = useState<ThreadStatus>('idle')
  const [error, setError] = useState<ChatMessageResult | null>(null)
  const [draft, setDraft] = useState('')
  const [savedDraft, setSavedDraft] = useState('')

  // Conversation state
  const [conversations, setConversations] = useState<Conversation[]>([])
  const [activeConversationId, setActiveConversationId] = useState<string | null>(null)
  const [isLoadingConversations, setIsLoadingConversations] = useState(true)
  const [isLoadingMessages, setIsLoadingMessages] = useState(false)
  const [isActionLoading, setIsActionLoading] = useState(false)
  const [conversationError, setConversationError] = useState<string | null>(null)

  const isActiveRef = useRef(true)
  const requestIdRef = useRef(0)
  const threadEndRef = useRef<HTMLDivElement>(null)
  const lastOrgIdRef = useRef<string | null>(getActiveOrganizationId())
  const activeConversationIdRef = useRef<string | null>(activeConversationId)
  const lastTurnIdRef = useRef<string | null>(null)

  useEffect(() => {
    activeConversationIdRef.current = activeConversationId
  }, [activeConversationId])

  useEffect(() => {
    let cancelled = false

    const run = async () => {
      await Promise.resolve()
      if (cancelled || !isActiveRef.current) return

      if (!activeConversationId) {
        setTurns([])
        return
      }

      setIsLoadingMessages(true)
      setError(null)
      const result = await listMessages(activeConversationId)
      if (cancelled || !isActiveRef.current) return
      setIsLoadingMessages(false)

      if (result.kind === 'success') {
        setTurns(
          result.messages.map((m) => ({
            id: m.id,
            role: m.role === 'assistant' ? 'assistant' : 'user',
            content: m.content,
            sources: (m.sources || []).map(mapCitationToSource),
          })),
        )
      } else {
        setTurns([])
      }
    }

    void run()

    return () => {
      cancelled = true
    }
  }, [activeConversationId])

  const fetchConversations = useCallback(async () => {
    setIsLoadingConversations(true)
    setConversationError(null)

    const result = await listConversations()
    if (!isActiveRef.current) return

    setIsLoadingConversations(false)
    if (result.kind === 'success') {
      setConversations(result.conversations)
      setActiveConversationId((prev) => prev ?? (result.conversations.length > 0 ? result.conversations[0].id : null))
    } else if (result.kind === 'unauthenticated') {
      setConversationError('Session expired. Please log in again.')
    } else if (result.kind === 'forbidden') {
      setConversationError('You do not have access to conversations in this organization.')
    } else {
      setConversationError('Could not load conversations. Please try again.')
    }
  }, [])

  useEffect(() => {
    let cancelled = false
    isActiveRef.current = true

    void (async () => {
      const result = await listConversations()
      if (cancelled || !isActiveRef.current) return
      setIsLoadingConversations(false)
      if (result.kind === 'success') {
        setConversations(result.conversations)
        setActiveConversationId((prev) => prev ?? (result.conversations.length > 0 ? result.conversations[0].id : null))
      } else if (result.kind === 'unauthenticated') {
        setConversationError('Session expired. Please log in again.')
      } else if (result.kind === 'forbidden') {
        setConversationError('You do not have access to conversations in this organization.')
      } else {
        setConversationError('Could not load conversations. Please try again.')
      }
    })()

    // Poll or listen for organization switches in localStorage
    const interval = window.setInterval(() => {
      const currentOrgId = getActiveOrganizationId()
      if (currentOrgId !== lastOrgIdRef.current) {
        lastOrgIdRef.current = currentOrgId
        setActiveConversationId(null)
        setTurns([])
        void fetchConversations()
      }
    }, 1500)

    return () => {
      cancelled = true
      isActiveRef.current = false
      window.clearInterval(interval)
    }
  }, [fetchConversations])

  useEffect(() => {
    threadEndRef.current?.scrollIntoView({ block: 'end' })
  }, [turns, status])

  const handleNewConversation = async () => {
    setIsActionLoading(true)
    setConversationError(null)

    const result = await createConversation()
    if (!isActiveRef.current) return
    setIsActionLoading(false)

    if (result.kind === 'success') {
      setConversations((prev) => [result.conversation, ...prev])
      setActiveConversationId(result.conversation.id)
      setTurns([])
      setError(null)
    } else if (result.kind === 'unauthenticated') {
      setConversationError('Session expired. Please log in again.')
    } else if (result.kind === 'forbidden') {
      setConversationError('You do not have permission to create conversations.')
    } else {
      setConversationError(
        result.kind === 'error' ? result.message : 'Failed to create conversation.',
      )
    }
  }

  const handleSelectConversation = (id: string) => {
    if (id === activeConversationId) return
    setActiveConversationId(id)
    setTurns([])
    setError(null)
  }

  const handleRenameConversation = async (id: string, newTitle: string): Promise<boolean> => {
    setIsActionLoading(true)
    setConversationError(null)

    const result = await updateConversationTitle(id, newTitle)
    if (!isActiveRef.current) return false
    setIsActionLoading(false)

    if (result.kind === 'success') {
      setConversations((prev) =>
        prev.map((c) => (c.id === id ? { ...c, title: result.conversation.title, updated_at: result.conversation.updated_at } : c)),
      )
      return true
    }

    setConversationError(
      result.kind === 'error' ? result.message : 'Failed to update conversation title.',
    )
    return false
  }

  const handleDeleteConversation = async (id: string): Promise<boolean> => {
    setIsActionLoading(true)
    setConversationError(null)

    const result = await deleteConversation(id)
    if (!isActiveRef.current) return false
    setIsActionLoading(false)

    if (result.kind === 'success') {
      setConversations((prev) => {
        const next = prev.filter((c) => c.id !== id)
        if (activeConversationId === id) {
          setActiveConversationId(next.length > 0 ? next[0].id : null)
          setTurns([])
        }
        return next
      })
      return true
    }

    setConversationError(
      result.kind === 'error' ? result.message : 'Failed to delete conversation.',
    )
    return false
  }

  const send = async (rawQuestion: string, retryTurnId?: string) => {
    const question = rawQuestion.trim()
    if (!question || status === 'loading') return

    // Auto-create a conversation if none exists
    let targetConvId = activeConversationId
    if (!targetConvId) {
      const createRes = await createConversation()
      if (createRes.kind === 'success') {
        setConversations((prev) => [createRes.conversation, ...prev])
        setActiveConversationId(createRes.conversation.id)
        targetConvId = createRes.conversation.id
      } else {
        setError({
          kind: 'error',
          status: 500,
          message: 'Could not create a conversation session.',
        })
        return
      }
    }

    requestIdRef.current += 1
    const requestId = requestIdRef.current
    const turnId = retryTurnId || generateTurnId()
    lastTurnIdRef.current = turnId

    // Optimistically render user question turn if not already displayed
    setTurns((previous) => {
      const alreadyHasQuestion = previous.some(
        (t) => t.role === 'user' && t.content === question && !t.id.startsWith('user-'),
      )
      if (alreadyHasQuestion && retryTurnId) {
        return previous
      }
      return [
        ...previous.filter((t) => !t.id.startsWith('user-')),
        { id: `user-${requestId}`, role: 'user', content: question },
      ]
    })
    setStatus('loading')
    setError(null)

    // Execute Module 18 end-to-end chat turn with turn idempotency key
    const result = await sendChatMessage(targetConvId, {
      message: question,
      idempotency_key: turnId,
    })

    // Ignore response if component unmounted or user switched conversation
    if (!isActiveRef.current || activeConversationIdRef.current !== targetConvId) return

    if (result.kind === 'success') {
      const { user_message, assistant_message, sources, conversation_title } = result.data
      setTurns((previous) => {
        const withoutOptimistic = previous.filter((t) => t.id !== `user-${requestId}`)
        const withoutDupUser = withoutOptimistic.filter((t) => t.id !== user_message.id)
        return [
          ...withoutDupUser,
          {
            id: user_message.id,
            role: 'user',
            content: user_message.content,
          },
          {
            id: assistant_message.id,
            role: 'assistant',
            content: assistant_message.content,
            sources: (sources || []).map(mapCitationToSource),
          },
        ]
      })

      // Update conversations list: apply new title if auto-generated, bump updated_at, and re-sort
      setConversations((prev) => {
        const updated = prev.map((conv) => {
          if (conv.id === targetConvId) {
            return {
              ...conv,
              title: conversation_title || conv.title,
              updated_at: new Date().toISOString(),
            }
          }
          return conv
        })
        return [...updated].sort(
          (a, b) => new Date(b.updated_at).getTime() - new Date(a.updated_at).getTime(),
        )
      })

      setStatus('idle')
      lastTurnIdRef.current = null
      setSavedDraft('')
      return
    }

    setStatus('idle')
    setError(result)

    // Persistence reconciliation:
    // If request failed before server persistence (401, 403, 404, 422):
    // Remove optimistic turn and restore draft back into input editor.
    const isPrePersistenceError =
      result.kind === 'unauthenticated' ||
      result.kind === 'forbidden' ||
      result.kind === 'not_found' ||
      (result.kind === 'error' &&
        (result.status === 400 ||
          result.status === 401 ||
          result.status === 403 ||
          result.status === 404 ||
          result.status === 422))

    if (isPrePersistenceError) {
      setTurns((previous) => previous.filter((t) => t.id !== `user-${requestId}`))
      if (savedDraft) {
        setDraft(savedDraft)
      }
    } else {
      // Post-persistence failure (504, 502, 500, 429, or network failure):
      // User message is safely stored on server; reconcile turns from server messages.
      const historyRes = await listMessages(targetConvId)
      if (historyRes.kind === 'success' && activeConversationIdRef.current === targetConvId) {
        setTurns(
          historyRes.messages.map((m) => ({
            id: m.id,
            role: m.role === 'assistant' ? 'assistant' : 'user',
            content: m.content,
            sources: (m.sources || []).map(mapCitationToSource),
          })),
        )
      }
    }
  }

  const handleSubmit = (message: string) => {
    setSavedDraft(message)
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
    void send(lastQuestion.content, lastTurnIdRef.current || undefined)
  }

  const handleRestoreDraft = () => {
    if (savedDraft) {
      setDraft(savedDraft)
      setError(null)
      document.getElementById(COMPOSER_INPUT_ID)?.focus()
    }
  }

  const hasConversation = turns.length > 0

  return (
    <div className="ai-assistant-container">
      <section className="ai-assistant-page" aria-labelledby="ai-assistant-title">
        <div className="ai-thread">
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
          {isLoadingMessages ? (
            <div className="ai-turn">
              <div className="ai-status" role="status" aria-live="polite">
                <span className="ai-status-bar" aria-hidden="true" />
                <p className="ai-status-text">Loading conversation history…</p>
              </div>
            </div>
          ) : (
            <>
              {!hasConversation && (
                <div className="ai-empty-state">
                  <div className="ai-empty-mark" aria-hidden="true"><i /><i /><i /></div>
                  <h2 className="ai-empty-title">CleverCrest</h2>
                  <p className="ai-empty-copy">
                    Ask about your organization&apos;s knowledge.
                  </p>
                </div>
              )}

              {turns.map((turn, index) => {
                const isLast = index === turns.length - 1
                const nextTurn = index < turns.length - 1 ? turns[index + 1] : null
                const isUnanswered =
                  turn.role === 'user' &&
                  status !== 'loading' &&
                  (!nextTurn || nextTurn.role === 'user')

                return (
                  <div className="ai-turn" key={turn.id}>
                    <MessageRow
                      role={turn.role}
                      content={turn.content}
                      sources={turn.role === 'assistant' ? turn.sources : undefined}
                    />
                    {isUnanswered && isLast && (
                      <div className="ai-unanswered-turn-notice">
                        <span>AI response was not generated for this message.</span>
                        <button
                          type="button"
                          className="ai-retry-inline-btn"
                          onClick={() => void send(turn.content, lastTurnIdRef.current || undefined)}
                        >
                          Retry this question
                        </button>
                      </div>
                    )}
                  </div>
                )
              })}
            </>
          )}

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
                <div className="ai-error-actions">
                  <button type="button" className="ai-error-retry" onClick={handleRetry}>
                    Try again
                  </button>
                  {savedDraft ? (
                    <button type="button" className="ai-error-retry" onClick={handleRestoreDraft}>
                      Restore text to editor
                    </button>
                  ) : null}
                </div>
              </div>
            </div>
          )}

          {!hasConversation && (
            <SuggestedPrompts
              prompts={suggestedPrompts}
              onSelect={(prompt) => handleSuggestedPrompt(prompt.prompt)}
            />
          )}

          <div ref={threadEndRef} aria-hidden="true" />
        </div>

        <div className="ai-composer-dock">
          <p className="ai-preview-notice">{AI_ASSISTANT_STATUS.message}</p>

          <Composer
            value={draft}
            onChange={setDraft}
            onSubmit={handleSubmit}
            disabled={status === 'loading'}
          />
        </div>
      </section>

      <ConversationList
        conversations={conversations}
        activeConversationId={activeConversationId}
        isLoading={isLoadingConversations}
        isActionLoading={isActionLoading}
        error={conversationError}
        onSelectConversation={handleSelectConversation}
        onNewConversation={() => void handleNewConversation()}
        onRenameConversation={handleRenameConversation}
        onDeleteConversation={handleDeleteConversation}
        onDismissError={() => setConversationError(null)}
      />
    </div>
  )
}

export default AIAssistantPage
