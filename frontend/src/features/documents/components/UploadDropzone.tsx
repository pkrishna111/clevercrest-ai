import type { DragEvent, RefObject } from 'react'
import { UploadCloud } from 'lucide-react'

export interface UploadDropzoneProps {
  inputRef: RefObject<HTMLInputElement | null>
  hasFile: boolean
  isInvalid: boolean
  formatsLabel: string
  onSelect: (file: File) => void
  onMultipleFiles: () => void
}

export function UploadDropzone({
  inputRef,
  hasFile,
  isInvalid,
  formatsLabel,
  onSelect,
  onMultipleFiles,
}: UploadDropzoneProps) {
  const handleDrop = (event: DragEvent<HTMLLabelElement>) => {
    event.preventDefault()
    const files = event.dataTransfer.files
    if (files.length === 0) return
    if (files.length > 1) {
      onMultipleFiles()
      return
    }
    const file = files.item(0)
    if (file) onSelect(file)
  }

  const className = [
    'upload-dropzone',
    hasFile ? 'is-satisfied' : '',
    isInvalid ? 'is-invalid' : '',
  ]
    .filter(Boolean)
    .join(' ')

  return (
    <label
      className={className}
      htmlFor="upload-file-input"
      onDragOver={(event) => event.preventDefault()}
      onDrop={handleDrop}
    >
      <span className="upload-dropzone-icon" aria-hidden="true">
        <UploadCloud size={32} />
      </span>
      <span className="upload-dropzone-title">
        {hasFile ? 'Replace this document' : 'Drop a document here or browse'}
      </span>
      <span className="upload-dropzone-formats">{formatsLabel}</span>
      <input
        ref={inputRef}
        id="upload-file-input"
        className="upload-file-input"
        type="file"
        accept=".pdf,.docx,.pptx,.xlsx,.png,.jpg,.jpeg,.gif,.webp"
        onChange={(event) => {
          const file = event.target.files?.item(0)
          // Clear the native value so re-choosing the same file still fires.
          event.target.value = ''
          if (file) onSelect(file)
        }}
      />
    </label>
  )
}
