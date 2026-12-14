import {
  getOrganizations,
  resolveActiveOrganization,
} from '../../features/roles-permissions/rolesPermissionsApi'

export type ActivityStatus =
  | 'approved'
  | 'processing'
  | 'pending'
  | 'rejected'
  | 'draft'
  | 'failed'

export interface DashboardMetric {
  id:
    | 'members'
    | 'collections'
    | 'documents'
    | 'pending_approvals'
    | 'processing_jobs'
    | 'ai_conversations'
  eyebrow: string
  cardIndex: string
  label: string
  value: number
  delta?: {
    sign: 'up' | 'down'
    value: number
    period: string
  }
  summary: string
  link?: {
    label: string
    routePath: string
  }
}

export interface DashboardActivityItem {
  id: string
  timestamp: string
  actorName: string
  actorEmail?: string
  action: string
  targetLabel: string
  status: ActivityStatus | null
  route?: string
}

export interface DashboardOperationalItem {
  id: string
  kind: 'approval' | 'job'
  title: string
  metadata: string
  status: ActivityStatus
}

export interface DashboardOverview {
  generatedAt: string
  greetingName?: string | null
  organizationName?: string | null
  metrics: DashboardMetric[]
  recentActivity: DashboardActivityItem[]
  pendingApprovals: DashboardOperationalItem[]
  processingSummary: DashboardOperationalItem[]
}

export type GetDashboardOverviewResult =
  | { kind: 'success'; overview: DashboardOverview }
  | { kind: 'unauthenticated' }
  | { kind: 'forbidden'; status: number }
  | { kind: 'error'; status: number }
  | { kind: 'network' }

const apiBaseUrl =
  (import.meta.env.VITE_API_BASE_URL as string | undefined)?.replace(/\/+$/, '') ??
  'http://localhost:8000'

export async function getDashboardOverview(): Promise<GetDashboardOverviewResult> {
  try {
    const orgsRes = await getOrganizations()
    if (orgsRes.kind !== 'success' || orgsRes.organizations.length === 0) {
      if (orgsRes.kind === 'unauthenticated') return { kind: 'unauthenticated' }
      return { kind: 'error', status: 500 }
    }
    const activeOrg = resolveActiveOrganization(orgsRes.organizations)
    if (!activeOrg) {
      return { kind: 'error', status: 404 }
    }

    const response = await fetch(`${apiBaseUrl}/organizations/${activeOrg.id}/dashboard`, {
      method: 'GET',
      credentials: 'include',
      headers: { Accept: 'application/json' },
    })

    if (!response.ok) {
      if (response.status === 401) return { kind: 'unauthenticated' }
      if (response.status === 403) return { kind: 'forbidden', status: 403 }
      return { kind: 'error', status: response.status }
    }

    const overview = (await response.json()) as DashboardOverview
    return { kind: 'success', overview }
  } catch {
    return { kind: 'network' }
  }
}
