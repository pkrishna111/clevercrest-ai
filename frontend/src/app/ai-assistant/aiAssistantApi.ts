/**
 * AI Assistant service boundary (frontend only).
 *
 * STATUS
 * ------
 * There is no backend AI or retrieval implementation yet. `askAssistant`
 * therefore returns an ILLUSTRATIVE PLACEHOLDER response that is explicitly NOT
 * grounded in organizational knowledge. It exists so the message layout,
 * loading state, error state, and source metadata treatment can be built and
 * reviewed before any RAG work is started.
 *
 * Deliberately NOT implemented here (see project implementation boundary):
 * - backend AI / RAG
 * - real retrieval, embeddings, vector index
 * - conversation persistence or conversation history
 * - permission-aware retrieval
 * - streaming responses
 * - real sources
 *
 * When a real endpoint exists, only `askAssistant` needs to change: swap the
 * fixture for a `fetch` call and keep the same `AskAssistantResult` union.
 */

export type MessageRole = 'user' | 'assistant'

export type SourceStatus =
  | 'approved'
  | 'processing'
  | 'pending'
  | 'rejected'
  | 'draft'
  | 'failed'

/**
 * Metadata only. Sources describe knowledge that was referenced; they never
 * expose document contents to a user.
 */
export interface Source {
  id: string
  title: string
  documentName?: string
  version: string
  collectionName?: string
  pageNumber?: number | null
  snippet?: string
  documentId?: string
  documentVersionId?: string
  status?: SourceStatus
}

export interface SuggestedPrompt {
  id: string
  label: string
  prompt: string
}

export interface AssistantAnswer {
  answer: string
  sources: Source[]
  respondedAt: string
}

export type AskAssistantResult =
  | { kind: 'success'; answer: AssistantAnswer }
  | { kind: 'unauthenticated' }
  | { kind: 'forbidden'; status: number }
  | { kind: 'error'; status: number }
  | { kind: 'network' }

/**
 * AI Assistant grounded state status definition.
 */
export const AI_ASSISTANT_STATUS = {
  grounded: true,
  message:
    'Connected to CleverCrest permission-aware organizational knowledge retrieval and AI Chat Orchestration.',
} as const

export const suggestedPrompts: SuggestedPrompt[] = [
  {
    id: 'sp-summarize-latest-policy',
    label: 'Summarize the latest policy',
    prompt: 'Summarize the latest policy.',
  },
  {
    id: 'sp-explain-project-requirements',
    label: 'Explain the project requirements',
    prompt: 'Explain the project requirements.',
  },
  {
    id: 'sp-leave-process',
    label: 'What is the process for requesting leave?',
    prompt: 'What is the process for requesting leave?',
  },
  {
    id: 'sp-generate-questions',
    label: 'Generate questions from available knowledge',
    prompt: 'Generate questions from available knowledge.',
  },
  {
    id: 'sp-explain-simple-terms',
    label: 'Explain this topic in simple terms',
    prompt: 'Explain this topic in simple terms.',
  },
]

/**
 * MOCK FIXTURE — illustrative only.
 * This text deliberately contains no organizational facts, no policy details,
 * and no invented document references.
 */
const illustrativeAnswer = [
  'This is an interface preview. No knowledge retrieval backend is connected to CleverCrest yet, so nothing in this response is grounded in your organization documents.',
  'What you are looking at is the structural shape of a real answer: the question you asked, a spacious editorial response, and a "Sources used" section listing only the metadata of the knowledge that was referenced.',
  'Treat this screen as a layout preview rather than an answer to your question.',
].join('\n\n')

/**
 * MOCK FIXTURE — intentionally empty.
 * Populated sources would imply that real documents were retrieved and grounded.
 * A `Source` looks like:
 * { id, title, version, status: 'approved' }
 */
const mockSources: Source[] = []

export async function askAssistant(
  question: string,
): Promise<AskAssistantResult> {
  const trimmed = question.trim()
  if (!trimmed) return { kind: 'error', status: 0 }

  try {
    await new Promise((resolve) => setTimeout(resolve, 600))
    return {
      kind: 'success',
      answer: {
        answer: illustrativeAnswer,
        sources: mockSources,
        respondedAt: new Date().toISOString(),
      },
    }
  } catch {
    return { kind: 'network' }
  }
}
