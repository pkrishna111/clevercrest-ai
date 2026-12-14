import { useEffect, useMemo, useState } from 'react'
import { Plus, Sparkles, X } from 'lucide-react'
import {
  validateRoleDescription,
  validateRoleName,
  type PermissionDomainGroup,
} from '../rolesPermissionsApi'
import { PermissionGroupCard } from './PermissionGroupCard'

export interface CreateRoleModalProps {
  isOpen: boolean
  onClose: () => void
  domainGroups: PermissionDomainGroup[]
  onSubmit: (name: string, description: string | null, permissionIds: string[]) => Promise<boolean>
  isSubmitting: boolean
}

export function CreateRoleModal({
  isOpen,
  onClose,
  domainGroups,
  onSubmit,
  isSubmitting,
}: CreateRoleModalProps) {
  const [name, setName] = useState('')
  const [description, setDescription] = useState('')
  const [selectedPermissionIds, setSelectedPermissionIds] = useState<Set<string>>(new Set())
  const [touchedName, setTouchedName] = useState(false)
  const [touchedDescription, setTouchedDescription] = useState(false)
  const [submitError, setSubmitError] = useState<string | null>(null)

  // Reset form when opened
  useEffect(() => {
    if (isOpen) {
      setName('')
      setDescription('')
      setSelectedPermissionIds(new Set())
      setTouchedName(false)
      setTouchedDescription(false)
      setSubmitError(null)
    }
  }, [isOpen])

  // Handle Escape key to close
  useEffect(() => {
    if (!isOpen) return
    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose()
    }
    window.addEventListener('keydown', handleKeyDown)
    document.body.style.overflow = 'hidden'
    return () => {
      window.removeEventListener('keydown', handleKeyDown)
      document.body.style.overflow = ''
    }
  }, [isOpen, onClose])

  const nameError = useMemo(() => {
    if (!touchedName) return null
    return validateRoleName(name)
  }, [name, touchedName])

  const descriptionError = useMemo(() => {
    if (!touchedDescription) return null
    return validateRoleDescription(description)
  }, [description, touchedDescription])

  if (!isOpen) return null

  const handleToggle = (permissionId: string, nextState: boolean) => {
    setSelectedPermissionIds((prev) => {
      const next = new Set(prev)
      if (nextState) {
        next.add(permissionId)
      } else {
        next.delete(permissionId)
      }
      return next
    })
  }

  const handleGrantAllInGroup = (ids: string[]) => {
    setSelectedPermissionIds((prev) => {
      const next = new Set(prev)
      for (const id of ids) next.add(id)
      return next
    })
  }

  const handleRevokeAllInGroup = (ids: string[]) => {
    setSelectedPermissionIds((prev) => {
      const next = new Set(prev)
      for (const id of ids) next.delete(id)
      return next
    })
  }

  const handleFormSubmit = async (e: React.FormEvent) => {
    e.preventDefault()
    setTouchedName(true)
    setTouchedDescription(true)
    setSubmitError(null)

    const nErr = validateRoleName(name)
    const dErr = validateRoleDescription(description)
    if (nErr || dErr) return

    const success = await onSubmit(
      name.trim(),
      description.trim() ? description.trim() : null,
      Array.from(selectedPermissionIds),
    )

    if (success) {
      onClose()
    }
  }

  return (
    <div className="studio-modal-backdrop" role="presentation">
      <div
        className="studio-modal-drawer"
        role="dialog"
        aria-modal="true"
        aria-labelledby="create-role-modal-title"
      >
        <header className="studio-modal-header">
          <div className="studio-modal-header-left">
            <div className="studio-modal-icon" aria-hidden="true">
              <Sparkles size={18} />
            </div>
            <div>
              <h2 id="create-role-modal-title" className="studio-modal-title">
                Create Custom Role
              </h2>
              <p className="studio-modal-subtitle">
                Define a custom role with a unique title and select the specific permissions it carries.
              </p>
            </div>
          </div>
          <button
            type="button"
            className="studio-modal-close-btn"
            onClick={onClose}
            aria-label="Close modal"
            disabled={isSubmitting}
          >
            <X size={18} aria-hidden="true" />
          </button>
        </header>

        <form onSubmit={handleFormSubmit} className="studio-modal-form" noValidate>
          <div className="studio-modal-body">
            {submitError && (
              <div className="studio-form-error-banner" role="alert">
                {submitError}
              </div>
            )}

            <div className="studio-form-fields-card">
              <div className="studio-field">
                <label htmlFor="create-role-name" className="studio-field-label">
                  Role Name <span className="studio-required-marker">*</span>
                </label>
                <input
                  id="create-role-name"
                  type="text"
                  className={`studio-text-input ${nameError ? 'is-invalid' : ''}`}
                  placeholder="e.g. Compliance Auditor, Lead Reviewer"
                  value={name}
                  onChange={(e) => setName(e.target.value)}
                  onBlur={() => setTouchedName(true)}
                  disabled={isSubmitting}
                  maxLength={255}
                  aria-invalid={Boolean(nameError)}
                  aria-describedby={nameError ? 'create-role-name-error' : undefined}
                />
                {nameError && (
                  <p id="create-role-name-error" className="studio-field-error">
                    {nameError}
                  </p>
                )}
                <p className="studio-field-hint">
                  Names must be unique within your organization and cannot duplicate system role names.
                </p>
              </div>

              <div className="studio-field">
                <label htmlFor="create-role-desc" className="studio-field-label">
                  Description <span className="studio-optional-tag">Optional</span>
                </label>
                <textarea
                  id="create-role-desc"
                  className={`studio-textarea ${descriptionError ? 'is-invalid' : ''}`}
                  placeholder="Describe the responsibilities and access boundaries for this role…"
                  rows={2}
                  value={description}
                  onChange={(e) => setDescription(e.target.value)}
                  onBlur={() => setTouchedDescription(true)}
                  disabled={isSubmitting}
                  maxLength={2000}
                />
                {descriptionError && (
                  <p className="studio-field-error">{descriptionError}</p>
                )}
              </div>
            </div>

            <div className="studio-modal-permissions-section">
              <div className="studio-modal-perms-header">
                <h3>Permissions Configuration</h3>
                <span className="studio-modal-perms-counter">
                  <strong>{selectedPermissionIds.size}</strong> of 24 permissions selected
                </span>
              </div>

              <div className="workspace-domain-groups">
                {domainGroups.map((group) => (
                  <PermissionGroupCard
                    key={group.id}
                    group={group}
                    grantedIds={selectedPermissionIds}
                    isEditable={true}
                    onToggle={handleToggle}
                    onGrantAll={handleGrantAllInGroup}
                    onRevokeAll={handleRevokeAllInGroup}
                    disabled={isSubmitting}
                  />
                ))}
              </div>
            </div>
          </div>

          <footer className="studio-modal-footer">
            <span className="studio-modal-footer-summary">
              {selectedPermissionIds.size} permissions will be assigned
            </span>
            <div className="studio-modal-footer-actions">
              <button
                type="button"
                className="studio-btn studio-btn-secondary"
                onClick={onClose}
                disabled={isSubmitting}
              >
                Cancel
              </button>
              <button
                type="submit"
                className="studio-btn studio-btn-primary"
                disabled={isSubmitting}
              >
                <Plus size={15} strokeWidth={2.5} aria-hidden="true" />
                <span>{isSubmitting ? 'Creating role…' : 'Create Custom Role'}</span>
              </button>
            </div>
          </footer>
        </form>
      </div>
    </div>
  )
}
