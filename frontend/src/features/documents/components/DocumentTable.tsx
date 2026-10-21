import { Link } from 'react-router-dom'
import { routePaths } from '../../../app/router/routes'
import type { DocumentListEntry } from '../../../app/documents/documentsApi'
import { StatusChip } from '../../../components/ui/StatusChip'

export interface DocumentTableProps {
  documents: DocumentListEntry[]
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

export function DocumentTable({ documents }: DocumentTableProps) {
  return (
    <table className="documents-table" aria-label="Documents">
      <thead>
        <tr>
          <th scope="col">File type</th>
          <th scope="col">Document</th>
          <th scope="col">Collection</th>
          <th scope="col">Uploader</th>
          <th scope="col">Status</th>
          <th scope="col">Version</th>
          <th scope="col">Updated</th>
        </tr>
      </thead>
      <tbody>
        {documents.map((entry) => (
          <tr key={entry.document.id}>
            <td className="documents-cell-type" data-label="File type">
              {entry.document.fileType}
            </td>
            <td className="documents-cell-name" data-label="Document">
              <Link
                className="documents-title-link"
                to={`${routePaths.documents}/${entry.document.id}`}
              >
                {entry.document.name}
              </Link>
            </td>
            <td data-label="Collection">
              <Link
                className="documents-collection-link"
                to={collectionDetailPath(entry.collectionId)}
              >
                {entry.collectionName}
              </Link>
            </td>
            <td data-label="Uploader">{entry.document.uploaderName}</td>
            <td data-label="Status">
              <StatusChip status={entry.document.status} />
            </td>
            <td data-label="Version">{entry.document.version}</td>
            <td data-label="Updated">{formatDate(entry.document.updatedAt)}</td>
          </tr>
        ))}
      </tbody>
    </table>
  )
}
