/**
 * Conversations service boundary (Module 16 - Conversations).
 *
 * Connects to live backend conversation session endpoints:
 *   POST   /organizations/{id}/conversations                   — create conversation
 *   GET    /organizations/{id}/conversations                   — list caller's conversations
 *   GET    /organizations/{id}/conversations/{conversation_id} — retrieve conversation
 *   PATCH  /organizations/{id}/conversations/{conversation_id} — update title
 *   DELETE /organizations/{id}/conversations/{conversation_id} — delete conversation
 *
 * Real API persistence respects organization tenancy and private owner boundaries:
 *   - Authenticated session with active organization membership required.
 *   - Only the conversation owner can access, rename, or delete their conversations.
 */

import {
  getOrganizations,
  resolveActiveOrganization,
} from '../../features/roles-permissions/rolesPermissionsApi'

export interface Conversation {
  id: string
  organization_id: string
  user_id: string
  title: string
  created_at: string
  updated_at: string
}

export interface ConversationListResponse {
  conversations: Conversation[]
  total: number
  skip: number
  limit: number
}

export type ConversationListResult =
  | { kind: 'success'; conversations: Conversation[]; total: number }
  | { kind: 'unauthenticated' }
  | { kind: 'forbidden'; status: number }
  | { kind: 'error'; status: number; message: string }
  | { kind: 'network' }

export type ConversationSingleResult =
  | { kind: 'success'; conversation: Conversation }
  | { kind: 'unauthenticated' }
  | { kind: 'forbidden'; status: number }
  | { kind: 'not_found' }
  | { kind: 'error'; status: number; message: string }
  | { kind: 'network' }

export type ConversationDeleteResult =
  | { kind: 'success' }
  | { kind: 'unauthenticated' }
  | { kind: 'forbidden'; status: number }
  | { kind: 'not_found' }
  | { kind: 'error'; status: number; message: string }
  | { kind: 'network' }

export type MessageRole = 'user' | 'assistant' | 'system'

export interface MessageSourceCitation {
  document_id: string
  document_name: string
  document_version_id: string
  version_number: number
  collection_id: string
  collection_name: string
  page_number?: number | null
  snippet: string
}

export interface Message {
  id: string
  conversation_id: string
  role: MessageRole
  content: string
  sources?: MessageSourceCitation[] | null
  created_at: string
  updated_at: string
}

export interface MessageListResponse {
  messages: Message[]
  total: number
  skip: number
  limit: number
}

export type MessageListResult =
  | { kind: 'success'; messages: Message[]; total: number }
  | { kind: 'unauthenticated' }
  | { kind: 'forbidden'; status: number }
  | { kind: 'not_found' }
  | { kind: 'error'; status: number; message: string }
  | { kind: 'network' }

export type MessageSingleResult =
  | { kind: 'success'; message: Message }
  | { kind: 'unauthenticated' }
  | { kind: 'forbidden'; status: number }
  | { kind: 'not_found' }
  | { kind: 'error'; status: number; message: string }
  | { kind: 'network' }

export interface ChatMessageInput {
  message: string
  collection_id?: string
  document_id?: string
  top_k?: number
  min_score?: number
  idempotency_key?: string
}

export interface ChatMessageResponseData {
  conversation_id: string
  conversation_title?: string | null
  user_message: Message
  assistant_message: Message
  sources: MessageSourceCitation[]
  context_utilized: boolean
  response_mode?: string
  execution_time_ms: number
  created_at: string
}

export type ChatMessageResult =
  | { kind: 'success'; data: ChatMessageResponseData }
  | { kind: 'unauthenticated' }
  | { kind: 'forbidden'; status: number; message?: string }
  | { kind: 'not_found' }
  | { kind: 'error'; status: number; message: string }
  | { kind: 'network' }

const apiBaseUrl =
  (import.meta.env.VITE_API_BASE_URL as string | undefined)?.replace(/\/+$/, '') ??
  'http://localhost:8000'

async function resolveOrganizationId(explicitOrgId?: string): Promise<string | null> {
  if (explicitOrgId) return explicitOrgId

  try {
    const orgsResult = await getOrganizations()
    if (orgsResult.kind === 'success' && orgsResult.organizations.length > 0) {
      const active = resolveActiveOrganization(orgsResult.organizations)
      return active?.id ?? orgsResult.organizations[0].id
    }
  } catch {
    return null
  }

  return null
}

/**
 * List the current user's private conversations in the active organization.
 */
export async function listConversations(
  organizationId?: string,
  skip = 0,
  limit = 50,
): Promise<ConversationListResult> {
  const orgId = await resolveOrganizationId(organizationId)
  if (!orgId) {
    return { kind: 'error', status: 400, message: 'No active organization found.' }
  }

  try {
    const response = await fetch(
      `${apiBaseUrl}/organizations/${orgId}/conversations?skip=${skip}&limit=${limit}`,
      {
        method: 'GET',
        credentials: 'include',
        headers: { Accept: 'application/json' },
      },
    )

    if (response.status === 401) return { kind: 'unauthenticated' }
    if (response.status === 403) return { kind: 'forbidden', status: 403 }

    if (!response.ok) {
      const err = await response.json().catch(() => ({}))
      return {
        kind: 'error',
        status: response.status,
        message: err.detail ?? 'Failed to list conversations.',
      }
    }

    const data: ConversationListResponse = await response.json()
    return {
      kind: 'success',
      conversations: data.conversations,
      total: data.total,
    }
  } catch {
    return { kind: 'network' }
  }
}

/**
 * Create a new conversation session for the current user.
 */
export async function createConversation(
  organizationId?: string,
  title?: string,
): Promise<ConversationSingleResult> {
  const orgId = await resolveOrganizationId(organizationId)
  if (!orgId) {
    return { kind: 'error', status: 400, message: 'No active organization found.' }
  }

  try {
    const response = await fetch(`${apiBaseUrl}/organizations/${orgId}/conversations`, {
      method: 'POST',
      credentials: 'include',
      headers: {
        Accept: 'application/json',
        'Content-Type': 'application/json',
      },
      body: JSON.stringify({ title: title || undefined }),
    })

    if (response.status === 401) return { kind: 'unauthenticated' }
    if (response.status === 403) return { kind: 'forbidden', status: 403 }

    if (!response.ok) {
      const err = await response.json().catch(() => ({}))
      return {
        kind: 'error',
        status: response.status,
        message: err.detail ?? 'Failed to create conversation.',
      }
    }

    const data: Conversation = await response.json()
    return { kind: 'success', conversation: data }
  } catch {
    return { kind: 'network' }
  }
}

/**
 * Get details of a single conversation session.
 */
export async function getConversation(
  conversationId: string,
  organizationId?: string,
): Promise<ConversationSingleResult> {
  const orgId = await resolveOrganizationId(organizationId)
  if (!orgId) {
    return { kind: 'error', status: 400, message: 'No active organization found.' }
  }

  try {
    const response = await fetch(
      `${apiBaseUrl}/organizations/${orgId}/conversations/${conversationId}`,
      {
        method: 'GET',
        credentials: 'include',
        headers: { Accept: 'application/json' },
      },
    )

    if (response.status === 401) return { kind: 'unauthenticated' }
    if (response.status === 403) return { kind: 'forbidden', status: 403 }
    if (response.status === 404) return { kind: 'not_found' }

    if (!response.ok) {
      const err = await response.json().catch(() => ({}))
      return {
        kind: 'error',
        status: response.status,
        message: err.detail ?? 'Failed to retrieve conversation.',
      }
    }

    const data: Conversation = await response.json()
    return { kind: 'success', conversation: data }
  } catch {
    return { kind: 'network' }
  }
}

/**
 * Update the title of an existing conversation session.
 */
export async function updateConversationTitle(
  conversationId: string,
  title: string,
  organizationId?: string,
): Promise<ConversationSingleResult> {
  const orgId = await resolveOrganizationId(organizationId)
  if (!orgId) {
    return { kind: 'error', status: 400, message: 'No active organization found.' }
  }

  try {
    const response = await fetch(
      `${apiBaseUrl}/organizations/${orgId}/conversations/${conversationId}`,
      {
        method: 'PATCH',
        credentials: 'include',
        headers: {
          Accept: 'application/json',
          'Content-Type': 'application/json',
        },
        body: JSON.stringify({ title }),
      },
    )

    if (response.status === 401) return { kind: 'unauthenticated' }
    if (response.status === 403) return { kind: 'forbidden', status: 403 }
    if (response.status === 404) return { kind: 'not_found' }

    if (!response.ok) {
      const err = await response.json().catch(() => ({}))
      return {
        kind: 'error',
        status: response.status,
        message: err.detail ?? 'Failed to update conversation title.',
      }
    }

    const data: Conversation = await response.json()
    return { kind: 'success', conversation: data }
  } catch {
    return { kind: 'network' }
  }
}

/**
 * Delete a private conversation session.
 */
export async function deleteConversation(
  conversationId: string,
  organizationId?: string,
): Promise<ConversationDeleteResult> {
  const orgId = await resolveOrganizationId(organizationId)
  if (!orgId) {
    return { kind: 'error', status: 400, message: 'No active organization found.' }
  }

  try {
    const response = await fetch(
      `${apiBaseUrl}/organizations/${orgId}/conversations/${conversationId}`,
      {
        method: 'DELETE',
        credentials: 'include',
        headers: { Accept: 'application/json' },
      },
    )

    if (response.status === 401) return { kind: 'unauthenticated' }
    if (response.status === 403) return { kind: 'forbidden', status: 403 }
    if (response.status === 404) return { kind: 'not_found' }

    if (!response.ok) {
      const err = await response.json().catch(() => ({}))
      return {
        kind: 'error',
        status: response.status,
        message: err.detail ?? 'Failed to delete conversation.',
      }
    }

    return { kind: 'success' }
  } catch {
    return { kind: 'network' }
  }
}

/**
 * List chronological messages for an owned conversation.
 */
export async function listMessages(
  conversationId: string,
  organizationId?: string,
  skip = 0,
  limit = 100,
): Promise<MessageListResult> {
  const orgId = await resolveOrganizationId(organizationId)
  if (!orgId) {
    return { kind: 'error', status: 400, message: 'No active organization found.' }
  }

  try {
    const response = await fetch(
      `${apiBaseUrl}/organizations/${orgId}/conversations/${conversationId}/messages?skip=${skip}&limit=${limit}`,
      {
        method: 'GET',
        credentials: 'include',
        headers: { Accept: 'application/json' },
      },
    )

    if (response.status === 401) return { kind: 'unauthenticated' }
    if (response.status === 403) return { kind: 'forbidden', status: 403 }
    if (response.status === 404) return { kind: 'not_found' }

    if (!response.ok) {
      const err = await response.json().catch(() => ({}))
      return {
        kind: 'error',
        status: response.status,
        message: err.detail ?? 'Failed to list messages.',
      }
    }

    const data: MessageListResponse = await response.json()
    return {
      kind: 'success',
      messages: data.messages,
      total: data.total,
    }
  } catch {
    return { kind: 'network' }
  }
}

/**
 * Post a user message to an owned conversation.
 */
export async function createMessage(
  conversationId: string,
  content: string,
  organizationId?: string,
): Promise<MessageSingleResult> {
  const orgId = await resolveOrganizationId(organizationId)
  if (!orgId) {
    return { kind: 'error', status: 400, message: 'No active organization found.' }
  }

  try {
    const response = await fetch(
      `${apiBaseUrl}/organizations/${orgId}/conversations/${conversationId}/messages`,
      {
        method: 'POST',
        credentials: 'include',
        headers: {
          Accept: 'application/json',
          'Content-Type': 'application/json',
        },
        body: JSON.stringify({ content }),
      },
    )

    if (response.status === 401) return { kind: 'unauthenticated' }
    if (response.status === 403) return { kind: 'forbidden', status: 403 }
    if (response.status === 404) return { kind: 'not_found' }

    if (!response.ok) {
      const err = await response.json().catch(() => ({}))
      return {
        kind: 'error',
        status: response.status,
        message: err.detail ?? 'Failed to post message.',
      }
    }

    const data: Message = await response.json()
    return { kind: 'success', message: data }
  } catch {
    return { kind: 'network' }
  }
}

/**
 * Retrieve a specific message in an owned conversation.
 */
export async function getMessage(
  conversationId: string,
  messageId: string,
  organizationId?: string,
): Promise<MessageSingleResult> {
  const orgId = await resolveOrganizationId(organizationId)
  if (!orgId) {
    return { kind: 'error', status: 400, message: 'No active organization found.' }
  }

  try {
    const response = await fetch(
      `${apiBaseUrl}/organizations/${orgId}/conversations/${conversationId}/messages/${messageId}`,
      {
        method: 'GET',
        credentials: 'include',
        headers: { Accept: 'application/json' },
      },
    )

    if (response.status === 401) return { kind: 'unauthenticated' }
    if (response.status === 403) return { kind: 'forbidden', status: 403 }
    if (response.status === 404) return { kind: 'not_found' }

    if (!response.ok) {
      const err = await response.json().catch(() => ({}))
      return {
        kind: 'error',
        status: response.status,
        message: err.detail ?? 'Failed to get message.',
      }
    }

    const data: Message = await response.json()
    return { kind: 'success', message: data }
  } catch {
    return { kind: 'network' }
  }
}

/**
 * Coordinate a full-turn conversational RAG interaction via Module 18 AI Chat endpoint.
 */
export async function sendChatMessage(
  conversationId: string,
  input: ChatMessageInput,
  organizationId?: string,
): Promise<ChatMessageResult> {
  const orgId = await resolveOrganizationId(organizationId)
  if (!orgId) {
    return { kind: 'error', status: 400, message: 'No active organization found.' }
  }

  try {
    const headers: Record<string, string> = {
      Accept: 'application/json',
      'Content-Type': 'application/json',
    }
    if (input.idempotency_key) {
      headers['Idempotency-Key'] = input.idempotency_key
    }

    const response = await fetch(
      `${apiBaseUrl}/organizations/${orgId}/conversations/${conversationId}/chat`,
      {
        method: 'POST',
        credentials: 'include',
        headers,
        body: JSON.stringify(input),
      },
    )

    if (response.status === 401) return { kind: 'unauthenticated' }
    if (response.status === 403) {
      const err = await response.json().catch(() => ({}))
      return { kind: 'forbidden', status: 403, message: err.detail }
    }
    if (response.status === 404) return { kind: 'not_found' }

    if (!response.ok) {
      const err = await response.json().catch(() => ({}))
      return {
        kind: 'error',
        status: response.status,
        message: err.detail ?? 'AI service request failed.',
      }
    }

    const data: ChatMessageResponseData = await response.json()
    return { kind: 'success', data }
  } catch {
    return { kind: 'network' }
  }
}
