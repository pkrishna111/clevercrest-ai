import { Link } from 'react-router-dom'
import { routePaths } from '../../../app/router/routes'
import type { ApprovalQueueItem } from '../approvalQueueApi'
import { StatusChip } from '../../../components/ui/StatusChip'

export interface ApprovalQueueTableProps {
  items: readonly ApprovalQueueItem[]
}

function formatDate(iso: string): string {
  return new Date(iso).toLocaleDateString(undefined, {
    day: 'numeric',
    month: 'short',
    year: 'numeric',
  })
}

function collectionDetailPath(collectionId: string): string {
  return `${routePaths.collections}/${collectionId}`
}

function reviewPath(documentId: string): string {
  return `${routePaths.approvalQueue}/${documentId}`
}

/** Editorial data table (§12) with the approval columns DESIGN.md §21 lists. */
export function ApprovalQueueTable({ items }: ApprovalQueueTableProps) {
  return (
    <table className="approval-queue-table" aria-label="Documents awaiting approval">
      <thead>
        <tr>
          <th scope="col">Document</th>
          <th scope="col">File type</th>
          <th scope="col">Uploader</th>
          <th scope="col">Collection</th>
          <th scope="col">Submitted</th>
          <th scope="col">Status</th>
          <th scope="col">Action</th>
        </tr>
      </thead>
      <tbody>
        {items.map((item) => (
          <tr key={item.documentId}>
            <td className="approval-queue-cell-name" data-label="Document">
              {item.documentName}
            </td>
            <td className="approval-queue-cell-type" data-label="File type">
              {item.fileType}
            </td>
            <td data-label="Uploader">{item.uploaderName}</td>
            <td data-label="Collection">
              <Link
                className="approval-queue-collection-link"
                to={collectionDetailPath(item.collectionId)}
              >
                {item.collectionName}
              </Link>
            </td>
            <td data-label="Submitted">{formatDate(item.submittedAt)}</td>
            <td data-label="Status">
              <StatusChip status={item.status} />
            </td>
            <td data-label="Action">
              <Link
                className="approval-queue-review-link"
                to={reviewPath(item.documentId)}
                aria-label={`Action for ${item.documentName}`}
              >
                {item.status === 'submitted' || item.status === 'under_review'
                  ? 'Review →'
                  : item.status === 'approved'
                    ? 'Inspect / Publish →'
                    : item.status === 'revision_requested'
                      ? 'View Revisions →'
                      : 'View Decision →'}
              </Link>
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  )
}
