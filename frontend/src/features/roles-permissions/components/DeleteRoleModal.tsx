import { useEffect } from 'react'
import { AlertTriangle, Trash2, X } from 'lucide-react'
import type { RoleDetail } from '../rolesPermissionsApi'

export interface DeleteRoleModalProps {
  isOpen: boolean
  onClose: () => void
  role: RoleDetail | null
  onConfirmDelete: () => Promise<void>
  isDeleting: boolean
  errorMessage?: string | null
}

export function DeleteRoleModal({
  isOpen,
  onClose,
  role,
  onConfirmDelete,
  isDeleting,
  errorMessage,
}: DeleteRoleModalProps) {
  useEffect(() => {
    if (!isOpen) return
    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape' && !isDeleting) onClose()
    }
    window.addEventListener('keydown', handleKeyDown)
    return () => window.removeEventListener('keydown', handleKeyDown)
  }, [isOpen, isDeleting, onClose])

  if (!isOpen || !role) return null

  return (
    <div className="studio-modal-backdrop" role="presentation">
      <div
        className="studio-dialog-modal"
        role="alertdialog"
        aria-modal="true"
        aria-labelledby="delete-role-title"
        aria-describedby="delete-role-desc"
      >
        <div className="studio-dialog-icon-wrapper" aria-hidden="true">
          <AlertTriangle size={24} className="studio-dialog-warn-icon" />
        </div>

        <h3 id="delete-role-title" className="studio-dialog-title">
          Delete Role &ldquo;{role.name}&rdquo;?
        </h3>

        <p id="delete-role-desc" className="studio-dialog-description">
          Are you sure you want to permanently delete this custom role? This action cannot be
          undone. If any members currently hold this role, the deletion will be refused by the server.
        </p>

        {errorMessage && (
          <div className="studio-form-error-banner" role="alert">
            {errorMessage}
          </div>
        )}

        <div className="studio-dialog-actions">
          <button
            type="button"
            className="studio-btn studio-btn-secondary"
            onClick={onClose}
            disabled={isDeleting}
          >
            Keep Role
          </button>
          <button
            type="button"
            className="studio-btn studio-btn-danger"
            onClick={onConfirmDelete}
            disabled={isDeleting}
          >
            <Trash2 size={15} aria-hidden="true" />
            <span>{isDeleting ? 'Deleting role…' : 'Delete Permanently'}</span>
          </button>
        </div>

        <button
          type="button"
          className="studio-dialog-close-btn"
          onClick={onClose}
          disabled={isDeleting}
          aria-label="Cancel and close dialog"
        >
          <X size={16} aria-hidden="true" />
        </button>
      </div>
    </div>
  )
}
