import { StatusChip } from '../../../components/ui/StatusChip'
import {
  auditResourceTypeLabel,
  type AuditEvent,
} from '../auditLogsApi'

export interface AuditLogTableProps {
  events: readonly AuditEvent[]
}

function formatTimestamp(iso: string): string {
  return new Date(iso).toLocaleString(undefined, {
    day: 'numeric',
    month: 'short',
    year: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  })
}

/**
 * Editorial data table (DESIGN.md §12). Read-only: no row is interactive and
 * no event can be acknowledged, edited, or removed.
 */
export function AuditLogTable({ events }: AuditLogTableProps) {
  return (
    <table className="audit-logs-table" aria-label="Audit events">
      <thead>
        <tr>
          <th scope="col">Recorded</th>
          <th scope="col">Actor</th>
          <th scope="col">Action</th>
          <th scope="col">Resource</th>
          <th scope="col">Details</th>
        </tr>
      </thead>
      <tbody>
        {events.map((event) => (
          <tr key={event.id}>
            <td className="audit-logs-cell-time" data-label="Recorded">
              {formatTimestamp(event.occurredAt)}
            </td>
            <td data-label="Actor">{event.actorName}</td>
            <td data-label="Action">
              <span className="audit-logs-action">
                <span className="audit-logs-action-text">{event.action}</span>
                {event.outcome && <StatusChip status={event.outcome} />}
              </span>
            </td>
            <td data-label="Resource">
              <span className="audit-logs-resource">
                <span className="audit-logs-resource-name">{event.resourceName}</span>
                <span className="audit-logs-resource-type">
                  {auditResourceTypeLabel(event.resourceType)}
                </span>
              </span>
            </td>
            <td className="audit-logs-cell-details" data-label="Details">
              {event.details}
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  )
}