import { useCallback, useEffect, useRef, useState, type ReactNode } from 'react'
import { createPortal } from 'react-dom'

export interface TooltipProps {
  content: ReactNode
  children: ReactNode
  position?: 'top' | 'bottom' | 'left' | 'right'
  className?: string
  delayMs?: number
}

export function Tooltip({
  content,
  children,
  position = 'top',
  className = '',
  delayMs = 120,
}: TooltipProps) {
  const [isVisible, setIsVisible] = useState(false)
  const [coords, setCoords] = useState<{ top: number; left: number } | null>(null)
  const triggerRef = useRef<HTMLDivElement>(null)
  const timerRef = useRef<number | null>(null)

  const updateCoords = useCallback(() => {
    if (!triggerRef.current) return
    const rect = triggerRef.current.getBoundingClientRect()
    let top: number
    let left: number

    switch (position) {
      case 'right':
        top = rect.top + rect.height / 2
        left = rect.right + 10
        break
      case 'left':
        top = rect.top + rect.height / 2
        left = rect.left - 10
        break
      case 'bottom':
        top = rect.bottom + 8
        left = rect.left + rect.width / 2
        break
      case 'top':
      default:
        top = rect.top - 8
        left = rect.left + rect.width / 2
        break
    }

    setCoords({ top, left })
  }, [position])

  const show = () => {
    if (timerRef.current) clearTimeout(timerRef.current)
    timerRef.current = window.setTimeout(() => {
      updateCoords()
      setIsVisible(true)
    }, delayMs)
  }

  const hide = () => {
    if (timerRef.current) clearTimeout(timerRef.current)
    setIsVisible(false)
  }

  useEffect(() => {
    return () => {
      if (timerRef.current) clearTimeout(timerRef.current)
    }
  }, [])

  useEffect(() => {
    if (!isVisible) return

    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') hide()
    }
    const handleScrollOrResize = () => {
      updateCoords()
    }

    window.addEventListener('keydown', handleKeyDown)
    window.addEventListener('scroll', handleScrollOrResize, true)
    window.addEventListener('resize', handleScrollOrResize)

    return () => {
      window.removeEventListener('keydown', handleKeyDown)
      window.removeEventListener('scroll', handleScrollOrResize, true)
      window.removeEventListener('resize', handleScrollOrResize)
    }
  }, [isVisible, updateCoords])

  if (!content) return <>{children}</>

  return (
    <>
      <div
        ref={triggerRef}
        className={`cc-tooltip-wrapper ${className}`.trim()}
        onMouseEnter={show}
        onMouseLeave={hide}
        onFocus={show}
        onBlur={hide}
      >
        {children}
      </div>
      {isVisible &&
        coords &&
        createPortal(
          <div
            role="tooltip"
            className={`cc-tooltip cc-tooltip-portal cc-tooltip-${position}`}
            style={{
              position: 'fixed',
              top: `${coords.top}px`,
              left: `${coords.left}px`,
              zIndex: 99999,
              pointerEvents: 'none',
            }}
          >
            {content}
          </div>,
          document.body,
        )}
    </>
  )
}
