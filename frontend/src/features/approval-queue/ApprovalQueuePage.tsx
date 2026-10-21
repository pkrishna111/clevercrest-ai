import { useEffect, useState } from 'react'
import { StatCard } from '../../components/ui/StatCard'
import { getApprovalQueue, type ApprovalQueueItem } from './approvalQueueApi'
import { ApprovalQueueTable } from './components/ApprovalQueueTable'

type ApprovalQueueRenderState =
  | { kind: 'loading' }
  | { kind: 'success'; items: ApprovalQueueItem[]; total: number }
  | { kind: 'forbidden'; message?: string }
  | { kind: 'error' }

type QueueTab = 'pending' | 'completed' | 'all'

export function ApprovalQueuePage() {
  const [activeTab, setActiveTab] = useState<QueueTab>('pending')
  const [state, setState] = useState<ApprovalQueueRenderState>({ kind: 'loading' })

  const handleTabChange = (tab: QueueTab) => {
    if (tab === activeTab) return
    setActiveTab(tab)
    setState({ kind: 'loading' })
  }

  useEffect(() => {
    let cancelled = false
    void (async () => {
      const result = await getApprovalQueue(activeTab)
      if (cancelled) return
      if (result.kind === 'success') {
        setState({ kind: 'success', items: result.items, total: result.total })
        return
      }
      if (result.kind === 'forbidden') {
        setState({ kind: 'forbidden', message: result.message })
        return
      }
      setState({ kind: 'error' })
    })()
    return () => {
      cancelled = true
    }
  }, [activeTab])

  return (
    <section className="approval-queue-page" aria-labelledby="approval-queue-title">
      <header className="approval-queue-header">
        <div className="crest-divider" aria-hidden="true"><span /><span /></div>
        <p className="eyebrow">Operations</p>
        <h1 id="approval-queue-title" className="approval-queue-title">Approval Queue</h1>
        <p className="approval-queue-subheading">
          Documents submitted for organizational knowledge approval wait here until a
          reviewer decides whether they may become CleverCrest knowledge. Only approved
          and successfully processed documents can answer questions.
        </p>
      </header>

      {/* Queue View Tabs */}
      <div
        role="tablist"
        aria-label="Filter approval queue by status"
        style={{
          display: 'inline-flex',
          background: 'var(--color-surface, #1e1e24)',
          padding: '4px',
          borderRadius: '8px',
          border: '1px solid var(--color-border, #333)',
          marginBottom: 'var(--space-5)',
          gap: '4px',
        }}
      >
        {[
          { id: 'pending', label: 'Pending Review' },
          { id: 'completed', label: 'Completed Decisions' },
          { id: 'all', label: 'All Reviews' },
        ].map((tab) => (
          <button
            key={tab.id}
            type="button"
            role="tab"
            aria-selected={activeTab === tab.id}
            onClick={() => handleTabChange(tab.id as QueueTab)}
            style={{
              padding: '0.4rem 1rem',
              fontSize: '0.8125rem',
              fontWeight: activeTab === tab.id ? 600 : 400,
              background: activeTab === tab.id ? 'var(--color-brand)' : 'transparent',
              color: activeTab === tab.id ? '#fff' : 'var(--color-muted)',
              border: 'none',
              borderRadius: '6px',
              cursor: 'pointer',
              transition: 'background 0.15s ease, color 0.15s ease',
            }}
          >
            {tab.label}
          </button>
        ))}
      </div>

      {state.kind === 'loading' && (
        <p className="approval-queue-state" role="status" aria-live="polite">
          Loading the approval queue…
        </p>
      )}

      {state.kind === 'forbidden' && (
        <div className="approval-queue-state approval-queue-state-error" role="alert" aria-live="assertive">
          <p className="eyebrow">Access Restricted</p>
          <p>{state.message || 'You do not have permission to access the Approval Queue. This console is restricted to reviewers and document managers.'}</p>
        </div>
      )}

      {state.kind === 'error' && (
        <div className="approval-queue-state approval-queue-state-error" role="alert" aria-live="assertive">
          <p className="eyebrow">Unavailable</p>
          <p>The approval queue could not be loaded. Return shortly or sign out if the issue continues.</p>
        </div>
      )}

      {state.kind === 'success' && (
        <>
          <div className="approval-queue-overview">
            <StatCard
              id="awaiting-review"
              cardIndex="01"
              eyebrow="Governance"
              label={
                activeTab === 'pending'
                  ? 'Awaiting review'
                  : activeTab === 'completed'
                    ? 'Decisions on file'
                    : 'Total review records'
              }
              value={state.items.length}
              summary={
                activeTab === 'pending'
                  ? state.items.length === 1
                    ? 'One document awaiting reviewer action.'
                    : `${state.items.length} documents awaiting reviewer action.`
                  : activeTab === 'completed'
                    ? `${state.items.length} completed review decisions archived in history.`
                    : `${state.items.length} total document reviews across all states.`
              }
            />
          </div>

          <p className="eyebrow approval-queue-summary">
            {activeTab === 'pending'
              ? `${state.items.length} awaiting approval`
              : activeTab === 'completed'
                ? `${state.items.length} completed decisions`
                : `${state.items.length} total records`}
          </p>

          {state.items.length === 0 ? (
            <div className="approval-queue-empty">
              <p className="eyebrow">Nothing to display</p>
              <p>
                {activeTab === 'pending'
                  ? 'No documents are currently awaiting approval. Submitted documents appear here until decided.'
                  : activeTab === 'completed'
                    ? 'No completed decisions yet. Approved, rejected, and revision-requested documents appear here.'
                    : 'No documents have been submitted for review yet.'}
              </p>
            </div>
          ) : (
            <ApprovalQueueTable items={state.items} />
          )}
        </>
      )}
    </section>
  )
}

export default ApprovalQueuePage
