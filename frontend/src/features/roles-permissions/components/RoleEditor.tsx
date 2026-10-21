import { useMemo, useState } from 'react'
import { PermissionMatrix } from './PermissionMatrix'
import {
  validateRoleDescription,
  validateRoleName,
  type RoleDetail,
  type RolePermission,
} from '../rolesPermissionsApi'

export interface RoleEditorValues {
  name: string
  /** null means "no description", which is distinct from an empty string. */
  description: string | null
  permissionIds: string[]
}

/** Form state keeps the description as a string; the field itself can be blank. */
interface RoleEditorState {
  name: string
  description: string
  permissionIds: string[]
}

export interface RoleEditorProps {
  /** The role being edited, or null while a new role is being composed. */
  role: RoleDetail | null
  /** True when creating rather than editing an existing role. */
  isCreating: boolean
  permissions: readonly RolePermission[]
  submitting: boolean
  /** Field-level problems from the last submission attempt. */
  nameError: string | null
  descriptionError: string | null
  onSubmit: (values: RoleEditorValues) => void
  onCancel: () => void
}

function valuesFromRole(role: RoleDetail | null): RoleEditorState {
  return {
    name: role?.name ?? '',
    description: role?.description ?? '',
    permissionIds: role ? role.permissions.map((permission) => permission.id) : [],
  }
}

/**
 * Create and edit form for a single role.
 *
 * The form is mounted per selected role so switching roles remounts it with
 * fresh values; that is why the initial state is derived from `role` rather
 * than synced by an effect on every field change.
 *
 * System roles render read-only. The backend refuses to update them, so
 * offering an editable control that can only fail would be misleading.
 *
 * The parent keys this component on the role it is editing, so switching roles
 * remounts it with fresh values instead of syncing them through an effect.
 */
export function RoleEditor({
  role,
  isCreating,
  permissions,
  submitting,
  nameError,
  descriptionError,
  onSubmit,
  onCancel,
}: RoleEditorProps) {
  const [values, setValues] = useState<RoleEditorState>(() => valuesFromRole(role))
  const [touchedName, setTouchedName] = useState(false)
  const [touchedDescription, setTouchedDescription] = useState(false)

  const readOnly = Boolean(role?.is_system)

  const selectedIds = useMemo(() => new Set(values.permissionIds), [values.permissionIds])

  const localNameError = touchedName ? validateRoleName(values.name) : null
  const localDescriptionError = touchedDescription
    ? validateRoleDescription(values.description)
    : null

  const shownNameError = localNameError ?? nameError
  const shownDescriptionError = localDescriptionError ?? descriptionError

  function handleToggle(permissionId: string, checked: boolean) {
    setValues((current) => ({
      ...current,
      permissionIds: checked
        ? [...current.permissionIds, permissionId]
        : current.permissionIds.filter((id) => id !== permissionId),
    }))
  }

  function handleSubmit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault()

    const nameIssue = validateRoleName(values.name)
    const descriptionIssue = validateRoleDescription(values.description)

    setTouchedName(true)
    setTouchedDescription(true)

    if (nameIssue || descriptionIssue) {
      return
    }

    onSubmit({
      name: values.name.trim(),
      description: values.description.trim() === '' ? null : values.description.trim(),
      permissionIds: values.permissionIds,
    })
  }

  const nameHintId = 'role-name-hint'
  const descriptionHintId = 'role-description-hint'

  return (
    <form className="roles-permissions-editor" onSubmit={handleSubmit} noValidate>
      <div className="roles-permissions-editor-fields">
        <div className="roles-permissions-field">
          <label className="roles-permissions-label" htmlFor="role-name">
            Role name
          </label>
          <input
            className="roles-permissions-input"
            id="role-name"
            name="name"
            type="text"
            value={values.name}
            disabled={readOnly || submitting}
            maxLength={255}
            aria-invalid={Boolean(shownNameError)}
            aria-describedby={
              shownNameError ? `${nameHintId} role-name-error` : nameHintId
            }
            onChange={(event) => setValues((current) => ({ ...current, name: event.target.value }))}
            onBlur={() => setTouchedName(true)}
          />
          <p className="roles-permissions-hint" id={nameHintId}>
            Names are unique within this organization.
          </p>
          {shownNameError && (
            <p className="roles-permissions-field-error" id="role-name-error">
              {shownNameError}
            </p>
          )}
        </div>

        <div className="roles-permissions-field">
          <label className="roles-permissions-label" htmlFor="role-description">
            Description <span className="roles-permissions-optional">Optional</span>
          </label>
          <textarea
            className="roles-permissions-textarea"
            id="role-description"
            name="description"
            value={values.description}
            disabled={readOnly || submitting}
            maxLength={2000}
            aria-invalid={Boolean(shownDescriptionError)}
            aria-describedby={
              shownDescriptionError
                ? `${descriptionHintId} role-description-error`
                : descriptionHintId
            }
            onChange={(event) =>
              setValues((current) => ({ ...current, description: event.target.value }))
            }
            onBlur={() => setTouchedDescription(true)}
          />
          {shownDescriptionError && (
            <p className="roles-permissions-field-error" id="role-description-error">
              {shownDescriptionError}
            </p>
          )}
        </div>
      </div>

      <div className="roles-permissions-editor-matrix">
        <p className="roles-permissions-selection-count">
          {values.permissionIds.length} of {permissions.length} selected
        </p>
        <PermissionMatrix
          permissions={permissions}
          selectedIds={selectedIds}
          onToggle={handleToggle}
          readOnly={readOnly}
        />
      </div>

      {!readOnly && (
        <div className="roles-permissions-editor-actions">
          <p className="roles-permissions-submit-note">
            {isCreating
              ? 'The new role is created as a custom role and can be edited or deleted later.'
              : 'Saving replaces this role’s name, description, and permission set.'}
          </p>
          <button
            type="submit"
            className="roles-permissions-button-primary"
            disabled={submitting}
          >
            {submitting ? 'Saving…' : isCreating ? 'Create role' : 'Save changes'}
          </button>
          <button
            type="button"
            className="roles-permissions-button-secondary"
            disabled={submitting}
            onClick={onCancel}
          >
            Cancel
          </button>
        </div>
      )}
    </form>
  )
}