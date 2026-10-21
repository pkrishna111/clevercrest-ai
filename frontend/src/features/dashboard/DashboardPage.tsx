import { useEffect, useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import type { ActivityStatus, DashboardOverview } from '../../app/dashboard/dashboardApi'
import { getDashboardOverview } from '../../app/dashboard/dashboardApi'
import { routePaths } from '../../app/router/routes'
import { useAuth } from '../../app/auth/useAuth'
import { StatusChip } from '../../components/ui/StatusChip'
import { StatCard } from '../../components/ui/StatCard'
import { ListCard } from '../../components/ui/ListCard'

function getGreetingFromTime(hour: number): string {
  if (hour >= 5 && hour < 12) return 'Good morning'
  if (hour >= 12 && hour < 17) return 'Good afternoon'
  return 'Good evening'
}

type DashboardRenderState =
  | { kind: 'loading' }
  | { kind: 'success'; overview: DashboardOverview }
  | { kind: 'error' }

function renderMark(status: ActivityStatus | null) {
  if (status === 'approved' || status === 'processing' || status === 'pending' || status === 'rejected' || status === 'failed') {
    return status
  }
  return undefined
}

export function DashboardPage() {
  const { currentUser } = useAuth()
  const [state, setState] = useState<DashboardRenderState>({ kind: 'loading' })

  const greeting = useMemo(() => {
    const base = getGreetingFromTime(new Date().getHours())
    const name = (currentUser?.first_name?.trim()) || null
    return name ? `${base}, ${name}.` : `${base}.`
  }, [currentUser])

  useEffect(() => {
    let cancelled = false
    void (async () => {
      const result = await getDashboardOverview()
      if (cancelled) return
      if (result.kind === 'success') setState({ kind: 'success', overview: result.overview })
      else setState({ kind: 'error' })
    })()
    return () => {
      cancelled = true
    }
  }, [])

  if (state.kind === 'loading') {
    return (
      <section className="dashboard-page dashboard-page-loading" aria-live="polite">
        <div className="crest-divider" aria-hidden="true"><span /><span /></div>
        <p className="eyebrow">Overview</p>
        <h1 className="dashboard-greeting">Preparing your organization overview…</h1>
      </section>
    )
  }

  if (state.kind === 'error') {
    return (
      <section className="dashboard-page dashboard-page-error" aria-live="assertive">
        <div className="crest-divider" aria-hidden="true"><span /><span /></div>
        <p className="eyebrow">Overview</p>
        <h1 className="dashboard-greeting">Dashboard data could not be loaded.</h1>
        <p className="dashboard-subheading">
          The organizational overview is temporarily unavailable. Return later or sign out if the issue continues.
        </p>
      </section>
    )
  }

  const { overview } = state
  const orgLine = overview.organizationName
    ? `Here's what is happening across ${overview.organizationName}.`
    : 'Here\'s what is happening across your organization.'

  return (
    <section className="dashboard-page" aria-labelledby="dashboard-greeting-title">
      <header className="dashboard-header">
        <div className="crest-divider" aria-hidden="true"><span /><span /></div>
        <p className="eyebrow">Overview</p>
        <h1 id="dashboard-greeting-title" className="dashboard-greeting">{greeting}</h1>
        <p className="dashboard-subheading">{orgLine}</p>
      </header>

      <section className="dashboard-section" aria-labelledby="metrics-heading">
        <div className="dashboard-section-header">
          <h2 id="metrics-heading" className="dashboard-section-title">At a glance</h2>
        </div>
        <div className="foundation-grid dashboard-metrics-grid" aria-label="Key metrics">
          {overview.metrics.map((metric) => <StatCard key={metric.id} {...metric} />)}
        </div>
      </section>

      <section className="dashboard-section" aria-labelledby="activity-heading">
        <div className="dashboard-section-header">
          <h2 id="activity-heading" className="dashboard-section-title">Recent activity</h2>
          <p className="eyebrow">Updated {new Date(overview.generatedAt).toLocaleString()}</p>
        </div>
        <ul className="dashboard-activity-list" aria-label="Recent activity items">
          {overview.recentActivity.map((item) => (
            <li key={item.id} className="dashboard-activity-item" data-status={renderMark(item.status)}>
              <div className="dashboard-activity-head">
                <p className="eyebrow dashboard-activity-timestamp">{item.timestamp}</p>
                {item.status !== undefined && item.status !== null && <StatusChip status={item.status} />}
              </div>
              <p className="dashboard-activity-line">
                <strong>{item.actorName}</strong>
                {' '}{item.action}{' '}
                {item.route
                  ? <Link className="dashboard-activity-target" to={item.route}>{item.targetLabel}</Link>
                  : <span className="dashboard-activity-target">{item.targetLabel}</span>}
              </p>
              {item.actorEmail && (
                <p className="dashboard-activity-metadata">{item.actorEmail}</p>
              )}
            </li>
          ))}
        </ul>
      </section>

      <section className="dashboard-section" aria-labelledby="operations-heading">
        <div className="dashboard-section-header">
          <h2 id="operations-heading" className="dashboard-section-title">Operations</h2>
        </div>
        <div className="dashboard-operational-grid">
          <ListCard
            eyebrow="Approvals"
            cardIndex="A"
            title="Pending approvals"
            count={`${overview.pendingApprovals.length.toString()} pending`}
            items={overview.pendingApprovals}
            routePath={routePaths.approvalQueue}
            routeLabel="Go to Approval Queue"
          />
          <ListCard
            eyebrow="Processing"
            cardIndex="B"
            title="Processing jobs"
            count={`${overview.processingSummary.length.toString()} active or failed`}
            items={overview.processingSummary}
            routePath={routePaths.processingJobs}
            routeLabel="Go to Processing Jobs"
          />
        </div>
      </section>
    </section>
  )
}

export default DashboardPage
