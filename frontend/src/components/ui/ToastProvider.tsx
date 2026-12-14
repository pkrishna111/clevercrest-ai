import { useCallback, useState, type PropsWithChildren } from 'react'
import type { ToastItem } from './Toast'
import { ToastContext, type ToastOptions } from './ToastContext'
import { ToastContainer } from './ToastContainer'

export interface ToastProviderProps extends PropsWithChildren {
  position?: 'top-right' | 'top-left' | 'bottom-right' | 'bottom-left'
}

export function ToastProvider({
  children,
  position = 'top-right',
}: ToastProviderProps) {
  const [toasts, setToasts] = useState<ToastItem[]>([])

  const dismissToast = useCallback((id: string) => {
    setToasts((prev) => prev.filter((t) => t.id !== id))
  }, [])

  const showToast = useCallback(
    (message: string, options?: ToastOptions): string => {
      const id = `toast-${Date.now()}-${Math.random().toString(36).substring(2, 7)}`
      const newToast: ToastItem = {
        id,
        message,
        title: options?.title,
        tone: options?.tone || 'info',
        durationMs: options?.durationMs ?? 5000,
      }
      setToasts((prev) => [...prev, newToast])
      return id
    },
    [],
  )

  const success = useCallback(
    (message: string, title?: string) => showToast(message, { tone: 'success', title }),
    [showToast],
  )

  const error = useCallback(
    (message: string, title?: string) => showToast(message, { tone: 'error', title }),
    [showToast],
  )

  const warning = useCallback(
    (message: string, title?: string) => showToast(message, { tone: 'warning', title }),
    [showToast],
  )

  const info = useCallback(
    (message: string, title?: string) => showToast(message, { tone: 'info', title }),
    [showToast],
  )

  return (
    <ToastContext
      value={{
        toasts,
        showToast,
        dismissToast,
        success,
        error,
        warning,
        info,
      }}
    >
      {children}
      <ToastContainer toasts={toasts} onDismiss={dismissToast} position={position} />
    </ToastContext>
  )
}
