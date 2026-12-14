import { useState } from 'react'
import {
  Plus,
  MessageSquare,
  Pencil,
  Trash2,
  Check,
  X,
  Loader2,
  AlertCircle,
} from 'lucide-react'
import type { Conversation } from '../../../app/conversations/conversationsApi'

export interface ConversationListProps {
  conversations: Conversation[]
  activeConversationId: string | null
  isLoading: boolean
  isActionLoading?: boolean
  error: string | null
  onSelectConversation: (id: string) => void
  onNewConversation: () => void
  onRenameConversation: (id: string, newTitle: string) => Promise<boolean>
  onDeleteConversation: (id: string) => Promise<boolean>
  onDismissError?: () => void
}

function formatDate(isoString: string): string {
  try {
    const date = new Date(isoString)
    const now = new Date()
    const diffMs = now.getTime() - date.getTime()
    const diffMins = Math.floor(diffMs / (1000 * 60))
    const diffHours = Math.floor(diffMs / (1000 * 60 * 60))
    const diffDays = Math.floor(diffMs / (1000 * 60 * 60 * 24))

    if (diffMins < 1) return 'Just now'
    if (diffMins < 60) return `${diffMins}m ago`
    if (diffHours < 24) return `${diffHours}h ago`
    if (diffDays < 7) return `${diffDays}d ago`
    return date.toLocaleDateString(undefined, { month: 'short', day: 'numeric' })
  } catch {
    return ''
  }
}

export function ConversationList({
  conversations,
  activeConversationId,
  isLoading,
  isActionLoading = false,
  error,
  onSelectConversation,
  onNewConversation,
  onRenameConversation,
  onDeleteConversation,
  onDismissError,
}: ConversationListProps) {
  const [editingId, setEditingId] = useState<string | null>(null)
  const [editTitle, setEditTitle] = useState('')
  const [editError, setEditError] = useState<string | null>(null)
  const [deletingId, setDeletingId] = useState<string | null>(null)

  const startRename = (conv: Conversation) => {
    setEditingId(conv.id)
    setEditTitle(conv.title)
    setEditError(null)
    setDeletingId(null)
  }

  const cancelRename = () => {
    setEditingId(null)
    setEditTitle('')
    setEditError(null)
  }

  const handleSaveRename = async (id: string) => {
    const trimmed = editTitle.trim()
    if (!trimmed) {
      setEditError('Title cannot be empty')
      return
    }
    if (trimmed.length > 255) {
      setEditError('Title must be 255 characters or fewer')
      return
    }

    setEditError(null)
    const success = await onRenameConversation(id, trimmed)
    if (success) {
      setEditingId(null)
      setEditTitle('')
    }
  }

  const handleDelete = async (id: string) => {
    const success = await onDeleteConversation(id)
    if (success) {
      setDeletingId(null)
    }
  }

  return (
    <aside className="ai-conversations-panel" aria-label="Conversation History">
      <div className="ai-conversations-header">
        <h2 className="ai-conversations-title">Conversations</h2>
        <button
          type="button"
          className="ai-new-conversation-btn"
          onClick={onNewConversation}
          disabled={isLoading || isActionLoading}
          aria-label="New conversation"
          title="Start new conversation"
        >
          <Plus size={16} aria-hidden="true" />
          <span>New Chat</span>
        </button>
      </div>

      {error && (
        <div className="ai-conversations-error" role="alert">
          <AlertCircle size={14} aria-hidden="true" />
          <span className="ai-conversations-error-text">{error}</span>
          {onDismissError && (
            <button
              type="button"
              className="ai-conversations-error-dismiss"
              onClick={onDismissError}
              aria-label="Dismiss error"
            >
              <X size={12} aria-hidden="true" />
            </button>
          )}
        </div>
      )}

      {isLoading ? (
        <div className="ai-conversations-loading" role="status">
          <Loader2 size={18} className="ai-spinner" aria-hidden="true" />
          <span>Loading conversations…</span>
        </div>
      ) : conversations.length === 0 ? (
        <div className="ai-conversations-empty">
          <MessageSquare size={24} className="ai-conversations-empty-icon" aria-hidden="true" />
          <p className="ai-conversations-empty-title">No conversations yet</p>
          <p className="ai-conversations-empty-copy">
            Start a new conversation to ask questions about your documents.
          </p>
        </div>
      ) : (
        <ul className="ai-conversations-list" role="list">
          {conversations.map((conv) => {
            const isActive = conv.id === activeConversationId
            const isEditing = conv.id === editingId
            const isConfirmingDelete = conv.id === deletingId

            return (
              <li
                key={conv.id}
                className={`ai-conversation-item ${isActive ? 'is-active' : ''}`}
              >
                {isEditing ? (
                  <div className="ai-conversation-edit-form">
                    <input
                      type="text"
                      className="ai-conversation-edit-input"
                      value={editTitle}
                      onChange={(e) => {
                        setEditTitle(e.target.value)
                        if (editError) setEditError(null)
                      }}
                      onKeyDown={(e) => {
                        if (e.key === 'Enter') {
                          e.preventDefault()
                          void handleSaveRename(conv.id)
                        } else if (e.key === 'Escape') {
                          cancelRename()
                        }
                      }}
                      autoFocus
                      maxLength={255}
                      aria-label="Edit conversation title"
                    />
                    {editError && (
                      <span className="ai-conversation-inline-error">{editError}</span>
                    )}
                    <div className="ai-conversation-edit-actions">
                      <button
                        type="button"
                        className="ai-conversation-action-btn save"
                        onClick={() => void handleSaveRename(conv.id)}
                        disabled={isActionLoading}
                        aria-label="Save title"
                      >
                        <Check size={14} aria-hidden="true" />
                      </button>
                      <button
                        type="button"
                        className="ai-conversation-action-btn cancel"
                        onClick={cancelRename}
                        aria-label="Cancel rename"
                      >
                        <X size={14} aria-hidden="true" />
                      </button>
                    </div>
                  </div>
                ) : isConfirmingDelete ? (
                  <div className="ai-conversation-delete-confirm">
                    <span className="ai-delete-prompt">Delete chat?</span>
                    <div className="ai-conversation-delete-actions">
                      <button
                        type="button"
                        className="ai-btn-confirm-delete"
                        onClick={() => void handleDelete(conv.id)}
                        disabled={isActionLoading}
                      >
                        Delete
                      </button>
                      <button
                        type="button"
                        className="ai-btn-cancel-delete"
                        onClick={() => setDeletingId(null)}
                      >
                        Cancel
                      </button>
                    </div>
                  </div>
                ) : (
                  <div
                    className="ai-conversation-row"
                    onClick={() => onSelectConversation(conv.id)}
                    role="button"
                    tabIndex={0}
                    onKeyDown={(e) => {
                      if (e.key === 'Enter' || e.key === ' ') {
                        e.preventDefault()
                        onSelectConversation(conv.id)
                      }
                    }}
                    aria-current={isActive ? 'true' : undefined}
                  >
                    <MessageSquare size={15} className="ai-conversation-icon" aria-hidden="true" />
                    <div className="ai-conversation-info">
                      <span className="ai-conversation-item-title" title={conv.title}>
                        {conv.title}
                      </span>
                      <span className="ai-conversation-date">
                        {formatDate(conv.updated_at)}
                      </span>
                    </div>

                    <div
                      className={`ai-conversation-hover-actions ${isActive ? 'is-active-actions' : ''}`}
                      onClick={(e) => e.stopPropagation()}
                    >
                      <button
                        type="button"
                        className="ai-conversation-action-btn"
                        onClick={() => startRename(conv)}
                        aria-label={`Rename ${conv.title}`}
                        title="Rename"
                      >
                        <Pencil size={13} aria-hidden="true" />
                      </button>
                      <button
                        type="button"
                        className="ai-conversation-action-btn danger"
                        onClick={() => setDeletingId(conv.id)}
                        aria-label={`Delete ${conv.title}`}
                        title="Delete"
                      >
                        <Trash2 size={13} aria-hidden="true" />
                      </button>
                    </div>
                  </div>
                )}
              </li>
            )
          })}
        </ul>
      )}
    </aside>
  )
}
