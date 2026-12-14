import { createContext } from 'react'
import type { ToastItem, ToastTone } from './Toast'

export interface ToastOptions {
  title?: string
  tone?: ToastTone
  durationMs?: number
}

export interface ToastContextValue {
  toasts: ToastItem[]
  showToast: (message: string, options?: ToastOptions) => string
  dismissToast: (id: string) => void
  success: (message: string, title?: string) => string
  error: (message: string, title?: string) => string
  warning: (message: string, title?: string) => string
  info: (message: string, title?: string) => string
}

export const ToastContext = createContext<ToastContextValue | null>(null)
