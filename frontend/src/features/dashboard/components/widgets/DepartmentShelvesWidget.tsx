import { Building2, Users } from 'lucide-react'
import type { Department } from '../../../../app/departments/departmentsApi'
import { routePaths } from '../../../../app/router/routes'
import { Badge } from '../../../../components/ui'
import { DashboardWidgetShell } from '../DashboardWidgetShell'
import type { WidgetSlice } from '../../types'

export interface DepartmentShelvesWidgetProps {
  slice: WidgetSlice<Department[]>
  canViewAllDepartments: boolean
  canManageDepartments: boolean
}

export function DepartmentShelvesWidget({
  slice,
  canViewAllDepartments,
  canManageDepartments,
}: DepartmentShelvesWidgetProps) {
  const departments = slice.data ?? []

  return (
    <DashboardWidgetShell
      eyebrow="Organization Structure"
      title={canViewAllDepartments ? 'Department Distribution' : 'My Departments'}
      status={slice.status}
      badge={
        slice.status === 'success' ? (
          <Badge tone="neutral" variant="subtle" size="sm">
            {departments.length} {departments.length === 1 ? 'department' : 'departments'}
          </Badge>
        ) : undefined
      }
      isEmpty={departments.length === 0}
      emptyTitle={canViewAllDepartments ? 'No departments created' : 'No departments assigned'}
      emptyDescription={
        canViewAllDepartments
          ? 'Create departments to organize teams and scope knowledge collections.'
          : 'You are not currently assigned to a department. You can still access organization-wide knowledge.'
      }
      emptyIcon={<Building2 size={24} />}
      routePath={routePaths.departments}
      routeLabel={canManageDepartments ? 'Manage Departments' : 'View Departments'}
      errorMessage={slice.errorMessage}
    >
      <ul className="cc-dash-list" aria-label="Departments">
        {departments.slice(0, 6).map((dept) => {
          const count = dept.member_count ?? 0
          return (
            <li key={dept.id} className="cc-dash-list-item">
              <div className="cc-dash-list-main">
                <p className="cc-dash-list-title">{dept.name}</p>
                <p className="cc-dash-list-meta">
                  {dept.description || 'Organizational department'}
                </p>
              </div>
              <div className="cc-dash-list-aside cc-dash-inline-badges">
                <Badge tone="neutral" variant="subtle" size="sm">
                  <Users size={12} style={{ marginRight: '0.25rem', verticalAlign: '-1px' }} />
                  {count}
                </Badge>
                {canViewAllDepartments && dept.status !== 'active' && (
                  <Badge status={dept.status} size="sm" />
                )}
              </div>
            </li>
          )
        })}
      </ul>
    </DashboardWidgetShell>
  )
}
