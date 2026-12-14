import type { HTMLAttributes, ReactNode } from 'react'
import { Check, Clock, Loader2, X } from 'lucide-react'

export type StageStepState = 'completed' | 'current' | 'upcoming' | 'failed'

export interface StageStep {
  id: string
  label: string
  state: StageStepState
  description?: string
  timestamp?: string | null
  icon?: ReactNode
}

export interface StageStepperProps extends HTMLAttributes<HTMLOListElement> {
  steps: readonly StageStep[]
  orientation?: 'horizontal' | 'vertical'
  className?: string
}

const STATE_ICONS: Record<StageStepState, ReactNode> = {
  completed: <Check size={13} strokeWidth={2.5} aria-hidden="true" />,
  current: <Loader2 size={13} strokeWidth={2.5} className="cc-stage-spinner" aria-hidden="true" />,
  upcoming: <Clock size={12} strokeWidth={2} aria-hidden="true" />,
  failed: <X size={13} strokeWidth={2.5} aria-hidden="true" />,
}

const STATE_LABELS: Record<StageStepState, string> = {
  completed: 'Completed',
  current: 'In progress',
  upcoming: 'Upcoming',
  failed: 'Failed',
}

export function StageStepper({
  steps,
  orientation = 'horizontal',
  className = '',
  ...props
}: StageStepperProps) {
  return (
    <ol
      className={`cc-stage-stepper cc-stage-stepper-${orientation} ${className}`.trim()}
      aria-label="Lifecycle stages"
      {...props}
    >
      {steps.map((step, idx) => {
        const stateLabel = STATE_LABELS[step.state]
        return (
          <li
            key={step.id}
            className={`cc-stage-step cc-stage-step-${step.state}`}
            data-state={step.state}
            aria-current={step.state === 'current' ? 'step' : undefined}
          >
            <div className="cc-stage-step-marker-wrapper">
              <span className="cc-stage-step-marker" aria-hidden="true">
                {step.icon || STATE_ICONS[step.state]}
              </span>
              {idx < steps.length - 1 && (
                <span className="cc-stage-step-connector" aria-hidden="true" />
              )}
            </div>

            <div className="cc-stage-step-content">
              <span className="cc-stage-step-label">
                {step.label}
                <span className="sr-only"> ({stateLabel})</span>
              </span>
              <span className="cc-stage-step-state">{stateLabel}</span>
              {step.description && (
                <span className="cc-stage-step-desc">{step.description}</span>
              )}
              {step.timestamp && (
                <span className="cc-stage-step-time">{step.timestamp}</span>
              )}
            </div>
          </li>
        )
      })}
    </ol>
  )
}
