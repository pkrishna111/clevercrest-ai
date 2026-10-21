import { useEffect, useRef, type ChangeEvent, type KeyboardEvent } from 'react'

export const COMPOSER_INPUT_ID = 'ai-composer-input'

export interface ComposerProps {
  value: string
  onChange: (value: string) => void
  onSubmit: (message: string) => void
  disabled?: boolean
  placeholder?: string
}

export function Composer({
  value,
  onChange,
  onSubmit,
  disabled = false,
  placeholder = 'Ask CleverCrest anything…',
}: ComposerProps) {
  const textareaRef = useRef<HTMLTextAreaElement>(null)

  useEffect(() => {
    const textarea = textareaRef.current
    if (!textarea) return
    textarea.style.height = 'auto'
    textarea.style.height = `${textarea.scrollHeight}px`
  }, [value])

  const handleChange = (event: ChangeEvent<HTMLTextAreaElement>) => {
    onChange(event.target.value)
  }

  const handleSubmit = () => {
    const trimmed = value.trim()
    if (!trimmed || disabled) return
    onSubmit(trimmed)
  }

  const handleKeyDown = (event: KeyboardEvent<HTMLTextAreaElement>) => {
    if (event.key !== 'Enter' || event.shiftKey) return
    event.preventDefault()
    handleSubmit()
  }

  const canSubmit = value.trim().length > 0 && !disabled

  return (
    <div className="ai-composer-shell">
      <div className="ai-composer-surface">
        <label htmlFor={COMPOSER_INPUT_ID} className="ai-sr-only">
          Ask CleverCrest about your organization knowledge
        </label>
        <textarea
          ref={textareaRef}
          id={COMPOSER_INPUT_ID}
          className="ai-composer-input"
          value={value}
          onChange={handleChange}
          onKeyDown={handleKeyDown}
          placeholder={placeholder}
          disabled={disabled}
          rows={1}
          autoComplete="off"
          enterKeyHint="send"
          aria-describedby="ai-composer-hint"
        />
        <div className="ai-composer-actions">
          <button
            type="button"
            className="ai-composer-send"
            onClick={handleSubmit}
            disabled={!canSubmit}
          >
            Send
          </button>
        </div>
      </div>
      <p className="ai-composer-hint" id="ai-composer-hint">
        Enter to send. Shift + Enter for a new line.
      </p>
    </div>
  )
}
