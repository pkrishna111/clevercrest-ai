import { useEffect, useMemo, useState } from 'react'
import { getAuditEvents, type AuditEvent } from './auditLogsApi'
import { AuditLogTable } from './components/AuditLogTable'

type AuditLogsRenderState =
  | { kind: 'loading' }
  | { kind: 'success'; events: AuditEvent[] }
  | { kind: 'error' }

export function AuditLogsPage() {
  const [state, setState] = useState<AuditLogsRenderState>({ kind: 'loading' })

  useEffect(() => {
    let cancelled = false
    void (async () => {
      const result = await getAuditEvents()
      if (cancelled) return
      if (result.kind === 'success') {
        setState({ kind: 'success', events: result.events })
        return
      }
      setState({ kind: 'error' })
    })()
    return () => {
      cancelled = true
    }
  }, [])

  const summary = useMemo(() => {
    if (state.kind !== 'success') return ''
    const documentEvents = state.events.filter(
      (event) => event.resourceType === 'document',
    ).length
    return `${state.events.length} recorded ${state.events.length === 1 ? 'event' : 'events'} · ${documentEvents} affecting documents`
  }, [state])

  return (
    <section className="audit-logs-page" aria-labelledby="audit-logs-title">
      <header className="audit-logs-header">
        <div className="crest-divider" aria-hidden="true"><span /><span /></div>
        <p className="eyebrow">Account</p>
        <h1 id="audit-logs-title" className="audit-logs-title">Audit Logs</h1>
        <p className="audit-logs-subheading">
          An account of important activity across this organization: who acted, what
          they did, which knowledge or setting was affected, and when. This record is
          read-only and is kept for accountability, not for editing.
        </p>
      </header>

      {state.kind === 'loading' && (
        <p className="audit-logs-state" role="status" aria-live="polite">
          Loading audit events…
        </p>
      )}

      {state.kind === 'error' && (
        <div className="audit-logs-state audit-logs-state-error" role="alert" aria-live="assertive">
          <p className="eyebrow">Unavailable</p>
          <p>Audit events could not be loaded. Return shortly or sign out if the issue continues.</p>
        </div>
      )}

      {state.kind === 'success' && (
        <>
          <p className="eyebrow audit-logs-summary">{summary}</p>

          {state.events.length === 0 ? (
            <div className="audit-logs-empty">
              <p className="eyebrow">Nothing recorded</p>
              <p>
                No activity has been recorded for this organization yet. Events appear
                here as administrative and knowledge activity takes place.
              </p>
            </div>
          ) : (
            <AuditLogTable events={state.events} />
          )}

          <p className="audit-logs-footnote">
            CleverCrest is not recording audit events yet. The entries above are sample
            frontend data illustrating the governance record this screen will present,
            and nothing here is stored, acknowledged, or retained.
          </p>
        </>
      )}
    </section>
  )
}

export default AuditLogsPage