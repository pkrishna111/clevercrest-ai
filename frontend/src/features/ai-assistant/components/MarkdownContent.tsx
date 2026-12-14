import React from 'react'
import type { MessageRole } from '../../../app/ai-assistant/aiAssistantApi'

export interface MarkdownContentProps {
  content: string
  role: MessageRole
}

const GENERAL_DISCLAIMER_REGEX =
  /^\s*[*#_>\s]*general\s+answer\s*(?:—|–|-|:)\s*this\s+information\s+is\s+not\s+sourced\s+from\s+your\s+organization['’]s\s+uploaded\s+documents\.?[*#_>\s]*/i

function renderInline(text: string): React.ReactNode[] {
  // Matches inline code (`...`), bold (**...** or __...__), italic (*...* or _..._),
  // citation brackets ([1], [Reference 1]), or safe markdown links ([label](https://...))
  const tokenRegex =
    /(`[^`]+`|\*\*[^*]+\*\*|__[^_]+__|\*[^*]+\*|_[^_]+_|\[(?:Reference\s+)?\d+\]|\[[^\]]+\]\([a-zA-Z0-9+.-]+:[^\s)]+\))/g
  const parts = text.split(tokenRegex)

  return parts.map((part, index) => {
    if (!part) return null

    // 1. Inline code
    if (part.startsWith('`') && part.endsWith('`') && part.length >= 2) {
      return (
        <code key={index} className="ai-markdown-inline-code">
          {part.slice(1, -1)}
        </code>
      )
    }

    // 2. Bold (** or __)
    if (
      (part.startsWith('**') && part.endsWith('**') && part.length >= 4) ||
      (part.startsWith('__') && part.endsWith('__') && part.length >= 4)
    ) {
      return (
        <strong key={index} className="ai-markdown-bold">
          {part.slice(2, -2)}
        </strong>
      )
    }

    // 3. Italic (* or _)
    if (
      (part.startsWith('*') && part.endsWith('*') && part.length >= 2) ||
      (part.startsWith('_') && part.endsWith('_') && part.length >= 2)
    ) {
      return (
        <em key={index} className="ai-markdown-italic">
          {part.slice(1, -1)}
        </em>
      )
    }

    // 4. Citation badge [1] or [Reference 1]
    const citationMatch = part.match(/^\[(?:Reference\s+)?(\d+)\]$/)
    if (citationMatch) {
      return (
        <span key={index} className="ai-citation-badge" title={`Reference ${citationMatch[1]}`}>
          [{citationMatch[1]}]
        </span>
      )
    }

    // 5. Safe Markdown link [label](url)
    const linkMatch = part.match(/^\[([^\]]+)\]\(([a-zA-Z0-9+.-]+:[^\s)]+)\)$/)
    if (linkMatch) {
      const label = linkMatch[1]
      const rawUrl = linkMatch[2]
      try {
        const parsed = new URL(rawUrl)
        if (parsed.protocol === 'http:' || parsed.protocol === 'https:') {
          return (
            <a
              key={index}
              href={rawUrl}
              target="_blank"
              rel="noopener noreferrer"
              className="ai-markdown-link"
            >
              {label}
            </a>
          )
        }
      } catch {
        // Fall back to plain text if URL parsing fails
      }
    }

    return <React.Fragment key={index}>{part}</React.Fragment>
  })
}

function parseTable(lines: string[]): React.ReactNode | null {
  if (lines.length < 2) return null

  const splitCells = (line: string): string[] => {
    const raw = line.split('|').map((c) => c.trim())
    if (raw.length > 0 && raw[0] === '') raw.shift()
    if (raw.length > 0 && raw[raw.length - 1] === '') raw.pop()
    return raw
  }

  const headerCells = splitCells(lines[0])
  if (headerCells.length === 0) return null
  if (!lines[1].includes('-')) return null

  const rowLines = lines.slice(2)
  const rows = rowLines.map(splitCells).filter((row) => row.length > 0)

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

function renderHeading(level: number, text: string, key: number): React.ReactNode {
  const content = renderInline(text)
  switch (level) {
    case 1:
      return <h3 key={key} className="ai-markdown-h1">{content}</h3>
    case 2:
      return <h4 key={key} className="ai-markdown-h2">{content}</h4>
    case 3:
      return <h5 key={key} className="ai-markdown-h3">{content}</h5>
    case 4:
      return <h6 key={key} className="ai-markdown-h4">{content}</h6>
    case 5:
      return <div key={key} className="ai-markdown-h5" role="heading" aria-level={5}>{content}</div>
    case 6:
    default:
      return <div key={key} className="ai-markdown-h6" role="heading" aria-level={6}>{content}</div>
  }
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

  // Robust check for Option C general knowledge disclaimer
  const disclaimerMatch = bodyText.match(GENERAL_DISCLAIMER_REGEX)
  if (disclaimerMatch) {
    hasDisclaimer = true
    bodyText = bodyText.substring(disclaimerMatch[0].length).trim()
  }

  const lines = bodyText.split('\n')
  const renderedBlocks: React.ReactNode[] = []
  let blockIdx = 0
  let i = 0

  while (i < lines.length) {
    const rawLine = lines[i]
    const trimmed = rawLine.trim()

    // 1. Empty line
    if (!trimmed) {
      i++
      continue
    }

    // 2. Fenced Code Block (preserves multi-paragraph code blocks with blank lines)
    if (trimmed.startsWith('```')) {
      const firstLineLang = trimmed.replace(/^```/, '').trim()
      const codeLines: string[] = []
      i++
      while (i < lines.length && !lines[i].trim().startsWith('```')) {
        codeLines.push(lines[i])
        i++
      }
      if (i < lines.length && lines[i].trim().startsWith('```')) {
        i++ // consume closing ```
      }

      renderedBlocks.push(
        <div key={blockIdx++} className="ai-markdown-code-block-shell">
          {firstLineLang && <div className="ai-markdown-code-lang">{firstLineLang}</div>}
          <pre className="ai-markdown-code-pre">
            <code>{codeLines.join('\n')}</code>
          </pre>
        </div>
      )
      continue
    }

    // 3. Headings (# through ######)
    const headerMatch = trimmed.match(/^(#{1,6})\s+(.+)$/)
    if (headerMatch) {
      const level = headerMatch[1].length
      const headingText = headerMatch[2]
      renderedBlocks.push(renderHeading(level, headingText, blockIdx++))
      i++
      continue
    }

    // 4. Horizontal Rule (---, ***, ___)
    if (/^(-{3,}|\*{3,}|_{3,})$/.test(trimmed)) {
      renderedBlocks.push(<hr key={blockIdx++} className="ai-markdown-hr" />)
      i++
      continue
    }

    // 5. Blockquotes (> ...)
    if (trimmed.startsWith('>')) {
      const quoteLines: string[] = []
      while (i < lines.length && lines[i].trim().startsWith('>')) {
        quoteLines.push(lines[i].trim().replace(/^>\s?/, ''))
        i++
      }
      renderedBlocks.push(
        <blockquote key={blockIdx++} className="ai-markdown-blockquote">
          {quoteLines.map((ql, qIdx) => (
            <React.Fragment key={qIdx}>
              {qIdx > 0 && <br />}
              {renderInline(ql)}
            </React.Fragment>
          ))}
        </blockquote>
      )
      continue
    }

    // 6. Tables (lines with | followed by separator row)
    if (
      trimmed.includes('|') &&
      i + 1 < lines.length &&
      lines[i + 1].includes('|') &&
      /^\s*\|?[\s-:]+\|[\s-:|]*$/.test(lines[i + 1])
    ) {
      const tableLines: string[] = []
      while (i < lines.length && lines[i].trim().includes('|')) {
        tableLines.push(lines[i].trim())
        i++
      }
      const tableElement = parseTable(tableLines)
      if (tableElement) {
        renderedBlocks.push(<React.Fragment key={blockIdx++}>{tableElement}</React.Fragment>)
        continue
      }
    }

    // 7. Unordered List (lines starting with * or -)
    if (/^[*-]\s+/.test(trimmed)) {
      const listItems: string[] = []
      while (i < lines.length && /^[*-]\s+/.test(lines[i].trim())) {
        listItems.push(lines[i].trim().replace(/^[*-]\s+/, ''))
        i++
      }
      renderedBlocks.push(
        <ul key={blockIdx++} className="ai-markdown-ul">
          {listItems.map((item, idx) => (
            <li key={idx}>{renderInline(item)}</li>
          ))}
        </ul>
      )
      continue
    }

    // 8. Ordered List (lines starting with digit + .)
    if (/^\d+\.\s+/.test(trimmed)) {
      const listItems: string[] = []
      while (i < lines.length && /^\d+\.\s+/.test(lines[i].trim())) {
        listItems.push(lines[i].trim().replace(/^\d+\.\s+/, ''))
        i++
      }
      renderedBlocks.push(
        <ol key={blockIdx++} className="ai-markdown-ol">
          {listItems.map((item, idx) => (
            <li key={idx}>{renderInline(item)}</li>
          ))}
        </ol>
      )
      continue
    }

    // 9. Paragraph
    const pClass = role === 'assistant' ? 'ai-message-content' : 'ai-user-content'
    const pLines: string[] = []
    while (
      i < lines.length &&
      lines[i].trim() &&
      !lines[i].trim().startsWith('```') &&
      !lines[i].trim().startsWith('#') &&
      !lines[i].trim().startsWith('>') &&
      !/^[*-]\s+/.test(lines[i].trim()) &&
      !/^\d+\.\s+/.test(lines[i].trim()) &&
      !/^(-{3,}|\*{3,}|_{3,})$/.test(lines[i].trim()) &&
      !(
        lines[i].trim().includes('|') &&
        i + 1 < lines.length &&
        lines[i + 1].includes('|') &&
        /^\s*\|?[\s-:]+\|[\s-:|]*$/.test(lines[i + 1])
      )
    ) {
      pLines.push(lines[i].trim())
      i++
    }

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
