import { useEffect, useMemo, useState } from 'react'
import { createPortal } from 'react-dom'
import {
  Activity,
  AlertTriangle,
  BarChart3,
  ChevronDown,
  ChevronUp,
  Coins,
  Cpu,
  Filter,
  Info,
  Layers,
  PieChart,
  RefreshCw,
  RotateCcw,
} from 'lucide-react'
import { useActiveOrg } from '../../app/auth/ActiveOrgContext'
import { AccessDenied } from '../../app/auth/AccessDenied'
import {
  Alert,
  Badge,
  Button,
  Card,
  DataTable,
  EmptyState,
  Input,
  PageContainer,
  PageHeader,
  Pagination,
  SectionHeader,
  Select,
  Skeleton,
  StatCard,
  StatusChip,
  type ColumnDef,
} from '../../components/ui'
import {
  getAIAnalyticsActivity,
  getAIAnalyticsDepartments,
  getAIAnalyticsModels,
  getAIAnalyticsOperations,
  getAIAnalyticsOverview,
  getAIAnalyticsUsers,
  type AIAnalyticsActivityItem,
  type AIAnalyticsCoverageSummary,
  type AIAnalyticsDepartmentRow,
  type AIAnalyticsFilters,
  type AIAnalyticsModelRow,
  type AIAnalyticsOperationRow,
  type AIAnalyticsOverview,
  type AIAnalyticsUserRow,
} from './aiAnalyticsApi'

type BreakdownTab = 'departments' | 'models' | 'users'

const OPERATION_LABELS: Record<string, string> = {
  chat_grounded: 'Chat (Grounded)',
  chat_general_knowledge: 'Chat (General Knowledge)',
  rag_query: 'RAG Query',
  conversation_title: 'Title Generation (Internal)',
}

function formatOperationLabel(op: string): string {
  if (OPERATION_LABELS[op]) return OPERATION_LABELS[op]
  return op
    .split('_')
    .map((part) => part.charAt(0).toUpperCase() + part.slice(1))
    .join(' ')
}

function getOperationColor(op: string): string {
  switch (op) {
    case 'chat_grounded':
      return 'var(--color-aia-grounded)'
    case 'chat_general_knowledge':
      return 'var(--color-aia-general)'
    case 'rag_query':
      return 'var(--color-aia-rag)'
    case 'conversation_title':
      return 'var(--color-aia-internal)'
    default:
      return 'var(--color-aia-other)'
  }
}

function describeDonutArc(
  cx: number,
  cy: number,
  outerR: number,
  innerR: number,
  startAngle: number,
  endAngle: number,
): string {
  const x1 = cx + outerR * Math.cos(startAngle)
  const y1 = cy + outerR * Math.sin(startAngle)
  const x2 = cx + outerR * Math.cos(endAngle)
  const y2 = cy + outerR * Math.sin(endAngle)
  const x3 = cx + innerR * Math.cos(endAngle)
  const y3 = cy + innerR * Math.sin(endAngle)
  const x4 = cx + innerR * Math.cos(startAngle)
  const y4 = cy + innerR * Math.sin(startAngle)
  const largeArc = endAngle - startAngle > Math.PI ? 1 : 0
  return [
    `M ${x1.toFixed(3)} ${y1.toFixed(3)}`,
    `A ${outerR} ${outerR} 0 ${largeArc} 1 ${x2.toFixed(3)} ${y2.toFixed(3)}`,
    `L ${x3.toFixed(3)} ${y3.toFixed(3)}`,
    `A ${innerR} ${innerR} 0 ${largeArc} 0 ${x4.toFixed(3)} ${y4.toFixed(3)}`,
    'Z',
  ].join(' ')
}

type ChartTooltipPayload =
  | {
      kind: 'operation'
      id: string
      label: string
      count: number
      pct: number
      classification: 'Internal' | 'User-facing'
      x: number
      y: number
      placeBelow: boolean
    }
  | {
      kind: 'token'
      id: string
      label: string
      count: number
      pct: number | null
      x: number
      y: number
      placeBelow: boolean
    }

function formatInt(val: number | null | undefined): string {
  if (val === null || val === undefined) return '—'
  return val.toLocaleString()
}

function formatUsd(val: string | number | null | undefined): string {
  if (val === null || val === undefined || val === '') return 'Unavailable'
  const num = typeof val === 'number' ? val : Number(val)
  if (!Number.isFinite(num)) return 'Unavailable'
  if (num === 0) return '$0.00'
  if (num < 0.01) return `$${num.toFixed(6)}`
  return `$${num.toFixed(4)}`
}

function formatCostWithCoverage(
  estimatedCostUsd: string | number | null | undefined,
  coverage: AIAnalyticsCoverageSummary,
): { primary: string; detail: string } {
  if (coverage.costKnownCount === 0) {
    return {
      primary: 'Unavailable',
      detail: `${coverage.costUnavailableCount} unpriced`,
    }
  }
  const primary = formatUsd(estimatedCostUsd)
  const parts: string[] = []
  if (coverage.costEstimatedCount > 0) parts.push(`${coverage.costEstimatedCount} priced`)
  if (coverage.costFreeCount > 0) parts.push(`${coverage.costFreeCount} free`)
  if (coverage.costUnavailableCount > 0) parts.push(`${coverage.costUnavailableCount} unpriced`)
  return { primary, detail: parts.join(' · ') || 'Verified pricing' }
}

function formatDateTime(iso: string): string {
  try {
    return new Date(iso).toLocaleString(undefined, {
      day: 'numeric',
      month: 'short',
      year: 'numeric',
      hour: '2-digit',
      minute: '2-digit',
    })
  } catch {
    return iso
  }
}

export function AIAnalyticsPage() {
  const { activeOrg, loading: orgLoading } = useActiveOrg()
  const orgId = activeOrg?.id ?? null

  const [filters, setFilters] = useState<AIAnalyticsFilters>({})
  const [activeTab, setActiveTab] = useState<BreakdownTab>('departments')
  const [page, setPage] = useState(1)
  const [pageSize, setPageSize] = useState(20)
  const [reloadNonce, setReloadNonce] = useState(0)

  const [loading, setLoading] = useState(true)
  const [refreshing, setRefreshing] = useState(false)
  const [forbidden, setForbidden] = useState(false)
  const [errorMsg, setErrorMsg] = useState<string | null>(null)

  const [overview, setOverview] = useState<AIAnalyticsOverview | null>(null)
  const [departments, setDepartments] = useState<AIAnalyticsDepartmentRow[]>([])
  const [models, setModels] = useState<AIAnalyticsModelRow[]>([])
  const [operations, setOperations] = useState<AIAnalyticsOperationRow[]>([])
  const [users, setUsers] = useState<AIAnalyticsUserRow[]>([])
  const [activityItems, setActivityItems] = useState<AIAnalyticsActivityItem[]>([])
  const [activityTotal, setActivityTotal] = useState(0)
  const [showNoticeDetails, setShowNoticeDetails] = useState(false)
  const [filtersExpanded, setFiltersExpanded] = useState(false)
  const [chartTooltip, setChartTooltip] = useState<ChartTooltipPayload | null>(null)

  const hasInvalidDateRange = Boolean(
    filters.startDate && filters.endDate && filters.startDate > filters.endDate,
  )

  const hasActiveFilters = Boolean(
    filters.startDate ||
      filters.endDate ||
      filters.departmentId ||
      filters.provider ||
      filters.modelName ||
      filters.operationType ||
      filters.userId ||
      filters.status,
  )

  useEffect(() => {
    if (orgLoading || !orgId || hasInvalidDateRange) return
    let cancelled = false

    const skip = (page - 1) * pageSize
    void (async () => {
      const [overviewRes, deptRes, modelRes, opRes, userRes, activityRes] = await Promise.all([
        getAIAnalyticsOverview(orgId, filters),
        getAIAnalyticsDepartments(orgId, filters),
        getAIAnalyticsModels(orgId, filters),
        getAIAnalyticsOperations(orgId, filters),
        getAIAnalyticsUsers(orgId, filters),
        getAIAnalyticsActivity(orgId, filters, skip, pageSize),
      ])

      if (cancelled) return

      const allResults = [overviewRes, deptRes, modelRes, opRes, userRes, activityRes]
      if (allResults.some((r) => r.kind === 'forbidden')) {
        setForbidden(true)
        setLoading(false)
        setRefreshing(false)
        return
      }

      if (allResults.some((r) => r.kind === 'unauthenticated')) {
        setErrorMsg('Your session expired. Please sign in again.')
        setLoading(false)
        setRefreshing(false)
        return
      }

      const firstError = allResults.find(
        (r): r is Extract<typeof r, { kind: 'error' | 'network' }> =>
          r.kind === 'error' || r.kind === 'network',
      )
      if (firstError) {
        setErrorMsg(
          firstError.kind === 'network'
            ? 'Network error while loading AI analytics.'
            : firstError.detail || `Unable to load AI analytics (HTTP ${firstError.status}).`,
        )
        setLoading(false)
        setRefreshing(false)
        return
      }

      if (overviewRes.kind === 'success') setOverview(overviewRes.data)
      if (deptRes.kind === 'success') setDepartments(deptRes.data.departments)
      if (modelRes.kind === 'success') setModels(modelRes.data.models)
      if (opRes.kind === 'success') setOperations(opRes.data.operations)
      if (userRes.kind === 'success') setUsers(userRes.data.users)
      if (activityRes.kind === 'success') {
        setActivityItems(activityRes.data.items)
        setActivityTotal(activityRes.data.total)
      }

      setErrorMsg(null)
      setForbidden(false)
      setLoading(false)
      setRefreshing(false)
    })()

    return () => {
      cancelled = true
    }
  }, [orgLoading, orgId, filters, page, pageSize, hasInvalidDateRange, reloadNonce])

  const triggerRefresh = () => {
    setRefreshing(true)
    setErrorMsg(null)
    setReloadNonce((n) => n + 1)
  }

  const updateFilter = (patch: Partial<AIAnalyticsFilters>) => {
    setRefreshing(true)
    setErrorMsg(null)
    setFilters((prev) => ({ ...prev, ...patch }))
    setPage(1)
  }

  const resetFilters = () => {
    setRefreshing(true)
    setErrorMsg(null)
    setFilters({})
    setPage(1)
  }

  const maxBucketRequests = useMemo(() => {
    if (!overview?.trends.length) return 1
    return Math.max(1, ...overview.trends.map((b) => b.requestCount))
  }, [overview])

  const departmentColumns = useMemo<ColumnDef<AIAnalyticsDepartmentRow>[]>(
    () => [
      {
        key: 'departmentName',
        header: 'Department (Historical Snapshot)',
        cell: (row) => (
          <div className="cc-aia-chip-row">
            <strong>{row.departmentName}</strong>
            {row.isUnassigned && (
              <Badge tone="neutral" size="sm">
                No primary/secondary dept
              </Badge>
            )}
          </div>
        ),
      },
      {
        key: 'requests',
        header: 'Requests',
        cell: (row) => (
          <div>
            <strong>{row.requestCount.toLocaleString()}</strong>
            <div className="cc-aia-subtext">
              {row.successCount.toLocaleString()} ok · {row.failedCount.toLocaleString()} failed
            </div>
          </div>
        ),
      },
      {
        key: 'tokens',
        header: 'Reported Tokens',
        cell: (row) => (
          <div>
            <span>{formatInt(row.totalTokens)}</span>
            <div className="cc-aia-subtext">
              {row.coverage.usageKnownCount}/{row.requestCount} reported
            </div>
          </div>
        ),
      },
      {
        key: 'cost',
        header: 'Estimated Cost',
        cell: (row) => {
          const info = formatCostWithCoverage(row.estimatedCostUsd, row.coverage)
          return (
            <div>
              <strong>{info.primary}</strong>
              <div className="cc-aia-subtext">{info.detail}</div>
            </div>
          )
        },
      },
    ],
    [],
  )

  const modelColumns = useMemo<ColumnDef<AIAnalyticsModelRow>[]>(
    () => [
      {
        key: 'provider',
        header: 'Provider',
        cell: (row) => (
          <Badge tone={row.provider === 'test' ? 'neutral' : 'brand'} size="sm">
            {row.provider}
          </Badge>
        ),
      },
      {
        key: 'modelName',
        header: 'Model',
        cell: (row) => <span className="cc-aia-mono">{row.modelName}</span>,
      },
      {
        key: 'requests',
        header: 'Requests',
        cell: (row) => (
          <div>
            <strong>{row.requestCount.toLocaleString()}</strong>
            <div className="cc-aia-subtext">
              {row.successCount.toLocaleString()} ok · {row.failedCount.toLocaleString()} failed
            </div>
          </div>
        ),
      },
      {
        key: 'latency',
        header: 'Avg Latency',
        cell: (row) =>
          row.avgLatencyMs !== null && row.avgLatencyMs !== undefined
            ? `${Math.round(row.avgLatencyMs).toLocaleString()} ms`
            : '—',
      },
      {
        key: 'tokens',
        header: 'Reported Tokens',
        cell: (row) => (
          <div>
            <span>{formatInt(row.totalTokens)}</span>
            <div className="cc-aia-subtext">
              In {formatInt(row.inputTokens)} · Out {formatInt(row.outputTokens)}
            </div>
          </div>
        ),
      },
      {
        key: 'cost',
        header: 'Estimated Cost',
        cell: (row) => {
          const info = formatCostWithCoverage(row.estimatedCostUsd, row.coverage)
          return (
            <div>
              <strong>{info.primary}</strong>
              <div className="cc-aia-subtext">{info.detail}</div>
            </div>
          )
        },
      },
    ],
    [],
  )

  const userColumns = useMemo<ColumnDef<AIAnalyticsUserRow>[]>(
    () => [
      {
        key: 'userName',
        header: 'Member',
        cell: (row) => (
          <div>
            <strong>{row.userName}</strong>
            {row.userEmail && <div className="cc-aia-subtext">{row.userEmail}</div>}
          </div>
        ),
      },
      {
        key: 'departments',
        header: 'Current Departments',
        cell: (row) => (
          <span className="cc-aia-subtext">
            {row.departmentNames.length > 0 ? row.departmentNames.join(', ') : 'Unassigned'}
          </span>
        ),
      },
      {
        key: 'requests',
        header: 'Requests',
        cell: (row) => (
          <div>
            <strong>{row.requestCount.toLocaleString()}</strong>
            <div className="cc-aia-subtext">
              {row.successCount.toLocaleString()} ok · {row.failedCount.toLocaleString()} failed
            </div>
          </div>
        ),
      },
      {
        key: 'tokens',
        header: 'Reported Tokens',
        cell: (row) => (
          <div>
            <span>{formatInt(row.totalTokens)}</span>
            <div className="cc-aia-subtext">
              {row.coverage.usageKnownCount}/{row.requestCount} reported
            </div>
          </div>
        ),
      },
      {
        key: 'cost',
        header: 'Estimated Cost',
        cell: (row) => {
          const info = formatCostWithCoverage(row.estimatedCostUsd, row.coverage)
          return (
            <div>
              <strong>{info.primary}</strong>
              <div className="cc-aia-subtext">{info.detail}</div>
            </div>
          )
        },
      },
    ],
    [],
  )

  const activityColumns = useMemo<ColumnDef<AIAnalyticsActivityItem>[]>(
    () => [
      {
        key: 'createdAt',
        header: 'Timestamp',
        cell: (row) => <span className="cc-aia-subtext">{formatDateTime(row.createdAt)}</span>,
      },
      {
        key: 'userName',
        header: 'Member',
        cell: (row) => (
          <div>
            <span>{row.userName}</span>
            {row.userEmail && <div className="cc-aia-subtext">{row.userEmail}</div>}
          </div>
        ),
      },
      {
        key: 'departmentName',
        header: 'Department',
        cell: (row) => <span>{row.departmentName}</span>,
      },
      {
        key: 'operationType',
        header: 'Operation',
        cell: (row) => (
          <div className="cc-aia-chip-row">
            <span>{formatOperationLabel(row.operationType)}</span>
            {row.isInternal && (
              <Badge tone="neutral" size="sm">
                Internal
              </Badge>
            )}
          </div>
        ),
      },
      {
        key: 'model',
        header: 'Provider & Model',
        cell: (row) => (
          <div>
            <Badge tone={row.provider === 'test' ? 'neutral' : 'brand'} size="sm">
              {row.provider}
            </Badge>
            <div className="cc-aia-mono">{row.modelName}</div>
          </div>
        ),
      },
      {
        key: 'tokens',
        header: 'Tokens',
        cell: (row) =>
          row.usageSource === 'provider_reported' ? (
            <div>
              <span>{formatInt(row.totalTokens)}</span>
              <div className="cc-aia-subtext">
                {formatInt(row.inputTokens)} in / {formatInt(row.outputTokens)} out
              </div>
            </div>
          ) : (
            <span className="cc-aia-subtext">Unavailable</span>
          ),
      },
      {
        key: 'cost',
        header: 'Est. Cost',
        cell: (row) => {
          if (row.costStatus === 'zero_free_tier') {
            return (
              <div>
                <span>$0.00</span>
                <div className="cc-aia-subtext">Free tier / Test</div>
              </div>
            )
          }
          if (row.costStatus === 'estimated' && row.estimatedCostUsd !== null) {
            return <span>{formatUsd(row.estimatedCostUsd)}</span>
          }
          return <span className="cc-aia-subtext">Unavailable</span>
        },
      },
      {
        key: 'latencyMs',
        header: 'Latency',
        cell: (row) =>
          row.latencyMs !== null && row.latencyMs !== undefined
            ? `${row.latencyMs.toLocaleString()} ms`
            : '—',
      },
      {
        key: 'status',
        header: 'Status',
        cell: (row) => (
          <div>
            <StatusChip status={row.status} />
            {row.errorCode && <div className="cc-aia-subtext">{row.errorCode}</div>}
          </div>
        ),
      },
    ],
    [],
  )

  const filterOpts = overview?.filterOptions
  const totalPages = Math.max(1, Math.ceil(activityTotal / pageSize))

  const activeFilterChips = useMemo(() => {
    const chips: Array<{ key: string; label: string }> = []
    if (filters.startDate && filters.endDate) {
      chips.push({ key: 'date', label: `Dates: ${filters.startDate} to ${filters.endDate}` })
    } else if (filters.startDate) {
      chips.push({ key: 'date', label: `From: ${filters.startDate}` })
    } else if (filters.endDate) {
      chips.push({ key: 'date', label: `Until: ${filters.endDate}` })
    }

    if (filters.departmentId) {
      const deptLabel =
        filterOpts?.departments.find((d) => d.value === filters.departmentId)?.label ??
        (filters.departmentId === 'unassigned' ? 'Unassigned' : filters.departmentId)
      chips.push({ key: 'departmentId', label: `Dept: ${deptLabel}` })
    }
    if (filters.provider) {
      chips.push({ key: 'provider', label: `Provider: ${filters.provider}` })
    }
    if (filters.modelName) {
      chips.push({ key: 'modelName', label: `Model: ${filters.modelName}` })
    }
    if (filters.operationType) {
      chips.push({ key: 'operationType', label: `Op: ${formatOperationLabel(filters.operationType)}` })
    }
    if (filters.userId) {
      const userLabel =
        filterOpts?.users.find((u) => u.value === filters.userId)?.label ?? filters.userId
      chips.push({ key: 'userId', label: `Member: ${userLabel}` })
    }
    if (filters.status) {
      chips.push({
        key: 'status',
        label: `Status: ${filters.status === 'success' ? 'Succeeded' : 'Failed'}`,
      })
    }
    return chips
  }, [filters, filterOpts])

  const operationTotalRequests = useMemo(
    () => operations.reduce((acc, item) => acc + item.requestCount, 0),
    [operations],
  )

  const donutSegments = useMemo(() => {
    if (operationTotalRequests <= 0) return []
    const activeOps = operations.filter((op) => op.requestCount > 0)
    let angle = -Math.PI / 2
    return activeOps.map((op) => {
      const share = op.requestCount / operationTotalRequests
      const pct = Math.round(share * 1000) / 10
      const sweep = share * Math.PI * 2
      const startAngle = angle
      const endAngle = angle + sweep
      angle = endAngle
      return {
        ...op,
        color: getOperationColor(op.operationType),
        pct,
        isSingleFull: activeOps.length === 1,
        pathD: describeDonutArc(80, 80, 68, 46, startAngle, endAngle),
      }
    })
  }, [operations, operationTotalRequests])

  useEffect(() => {
    if (!chartTooltip) return
    const dismiss = () => setChartTooltip(null)
    const handleKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setChartTooltip(null)
    }
    window.addEventListener('scroll', dismiss, true)
    window.addEventListener('resize', dismiss)
    window.addEventListener('keydown', handleKey)
    return () => {
      window.removeEventListener('scroll', dismiss, true)
      window.removeEventListener('resize', dismiss)
      window.removeEventListener('keydown', handleKey)
    }
  }, [chartTooltip])

  const openElementTooltip = (
    el: Element,
    data:
      | Omit<Extract<ChartTooltipPayload, { kind: 'operation' }>, 'x' | 'y' | 'placeBelow'>
      | Omit<Extract<ChartTooltipPayload, { kind: 'token' }>, 'x' | 'y' | 'placeBelow'>,
  ) => {
    const rect = el.getBoundingClientRect()
    const rawCenterX = rect.left + rect.width / 2
    const minX = 140
    const maxX = Math.max(minX, window.innerWidth - 140)
    const clampedX = Math.min(Math.max(rawCenterX, minX), maxX)
    const placeBelow = rect.top < 115
    const y = placeBelow ? rect.bottom + 10 : rect.top - 10
    setChartTooltip({ ...data, x: clampedX, y, placeBelow })
  }

  if (forbidden) {
    return <AccessDenied message="Only the organization Owner may access AI Analytics." />
  }

  return (
    <PageContainer>
      <PageHeader
        eyebrow="Owner Governance & Telemetry"
        title="AI Analytics"
        description="Organization-wide LLM invocation volume, reported token consumption, latency, and estimated API costs across departments and models."
        actions={
          <Button
            variant="outline"
            size="sm"
            iconLeft={<RefreshCw size={14} />}
            isLoading={refreshing}
            onClick={triggerRefresh}
            disabled={loading}
          >
            Refresh
          </Button>
        }
      />

      <div className="cc-aia-stack">
        <Card className="cc-aia-disclosure">
          <div className="cc-aia-disclosure-header">
            <div className="cc-aia-disclosure-summary">
              <Info size={16} className="cc-aia-disclosure-icon" aria-hidden="true" />
              <span>Usage and cost figures reflect available provider telemetry and verified pricing.</span>
            </div>
            <Button
              variant="ghost"
              size="sm"
              aria-expanded={showNoticeDetails}
              aria-controls="aia-coverage-details"
              iconRight={showNoticeDetails ? <ChevronUp size={14} /> : <ChevronDown size={14} />}
              onClick={() => setShowNoticeDetails((prev) => !prev)}
            >
              {showNoticeDetails ? 'Hide details' : 'View details'}
            </Button>
          </div>
          {showNoticeDetails && (
            <ul id="aia-coverage-details" className="cc-aia-disclosure-details">
              <li>Only actual upstream LLM calls are tracked.</li>
              <li>Prompts, messages, retrieved document chunks, and AI answers are not stored.</li>
              <li>Local embeddings and document-processing operations are excluded.</li>
              <li>Cost figures use verified model prices.</li>
              <li>Missing provider usage or unknown pricing is reported as unavailable.</li>
              <li>Estimated costs are not actual provider invoices.</li>
            </ul>
          )}
        </Card>

        <Card className="cc-aia-filters-card">
          <div className="cc-aia-filters-header">
            <div className="cc-aia-filters-title-group">
              <Filter size={15} className="cc-aia-disclosure-icon" aria-hidden="true" />
              <h2 className="cc-aia-filters-title">Analytics Filters</h2>
              <Badge tone={activeFilterChips.length > 0 ? 'brand' : 'neutral'} size="sm">
                {activeFilterChips.length} active
              </Badge>
              {activeFilterChips.length > 0 ? (
                <div className="cc-aia-filters-chips" aria-label="Active filter summary">
                  {activeFilterChips.map((chip) => (
                    <span key={chip.key} className="cc-aia-filter-chip">
                      {chip.label}
                    </span>
                  ))}
                </div>
              ) : (
                <span className="cc-aia-subtext">No active filters</span>
              )}
            </div>

            <div className="cc-aia-filters-actions">
              {hasActiveFilters && (
                <Button
                  variant="ghost"
                  size="sm"
                  iconLeft={<RotateCcw size={14} />}
                  onClick={resetFilters}
                >
                  Reset Filters
                </Button>
              )}
              <Button
                variant="outline"
                size="sm"
                aria-expanded={filtersExpanded}
                aria-controls="aia-filters-panel"
                iconRight={filtersExpanded ? <ChevronUp size={14} /> : <ChevronDown size={14} />}
                onClick={() => setFiltersExpanded((prev) => !prev)}
              >
                {filtersExpanded ? 'Hide Filters' : 'Show Filters'}
              </Button>
            </div>
          </div>

          {filtersExpanded && (
            <div id="aia-filters-panel" className="cc-aia-filters-body">
              <div className="cc-aia-filters-grid">
                <div className="cc-aia-filter-field">
                  <label className="cc-aia-filter-label" htmlFor="aia-start-date">
                    Start Date (UTC)
                  </label>
                  <Input
                    id="aia-start-date"
                    type="date"
                    size="sm"
                    value={filters.startDate ?? ''}
                    onChange={(e) => updateFilter({ startDate: e.target.value || undefined })}
                  />
                </div>

                <div className="cc-aia-filter-field">
                  <label className="cc-aia-filter-label" htmlFor="aia-end-date">
                    End Date (UTC)
                  </label>
                  <Input
                    id="aia-end-date"
                    type="date"
                    size="sm"
                    value={filters.endDate ?? ''}
                    onChange={(e) => updateFilter({ endDate: e.target.value || undefined })}
                  />
                </div>

                <div className="cc-aia-filter-field">
                  <label className="cc-aia-filter-label" htmlFor="aia-dept">
                    Department
                  </label>
                  <Select
                    id="aia-dept"
                    size="sm"
                    value={filters.departmentId ?? ''}
                    onChange={(e) => updateFilter({ departmentId: e.target.value || undefined })}
                    options={[
                      { value: '', label: 'All Departments' },
                      ...(filterOpts?.departments ?? []),
                    ]}
                  />
                </div>

                <div className="cc-aia-filter-field">
                  <label className="cc-aia-filter-label" htmlFor="aia-provider">
                    Provider
                  </label>
                  <Select
                    id="aia-provider"
                    size="sm"
                    value={filters.provider ?? ''}
                    onChange={(e) => updateFilter({ provider: e.target.value || undefined })}
                    options={[
                      { value: '', label: 'All Providers' },
                      ...(filterOpts?.providers ?? []).map((p) => ({ value: p, label: p })),
                    ]}
                  />
                </div>

                <div className="cc-aia-filter-field">
                  <label className="cc-aia-filter-label" htmlFor="aia-model">
                    Model
                  </label>
                  <Select
                    id="aia-model"
                    size="sm"
                    value={filters.modelName ?? ''}
                    onChange={(e) => updateFilter({ modelName: e.target.value || undefined })}
                    options={[
                      { value: '', label: 'All Models' },
                      ...(filterOpts?.models ?? []).map((m) => ({ value: m, label: m })),
                    ]}
                  />
                </div>

                <div className="cc-aia-filter-field">
                  <label className="cc-aia-filter-label" htmlFor="aia-operation">
                    Operation
                  </label>
                  <Select
                    id="aia-operation"
                    size="sm"
                    value={filters.operationType ?? ''}
                    onChange={(e) => updateFilter({ operationType: e.target.value || undefined })}
                    options={[
                      { value: '', label: 'All Operations' },
                      ...(filterOpts?.operationTypes ?? []).map((op) => ({
                        value: op,
                        label: formatOperationLabel(op),
                      })),
                    ]}
                  />
                </div>

                <div className="cc-aia-filter-field">
                  <label className="cc-aia-filter-label" htmlFor="aia-user">
                    Member
                  </label>
                  <Select
                    id="aia-user"
                    size="sm"
                    value={filters.userId ?? ''}
                    onChange={(e) => updateFilter({ userId: e.target.value || undefined })}
                    options={[
                      { value: '', label: 'All Members' },
                      ...(filterOpts?.users ?? []),
                    ]}
                  />
                </div>

                <div className="cc-aia-filter-field">
                  <label className="cc-aia-filter-label" htmlFor="aia-status">
                    Status
                  </label>
                  <Select
                    id="aia-status"
                    size="sm"
                    value={filters.status ?? ''}
                    onChange={(e) => updateFilter({ status: e.target.value || undefined })}
                    options={[
                      { value: '', label: 'All Statuses' },
                      { value: 'success', label: 'Succeeded' },
                      { value: 'failed', label: 'Failed' },
                    ]}
                  />
                </div>
              </div>

              <div className="cc-aia-filters-footer">
                <span className="cc-aia-subtext">
                  {overview
                    ? `${overview.totalRequests.toLocaleString()} matching event${overview.totalRequests === 1 ? '' : 's'}${overview.testRequests > 0 ? ` (includes ${overview.testRequests} deterministic test call${overview.testRequests === 1 ? '' : 's'})` : ''}`
                    : 'Select filters to narrow telemetry'}
                </span>
                <Button
                  variant="ghost"
                  size="sm"
                  iconLeft={<RotateCcw size={14} />}
                  onClick={resetFilters}
                  disabled={!hasActiveFilters}
                >
                  Reset Filters
                </Button>
              </div>
            </div>
          )}
        </Card>

        {hasInvalidDateRange && (
          <Alert tone="warning" title="Invalid Date Range">
            Start date must be on or before end date. Adjust the date filters to load results.
          </Alert>
        )}

        {errorMsg && !hasInvalidDateRange && (
          <Alert
            tone="error"
            title="AI Analytics Unavailable"
            action={
              <Button variant="outline" size="sm" onClick={triggerRefresh}>
                Try Again
              </Button>
            }
          >
            {errorMsg}
          </Alert>
        )}

        {loading && !hasInvalidDateRange ? (
          <div className="cc-aia-stack">
            <div className="cc-aia-kpi-grid">
              {[1, 2, 3, 4, 5].map((i) => (
                <Card key={i} className="cc-aia-section-card">
                  <Skeleton width="45%" height="0.8rem" />
                  <Skeleton width="55%" height="2rem" />
                  <Skeleton width="85%" height="0.85rem" />
                </Card>
              ))}
            </div>
            <Card className="cc-aia-section-card">
              <Skeleton width="30%" height="1.2rem" />
              <Skeleton width="100%" height="11rem" />
            </Card>
          </div>
        ) : null}

        {!loading && !errorMsg && !hasInvalidDateRange && overview && (
          <>
            <section className="cc-aia-kpi-grid" aria-label="AI Analytics Summary Metrics">
              <StatCard
                id="aia-kpi-requests"
                eyebrow="Volume"
                label="Total LLM Requests"
                value={overview.totalRequests}
                summary={`${overview.userFacingRequests.toLocaleString()} user-facing · ${overview.internalRequests.toLocaleString()} internal`}
                icon={<Activity size={18} />}
              />
              <StatCard
                id="aia-kpi-tokens"
                eyebrow="Consumption"
                label="Reported Tokens"
                value={overview.totalTokens !== null ? overview.totalTokens.toLocaleString() : '—'}
                summary={
                  overview.totalRequests > 0
                    ? `In ${formatInt(overview.inputTokens)} · Out ${formatInt(overview.outputTokens)} · ${overview.coverage.usageKnownCount}/${overview.totalRequests} reported`
                    : 'No usage events recorded'
                }
                icon={<Layers size={18} />}
              />
              <StatCard
                id="aia-kpi-cost"
                eyebrow="Spend Estimate"
                label="Estimated Cost (USD)"
                value={
                  overview.totalRequests === 0
                    ? '$0.00'
                    : formatUsd(overview.estimatedCostUsd)
                }
                summary={
                  overview.totalRequests > 0
                    ? `${overview.coverage.costEstimatedCount} priced · ${overview.coverage.costFreeCount} free · ${overview.coverage.costUnavailableCount} unpriced`
                    : 'No cost records yet'
                }
                icon={<Coins size={18} />}
              />
              <StatCard
                id="aia-kpi-failed"
                eyebrow="Reliability"
                label="Failed Attempts"
                value={overview.failedRequests}
                summary={
                  overview.totalRequests > 0
                    ? `${Math.round((overview.failedRequests / overview.totalRequests) * 100)}% failure rate`
                    : 'No failures recorded'
                }
                icon={<AlertTriangle size={18} />}
              />
              <StatCard
                id="aia-kpi-models"
                eyebrow="Routing"
                label="Distinct Models"
                value={overview.distinctModelsCount}
                summary={
                  overview.testRequests > 0
                    ? `Includes ${overview.testRequests} deterministic test call${overview.testRequests === 1 ? '' : 's'}`
                    : 'Across active providers'
                }
                icon={<Cpu size={18} />}
              />
            </section>

            <Card className="cc-aia-section-card">
              <SectionHeader
                title="Usage Over Time"
                description={`Showing ${overview.bucketGranularity === 'week' ? 'weekly buckets' : 'daily buckets'} across matching upstream LLM invocations.`}
              />

              {overview.trends.length === 0 ? (
                <EmptyState
                  icon={<BarChart3 size={28} />}
                  title="No usage timeline data"
                  description={
                    hasActiveFilters
                      ? 'No LLM events matched the current filters.'
                      : 'AI usage trends will appear after members send queries or chat turns.'
                  }
                />
              ) : (
                <div className="cc-aia-chart-wrap">
                  <div className="cc-aia-chart-bars" role="img" aria-label="AI requests trend chart">
                    {overview.trends.map((bucket) => {
                      const successPct = Math.round((bucket.successCount / maxBucketRequests) * 100)
                      const failedPct = Math.round((bucket.failedCount / maxBucketRequests) * 100)
                      const tooltip = `${bucket.label}: ${bucket.requestCount} requests (${bucket.successCount} ok, ${bucket.failedCount} failed), ${formatInt(bucket.totalTokens)} tokens, est. ${formatUsd(bucket.estimatedCostUsd)}`
                      return (
                        <div key={bucket.bucketStart} className="cc-aia-bar-col" title={tooltip}>
                          <span className="cc-aia-bar-value">{bucket.requestCount}</span>
                          <div className="cc-aia-bar-track">
                            {bucket.failedCount > 0 && (
                              <div
                                className="cc-aia-bar-failed"
                                style={{ height: `${Math.max(4, failedPct)}%` }}
                              />
                            )}
                            {bucket.successCount > 0 && (
                              <div
                                className="cc-aia-bar-success"
                                style={{ height: `${Math.max(4, successPct)}%` }}
                              />
                            )}
                          </div>
                          <span className="cc-aia-bar-label">{bucket.label}</span>
                        </div>
                      )
                    })}
                  </div>
                  <div className="cc-aia-chart-legend">
                    <div className="cc-aia-legend-items">
                      <span>
                        <span className="cc-aia-legend-dot is-success" />
                        Succeeded requests
                      </span>
                      <span>
                        <span className="cc-aia-legend-dot is-failed" />
                        Failed attempts
                      </span>
                    </div>
                    <span>Hover a bar for token and cost details</span>
                  </div>
                </div>
              )}
            </Card>

            <section className="cc-aia-charts-row" aria-label="AI Usage Composition and Token Distribution">
              <Card className="cc-aia-section-card">
                <SectionHeader
                  title="Usage by Operation Type"
                  description="Share of matching upstream LLM requests across user-facing and internal operations."
                />

                {donutSegments.length === 0 ? (
                  <EmptyState
                    icon={<PieChart size={28} />}
                    title="No operation breakdown available"
                    description={
                      hasActiveFilters
                        ? 'No LLM operations matched the active filters.'
                        : 'Operation composition will appear after AI requests are recorded.'
                    }
                  />
                ) : (
                  <div className="cc-aia-donut-layout">
                    <div
                      className="cc-aia-donut-wrap"
                      role="img"
                      aria-label={`Operation breakdown across ${operationTotalRequests} requests`}
                    >
                      <svg viewBox="0 0 160 160" className="cc-aia-donut-svg">
                        <circle cx="80" cy="80" r="57" className="cc-aia-donut-track" />
                        {donutSegments.map((seg) => {
                          const opLabel = formatOperationLabel(seg.operationType)
                          const opClass: 'Internal' | 'User-facing' = seg.isInternal
                            ? 'Internal'
                            : 'User-facing'
                          const payload = {
                            kind: 'operation' as const,
                            id: seg.operationType,
                            label: opLabel,
                            count: seg.requestCount,
                            pct: seg.pct,
                            classification: opClass,
                          }
                          const commonProps = {
                            tabIndex: 0,
                            role: 'button' as const,
                            'aria-label': `${opLabel}: ${seg.requestCount.toLocaleString()} requests (${seg.pct}%), ${opClass}`,
                            onMouseEnter: (e: React.MouseEvent<SVGElement>) =>
                              openElementTooltip(e.currentTarget, payload),
                            onMouseLeave: () => setChartTooltip(null),
                            onFocus: (e: React.FocusEvent<SVGElement>) =>
                              openElementTooltip(e.currentTarget, payload),
                            onBlur: () => setChartTooltip(null),
                            onClick: (e: React.MouseEvent<SVGElement>) => {
                              if (chartTooltip?.id === payload.id) {
                                setChartTooltip(null)
                              } else {
                                openElementTooltip(e.currentTarget, payload)
                              }
                            },
                          }
                          return seg.isSingleFull ? (
                            <circle
                              key={seg.operationType}
                              cx="80"
                              cy="80"
                              r="57"
                              fill="none"
                              stroke={seg.color}
                              strokeWidth="22"
                              className="cc-aia-donut-segment"
                              {...commonProps}
                            />
                          ) : (
                            <path
                              key={seg.operationType}
                              d={seg.pathD}
                              fill={seg.color}
                              className="cc-aia-donut-segment cc-aia-donut-slice-border"
                              {...commonProps}
                            />
                          )
                        })}
                      </svg>
                      <div className="cc-aia-donut-center">
                        <span className="cc-aia-donut-center-value">
                          {operationTotalRequests.toLocaleString()}
                        </span>
                        <span className="cc-aia-donut-center-label">Requests</span>
                      </div>
                    </div>

                    <div className="cc-aia-donut-legend" aria-label="Operation type legend">
                      {donutSegments.map((seg) => (
                        <div
                          key={seg.operationType}
                          className="cc-aia-legend-row"
                          title={`${formatOperationLabel(seg.operationType)} — ${seg.successCount} ok, ${seg.failedCount} failed`}
                        >
                          <div className="cc-aia-legend-left">
                            <span
                              className="cc-aia-swatch"
                              style={{ backgroundColor: seg.color }}
                              aria-hidden="true"
                            />
                            <span className="cc-aia-legend-name">
                              {formatOperationLabel(seg.operationType)}
                            </span>
                            <Badge tone={seg.isInternal ? 'warning' : 'neutral'} size="sm">
                              {seg.isInternal ? 'Internal' : 'User-facing'}
                            </Badge>
                          </div>
                          <div className="cc-aia-legend-stats">
                            <span className="cc-aia-legend-count">
                              {seg.requestCount.toLocaleString()}
                            </span>
                            <span className="cc-aia-legend-pct">({seg.pct}%)</span>
                          </div>
                        </div>
                      ))}
                    </div>
                  </div>
                )}
              </Card>

              <Card className="cc-aia-section-card">
                <SectionHeader
                  title="Input vs Output Tokens"
                  description="Provider-reported prompt context tokens compared against generated completion tokens."
                />

                {overview.totalRequests === 0 ||
                overview.coverage.usageKnownCount === 0 ||
                (overview.inputTokens === null && overview.outputTokens === null) ? (
                  <EmptyState
                    icon={<Layers size={28} />}
                    title="Token telemetry unavailable"
                    description={
                      overview.totalRequests === 0
                        ? 'Input and output token shares will appear after AI requests run.'
                        : `Provider token usage was unavailable for all ${overview.coverage.usageUnavailableCount} matching request${overview.coverage.usageUnavailableCount === 1 ? '' : 's'}.`
                    }
                  />
                ) : (
                  (() => {
                    const inputVal = overview.inputTokens
                    const outputVal = overview.outputTokens
                    const combinedVal =
                      inputVal !== null && outputVal !== null ? inputVal + outputVal : null
                    const canRenderSplit =
                      inputVal !== null &&
                      outputVal !== null &&
                      combinedVal !== null &&
                      combinedVal > 0
                    const inputPct =
                      inputVal !== null && combinedVal !== null && combinedVal > 0
                        ? Math.round((inputVal / combinedVal) * 1000) / 10
                        : null
                    const outputPct =
                      outputVal !== null && combinedVal !== null && combinedVal > 0
                        ? Math.round((outputVal / combinedVal) * 1000) / 10
                        : null

                    return (
                      <div className="cc-aia-split-summary">
                        <div className="cc-aia-token-bar-wrap">
                          <div className="cc-aia-token-bar-header">
                            <span className="cc-aia-token-total-val">
                              {formatInt(combinedVal ?? overview.totalTokens)} total tokens
                            </span>
                            <span className="cc-aia-subtext">
                              {overview.coverage.usageKnownCount}/{overview.totalRequests} requests reported
                            </span>
                          </div>

                          {canRenderSplit && inputVal !== null && outputVal !== null ? (
                            <div
                              className="cc-aia-token-bar"
                              role="img"
                              aria-label={`Input tokens ${inputPct}%, Output tokens ${outputPct}%`}
                            >
                              {inputVal > 0 && (
                                <div
                                  className={`cc-aia-token-segment-input${outputVal > 0 ? ' has-separator' : ''}`}
                                  style={{ width: `${inputPct}%` }}
                                  tabIndex={0}
                                  role="button"
                                  aria-label={`Input Tokens (Context): ${inputVal.toLocaleString()} tokens${inputPct !== null ? ` (${inputPct}%)` : ''}`}
                                  onMouseEnter={(e) =>
                                    openElementTooltip(e.currentTarget, {
                                      kind: 'token',
                                      id: 'token-input',
                                      label: 'Input Tokens (Context)',
                                      count: inputVal,
                                      pct: inputPct,
                                    })
                                  }
                                  onMouseLeave={() => setChartTooltip(null)}
                                  onFocus={(e) =>
                                    openElementTooltip(e.currentTarget, {
                                      kind: 'token',
                                      id: 'token-input',
                                      label: 'Input Tokens (Context)',
                                      count: inputVal,
                                      pct: inputPct,
                                    })
                                  }
                                  onBlur={() => setChartTooltip(null)}
                                  onClick={(e) => {
                                    if (chartTooltip?.id === 'token-input') {
                                      setChartTooltip(null)
                                    } else {
                                      openElementTooltip(e.currentTarget, {
                                        kind: 'token',
                                        id: 'token-input',
                                        label: 'Input Tokens (Context)',
                                        count: inputVal,
                                        pct: inputPct,
                                      })
                                    }
                                  }}
                                />
                              )}
                              {outputVal > 0 && (
                                <div
                                  className="cc-aia-token-segment-output"
                                  style={{ width: `${outputPct}%` }}
                                  tabIndex={0}
                                  role="button"
                                  aria-label={`Output Tokens (Generated): ${outputVal.toLocaleString()} tokens${outputPct !== null ? ` (${outputPct}%)` : ''}`}
                                  onMouseEnter={(e) =>
                                    openElementTooltip(e.currentTarget, {
                                      kind: 'token',
                                      id: 'token-output',
                                      label: 'Output Tokens (Generated)',
                                      count: outputVal,
                                      pct: outputPct,
                                    })
                                  }
                                  onMouseLeave={() => setChartTooltip(null)}
                                  onFocus={(e) =>
                                    openElementTooltip(e.currentTarget, {
                                      kind: 'token',
                                      id: 'token-output',
                                      label: 'Output Tokens (Generated)',
                                      count: outputVal,
                                      pct: outputPct,
                                    })
                                  }
                                  onBlur={() => setChartTooltip(null)}
                                  onClick={(e) => {
                                    if (chartTooltip?.id === 'token-output') {
                                      setChartTooltip(null)
                                    } else {
                                      openElementTooltip(e.currentTarget, {
                                        kind: 'token',
                                        id: 'token-output',
                                        label: 'Output Tokens (Generated)',
                                        count: outputVal,
                                        pct: outputPct,
                                      })
                                    }
                                  }}
                                />
                              )}
                            </div>
                          ) : (
                            <div className="cc-aia-subtext">
                              Relative percentage requires both input and output counts above zero.
                            </div>
                          )}
                        </div>

                        <div className="cc-aia-token-rows">
                          <div className="cc-aia-token-row">
                            <div className="cc-aia-legend-left">
                              <span
                                className="cc-aia-swatch"
                                style={{ backgroundColor: 'var(--color-aia-input-tokens)' }}
                                aria-hidden="true"
                              />
                              <span className="cc-aia-legend-name">Input Tokens (Context)</span>
                            </div>
                            <div className="cc-aia-legend-stats">
                              <span className="cc-aia-legend-count">
                                {inputVal !== null ? inputVal.toLocaleString() : 'Unavailable'}
                              </span>
                              {inputPct !== null && (
                                <span className="cc-aia-legend-pct">({inputPct}%)</span>
                              )}
                            </div>
                          </div>

                          <div className="cc-aia-token-row">
                            <div className="cc-aia-legend-left">
                              <span
                                className="cc-aia-swatch"
                                style={{ backgroundColor: 'var(--color-aia-output-tokens)' }}
                                aria-hidden="true"
                              />
                              <span className="cc-aia-legend-name">Output Tokens (Generated)</span>
                            </div>
                            <div className="cc-aia-legend-stats">
                              <span className="cc-aia-legend-count">
                                {outputVal !== null ? outputVal.toLocaleString() : 'Unavailable'}
                              </span>
                              {outputPct !== null && (
                                <span className="cc-aia-legend-pct">({outputPct}%)</span>
                              )}
                            </div>
                          </div>
                        </div>

                        {overview.coverage.usageUnavailableCount > 0 && (
                          <span className="cc-aia-subtext">
                            Excludes {overview.coverage.usageUnavailableCount} request
                            {overview.coverage.usageUnavailableCount === 1 ? '' : 's'} where provider
                            token telemetry was unavailable.
                          </span>
                        )}
                      </div>
                    )
                  })()
                )}
              </Card>
            </section>

            <Card className="cc-aia-section-card">
              <SectionHeader
                title="Organization Breakdowns"
                description="Inspect AI consumption across historical department snapshots, providers/models, and organization members."
                actions={
                  <div className="cc-aia-breakdown-tabs" role="tablist" aria-label="Breakdown views">
                    <Button
                      role="tab"
                      aria-selected={activeTab === 'departments'}
                      variant={activeTab === 'departments' ? 'primary' : 'outline'}
                      size="sm"
                      onClick={() => setActiveTab('departments')}
                    >
                      Departments ({departments.length})
                    </Button>
                    <Button
                      role="tab"
                      aria-selected={activeTab === 'models'}
                      variant={activeTab === 'models' ? 'primary' : 'outline'}
                      size="sm"
                      onClick={() => setActiveTab('models')}
                    >
                      Models ({models.length})
                    </Button>
                    <Button
                      role="tab"
                      aria-selected={activeTab === 'users'}
                      variant={activeTab === 'users' ? 'primary' : 'outline'}
                      size="sm"
                      onClick={() => setActiveTab('users')}
                    >
                      Users ({users.length})
                    </Button>
                  </div>
                }
              />

              {activeTab === 'departments' && (
                <DataTable<AIAnalyticsDepartmentRow>
                  columns={departmentColumns}
                  data={departments}
                  keyExtractor={(row) => `${row.departmentId ?? 'unassigned'}-${row.departmentName}`}
                  emptyTitle="No department usage recorded"
                  emptyDescription="Department snapshots are recorded automatically when members invoke the AI assistant."
                />
              )}

              {activeTab === 'models' && (
                <DataTable<AIAnalyticsModelRow>
                  columns={modelColumns}
                  data={models}
                  keyExtractor={(row) => `${row.provider}::${row.modelName}`}
                  emptyTitle="No model usage recorded"
                  emptyDescription="Upstream provider and model statistics will appear here once AI requests occur."
                />
              )}

              {activeTab === 'users' && (
                <DataTable<AIAnalyticsUserRow>
                  columns={userColumns}
                  data={users}
                  keyExtractor={(row) => row.userId ?? row.userName}
                  emptyTitle="No user usage recorded"
                  emptyDescription="Member-level request and token statistics will appear here once AI requests occur."
                />
              )}
            </Card>

            <Card className="cc-aia-section-card">
              <SectionHeader
                title="Recent AI Activity"
                description="Metadata-only ledger of recent upstream LLM attempts. Prompt text, message bodies, and retrieved document content are never stored."
              />

              <DataTable<AIAnalyticsActivityItem>
                columns={activityColumns}
                data={activityItems}
                keyExtractor={(item) => item.id}
                emptyTitle={hasActiveFilters ? 'No matching AI activity' : 'No AI activity recorded yet'}
                emptyDescription={
                  hasActiveFilters
                    ? 'Try clearing or widening your filter criteria.'
                    : 'Metadata events will appear here after chat turns or RAG queries run.'
                }
              />

              {activityTotal > 0 && (
                <Pagination
                  currentPage={page}
                  totalPages={totalPages}
                  totalItems={activityTotal}
                  pageSize={pageSize}
                  pageSizeOptions={[10, 20, 50]}
                  onPageChange={setPage}
                  onPageSizeChange={(nextSize) => {
                    setPageSize(nextSize)
                    setPage(1)
                  }}
                />
              )}
            </Card>
          </>
        )}
      </div>
      {chartTooltip &&
        typeof document !== 'undefined' &&
        createPortal(
          <div
            role="tooltip"
            className={`cc-aia-tooltip${chartTooltip.placeBelow ? ' is-below' : ''}`}
            style={{ left: `${chartTooltip.x}px`, top: `${chartTooltip.y}px` }}
          >
            <div className="cc-aia-tooltip-title">{chartTooltip.label}</div>
            {chartTooltip.kind === 'operation' ? (
              <>
                <div className="cc-aia-tooltip-row">
                  <span>Requests</span>
                  <span className="cc-aia-tooltip-val">
                    {chartTooltip.count.toLocaleString()} ({chartTooltip.pct}%)
                  </span>
                </div>
                <div className="cc-aia-tooltip-row">
                  <span>Classification</span>
                  <span className="cc-aia-tooltip-val">{chartTooltip.classification}</span>
                </div>
              </>
            ) : (
              <div className="cc-aia-tooltip-row">
                <span>Tokens</span>
                <span className="cc-aia-tooltip-val">
                  {chartTooltip.count.toLocaleString()}
                  {chartTooltip.pct !== null ? ` (${chartTooltip.pct}%)` : ''}
                </span>
              </div>
            )}
          </div>,
          document.body,
        )}
    </PageContainer>
  )
}
