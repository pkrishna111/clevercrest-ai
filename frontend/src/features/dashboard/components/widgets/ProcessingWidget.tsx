import { Cpu } from 'lucide-react'
import type { GetProcessingJobsResult } from '../../../processing-jobs/processingJobsApi'
import { routePaths } from '../../../../app/router/routes'
import { Badge, StatusChip } from '../../../../components/ui'
import { DashboardWidgetShell } from '../DashboardWidgetShell'
import { formatRelativeTime, type WidgetSlice } from '../../types'

export interface ProcessingWidgetProps {
  slice: WidgetSlice<Extract<GetProcessingJobsResult, { kind: 'success' }>>
}

export function ProcessingWidget({ slice }: ProcessingWidgetProps) {
  const jobs = slice.data?.jobs ?? []
  const failedCount = slice.data?.failedCount ?? 0
  const activeCount = (slice.data?.queuedCount ?? 0) + (slice.data?.runningCount ?? 0)

  return (
    <DashboardWidgetShell
      eyebrow="Pipeline Health"
      title="Processing Jobs"
      status={slice.status}
      badge={
        slice.status === 'success' ? (
          <div className="cc-dash-inline-badges">
            {failedCount > 0 && (
              <Badge tone="critical" variant="subtle" size="sm">
                {failedCount} failed
              </Badge>
            )}
            <Badge tone={activeCount > 0 ? 'info' : 'neutral'} variant="subtle" size="sm">
              {activeCount} active
            </Badge>
          </div>
        ) : undefined
      }
      isEmpty={jobs.length === 0}
      emptyTitle="No processing jobs recorded"
      emptyDescription="Document extraction, chunking, and indexing jobs will appear here."
      emptyIcon={<Cpu size={24} />}
      routePath={routePaths.processingJobs}
      routeLabel="Inspect Processing Queue"
      errorMessage={slice.errorMessage}
    >
      <ul className="cc-dash-list" aria-label="Recent processing jobs">
        {jobs.slice(0, 5).map((job) => (
          <li key={job.id} className="cc-dash-list-item">
            <div className="cc-dash-list-main">
              <p className="cc-dash-list-title">{job.documentName}</p>
              <p className="cc-dash-list-meta">
                Stage: {job.currentStage} &middot; {job.collectionName} &middot;{' '}
                {formatRelativeTime(job.updatedAt)}
              </p>
            </div>
            <div className="cc-dash-list-aside">
              <StatusChip status={job.status} />
            </div>
          </li>
        ))}
      </ul>
    </DashboardWidgetShell>
  )
}
