import React from 'react'
import type { MessageRole } from '../../../app/ai-assistant/aiAssistantApi'

export interface MarkdownContentProps {
  content: string
  role: MessageRole
}

const GENERAL_DISCLAIMER =
  "General answer — this information is not sourced from your organization's uploaded documents."

function renderInline(text: string): React.ReactNode[] {
  // Matches inline code (`...`), bold (**...**), italic (*...*), or citation brackets ([1], [Reference 1])
  const tokenRegex = /(`[^`]+`|\*\*[^*]+\*\*|\*[^*]+\*|\[(?:Reference\s+)?\d+\])/g
  const parts = text.split(tokenRegex)

  return parts.map((part, index) => {
    if (!part) return null

    if (part.startsWith('`') && part.endsWith('`') && part.length >= 2) {
      return (
        <code key={index} className="ai-markdown-inline-code">
          {part.slice(1, -1)}
        </code>
      )
    }

    if (part.startsWith('**') && part.endsWith('**') && part.length >= 4) {
      return (
        <strong key={index} className="ai-markdown-bold">
          {part.slice(2, -2)}
        </strong>
      )
    }

    if (part.startsWith('*') && part.endsWith('*') && part.length >= 2) {
      return (
        <em key={index} className="ai-markdown-italic">
          {part.slice(1, -1)}
        </em>
      )
    }

    const citationMatch = part.match(/^\[(?:Reference\s+)?(\d+)\]$/)
    if (citationMatch) {
      return (
        <span key={index} className="ai-citation-badge" title={`Reference ${citationMatch[1]}`}>
          [{citationMatch[1]}]
        </span>
      )
    }

    return <React.Fragment key={index}>{part}</React.Fragment>
  })
}

function parseTable(lines: string[]): React.ReactNode | null {
  if (lines.length < 2) return null
  const headerCells = lines[0]
    .split('|')
    .map((c) => c.trim())
    .filter((_, i, arr) => i > 0 && i < arr.length - 1)

  if (!lines[1].includes('-')) return null

  const rowLines = lines.slice(2)
  const rows = rowLines.map((line) =>
    line
      .split('|')
      .map((c) => c.trim())
      .filter((_, i, arr) => i > 0 && i < arr.length - 1)
  )

  return (
    <div className="ai-markdown-table-wrapper">
      <table className="ai-markdown-table">
        <thead>
          <tr>
            {headerCells.map((cell, idx) => (
              <th key={idx}>{renderInline(cell)}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((row, rIdx) => (
            <tr key={rIdx}>
              {row.map((cell, cIdx) => (
                <td key={cIdx}>{renderInline(cell)}</td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

export function MarkdownContent({ content, role }: MarkdownContentProps) {
  if (!content) return null

  let bodyText = content.trim()
  let hasDisclaimer = false

  // Unescape backslash-escaped characters from LLM outputs
  bodyText = bodyText
    .replace(/\\\*/g, '*')
    .replace(/\\_/g, '_')
    .replace(/\\\[/g, '[')
    .replace(/\\\]/g, ']')

  if (bodyText.startsWith(GENERAL_DISCLAIMER)) {
    hasDisclaimer = true
    bodyText = bodyText.substring(GENERAL_DISCLAIMER.length).trim()
  }

  const rawBlocks = bodyText.split(/\n\s*\n/)
  const renderedBlocks: React.ReactNode[] = []

  let blockIdx = 0
  for (const block of rawBlocks) {
    const trimmedBlock = block.trim()
    if (!trimmedBlock) continue

    // A. Fenced Code Block
    if (trimmedBlock.startsWith('```')) {
      const codeLines = trimmedBlock.split('\n')
      const firstLine = codeLines[0].replace(/^```/, '').trim()
      const lastLine = codeLines[codeLines.length - 1].trim()
      const codeContent = codeLines
        .slice(1, lastLine === '```' ? -1 : undefined)
        .join('\n')

      renderedBlocks.push(
        <div key={blockIdx++} className="ai-markdown-code-block-shell">
          {firstLine && <div className="ai-markdown-code-lang">{firstLine}</div>}
          <pre className="ai-markdown-code-pre">
            <code>{codeContent}</code>
          </pre>
        </div>
      )
      continue
    }

    // B. Table Block
    const lines = trimmedBlock.split('\n').map((l) => l.trim())
    if (lines.length >= 2 && lines[0].startsWith('|') && lines[0].endsWith('|')) {
      const tableElement = parseTable(lines)
      if (tableElement) {
        renderedBlocks.push(<React.Fragment key={blockIdx++}>{tableElement}</React.Fragment>)
        continue
      }
    }

    // C. Headers
    if (trimmedBlock.startsWith('#')) {
      const headerMatch = trimmedBlock.match(/^(#{1,4})\s+(.+)$/)
      if (headerMatch) {
        const level = headerMatch[1].length
        const text = headerMatch[2]
        if (level === 1) {
          renderedBlocks.push(
            <h3 key={blockIdx++} className="ai-markdown-h2">
              {renderInline(text)}
            </h3>
          )
        } else if (level === 2) {
          renderedBlocks.push(
            <h4 key={blockIdx++} className="ai-markdown-h3">
              {renderInline(text)}
            </h4>
          )
        } else {
          renderedBlocks.push(
            <h5 key={blockIdx++} className="ai-markdown-h4">
              {renderInline(text)}
            </h5>
          )
        }
        continue
      }
    }

    // D. Lists
    const isUnordered = lines.every((l) => /^[*-]\s+/.test(l))
    const isOrdered = lines.every((l) => /^\d+\.\s+/.test(l))

    if (isUnordered && lines.length > 0) {
      renderedBlocks.push(
        <ul key={blockIdx++} className="ai-markdown-ul">
          {lines.map((l, i) => (
            <li key={i}>{renderInline(l.replace(/^[*-]\s+/, ''))}</li>
          ))}
        </ul>
      )
      continue
    }

    if (isOrdered && lines.length > 0) {
      renderedBlocks.push(
        <ol key={blockIdx++} className="ai-markdown-ol">
          {lines.map((l, i) => (
            <li key={i}>{renderInline(l.replace(/^\d+\.\s+/, ''))}</li>
          ))}
        </ol>
      )
      continue
    }

    // E. Paragraph
    const pClass = role === 'assistant' ? 'ai-message-content' : 'ai-user-content'
    const pLines = trimmedBlock.split('\n')
    renderedBlocks.push(
      <p key={blockIdx++} className={pClass}>
        {pLines.map((line, lIdx) => (
          <React.Fragment key={lIdx}>
            {lIdx > 0 && <br />}
            {renderInline(line)}
          </React.Fragment>
        ))}
      </p>
    )
  }

  return (
    <div className="ai-markdown-body">
      {hasDisclaimer && (
        <div className="ai-general-disclaimer-banner" role="status" aria-label="General knowledge notice">
          <div className="ai-disclaimer-badge-icon">ℹ</div>
          <div className="ai-disclaimer-badge-content">
            <span className="ai-disclaimer-badge-title">General knowledge answer</span>
            <span className="ai-disclaimer-badge-subtitle">
              This response is not sourced from your organization&apos;s uploaded documents.
            </span>
          </div>
        </div>
      )}
      {renderedBlocks}
    </div>
  )
}
