import { StatusChip } from '../../../components/ui/StatusChip'
import {
  formatFileSize,
  type SelectedDocumentFile,
} from '../../../app/documents/documentsApi'

export interface FileSelectionProps {
  file: SelectedDocumentFile
  onRemove: () => void
  onReplace: () => void
}

export function FileSelection({ file, onRemove, onReplace }: FileSelectionProps) {
  return (
    <div className="upload-file-selection">
      <div className="upload-file-selection-body">
        <p className="upload-file-name">{file.name}</p>
        <p className="upload-file-meta">
          <StatusChip
            status="draft"
            label={file.formatLabel}
            ariaLabel={`File type: ${file.formatLabel}`}
          />
          <span className="upload-file-size">{formatFileSize(file.sizeBytes)}</span>
          <span className="upload-file-held">Held in this browser only</span>
        </p>
      </div>
      <div className="upload-file-actions">
        <button type="button" className="upload-button-secondary" onClick={onReplace}>
          Replace
        </button>
        <button
          type="button"
          className="upload-button-danger"
          onClick={onRemove}
          aria-label={`Remove ${file.name}`}
        >
          Remove
        </button>
      </div>
    </div>
  )
}
