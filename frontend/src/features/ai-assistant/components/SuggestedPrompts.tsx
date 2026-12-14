import type { SuggestedPrompt } from '../../../app/ai-assistant/aiAssistantApi'

export interface SuggestedPromptsProps {
  prompts: SuggestedPrompt[]
  onSelect: (prompt: SuggestedPrompt) => void
}

export function SuggestedPrompts({ prompts, onSelect }: SuggestedPromptsProps) {
  return (
    <ul className="ai-suggested-prompts" role="list">
      {prompts.map((prompt) => (
        <li key={prompt.id}>
          <button
            type="button"
            className="ai-suggested-prompt"
            onClick={() => onSelect(prompt)}
            aria-label={prompt.label}
          >
            {prompt.label}
          </button>
        </li>
      ))}
    </ul>
  )
}
