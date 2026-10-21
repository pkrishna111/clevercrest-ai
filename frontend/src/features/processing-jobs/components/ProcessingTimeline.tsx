import type { ProcessingStage, ProcessingStageState } from '../processingJobsApi'

/**
 * Every stage state is published as text, not colour alone (DESIGN.md §13, §30).
 */
const STAGE_STATE_LABELS: Record<ProcessingStageState, string> = {
  completed: 'Completed',
  current: 'In progress',
  upcoming: 'Upcoming',
  failed: 'Failed',
}

export interface ProcessingTimelineProps {
  stages: readonly ProcessingStage[]
}

/**
 * The six-stage lifecycle from DESIGN.md §22. The crest motif is the progress
 * indicator; the connecting rule above each stage carries the stage state.
 */
export function ProcessingTimeline({ stages }: ProcessingTimelineProps) {
  return (
    <ol className="processing-timeline" aria-label="Processing lifecycle">
      {stages.map((stage) => (
        <li key={stage.id} className="processing-timeline-stage" data-state={stage.state}>
          <span className="processing-timeline-mark" aria-hidden="true"><i /><i /><i /></span>
          <span className="processing-timeline-label">{stage.label}</span>
          <span className="processing-timeline-state">{STAGE_STATE_LABELS[stage.state]}</span>
        </li>
      ))}
    </ol>
  )
}
