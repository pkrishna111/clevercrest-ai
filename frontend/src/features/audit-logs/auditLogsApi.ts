/**
 * Audit Logs service boundary (frontend only).
 *
 * STATUS
 * ------
 * There is no audit backend, no audit service, no event recorder, and no audit
 * persistence. `getAuditEvents` returns MOCK FIXTURE data so the governance
 * surface required by DESIGN.md §12 and §31 rule 8 can be built and reviewed.
 * Nothing in this module records, acknowledges, edits, exports, or deletes an
 * event. The screen is strictly read-only.
 *
 * Deliberately NOT implemented here (see project implementation boundary):
 * - real audit event recording, audit persistence, audit database records
 * - filtering, search, date ranges, saved searches, export, pagination
 * - event acknowledgement, review marking, deletion, editing, clearing
 * - actor resolution, identity lookup, permission enforcement
 *
 * EVENT CONTENT IS PRESENTATION DATA. Each entry describes a CleverCrest
 * workflow that the product already models — authentication, documents,
 * collections, processing, and settings — using names already visible in the
 * rest of the application so the record reads consistently. No entry
 * corresponds to an event CleverCrest has actually recorded.
 */

import type { KnowledgeDocumentStatus } from '../../app/documents/documentsApi'

/**
 * The kinds of resource an audit event can concern. Deliberately small: the
 * screen shows a resource label, not a routing or permission model.
 */
export type AuditResourceType = 'document' | 'collection' | 'organization' | 'user'

/**
 * One recorded governance event, as the audit screen presents it.
 */
export interface AuditEvent {
  id: string
  occurredAt: string
  /** Person or service responsible. System work is attributed to the service. */
  actorName: string
  action: string
  resourceType: AuditResourceType
  resourceName: string
  /** One concise sentence. Longer context stays out of the table. */
  details: string
  /**
   * Knowledge-lifecycle outcome where the action has one, expressed with the
   * existing DESIGN.md §13 status vocabulary so the established semantic
   * colours apply. `null` for every other event. The type is reused from
   * `documentsApi`; it is neither extended nor redefined here.
   */
  outcome: KnowledgeDocumentStatus | null
}

export type GetAuditEventsResult =
  | { kind: 'success'; events: AuditEvent[]; generatedAt: string }
  | { kind: 'unauthenticated' }
  | { kind: 'forbidden' }
  | { kind: 'error'; status: number }
  | { kind: 'network' }

const MINUTE_MS = 60_000
const HOUR_MS = 60 * MINUTE_MS
const DAY_MS = 24 * HOUR_MS

/** Anchor for the fixture so relative timestamps stay meaningful. */
const fixtureNow = Date.now()

function minutesAgo(minutes: number): string {
  return new Date(fixtureNow - minutes * MINUTE_MS).toISOString()
}

function hoursAgo(hours: number): string {
  return new Date(fixtureNow - hours * HOUR_MS).toISOString()
}

function daysAgo(days: number): string {
  return new Date(fixtureNow - days * DAY_MS).toISOString()
}

/**
 * MOCK FIXTURE — representative governance activity, newest first.
 *
 * Names are the ones already used across the application so the record stays
 * visually consistent: documents and shelves come from the shared fixture, and
 * people use the same names and addresses the Dashboard already displays.
 * Nothing here is a real CleverCrest event.
 */
const auditEventFixtures: readonly AuditEvent[] = [
  {
    id: 'audit-01',
    occurredAt: minutesAgo(18),
    actorName: 'Processing service',
    action: 'Processing completed',
    resourceType: 'document',
    resourceName: 'Integration Notes',
    details: 'Preparation finished for Projects and the document is ready for review.',
    outcome: null,
  },
  {
    id: 'audit-02',
    occurredAt: hoursAgo(2),
    actorName: 'Priya Raman',
    action: 'Document approved',
    resourceType: 'document',
    resourceName: 'Reporting Requirements',
    details: 'Approved as Version 1 in Projects and released to knowledge.',
    outcome: 'approved',
  },
  {
    id: 'audit-03',
    occurredAt: hoursAgo(5),
    actorName: 'Sarah Chen',
    action: 'Settings updated',
    resourceType: 'organization',
    resourceName: 'Acme Organization',
    details: 'Organization profile description was changed.',
    outcome: null,
  },
  {
    id: 'audit-04',
    occurredAt: daysAgo(1),
    actorName: 'Processing service',
    action: 'Processing stopped',
    resourceType: 'document',
    resourceName: 'Health and Safety Briefing',
    details: 'Preparation stopped before indexing, so the document is not available to knowledge.',
    outcome: null,
  },
  {
    id: 'audit-05',
    occurredAt: daysAgo(1) + hoursAgo(3),
    actorName: 'Priya Raman',
    action: 'Document uploaded',
    resourceType: 'document',
    resourceName: 'Health and Safety Briefing',
    details: 'Added to HR Policies as Version 1.',
    outcome: null,
  },
  {
    id: 'audit-06',
    occurredAt: daysAgo(2),
    actorName: 'Alex Torres',
    action: 'Document uploaded',
    resourceType: 'document',
    resourceName: 'Integration Notes',
    details: 'Added to Projects as Draft 3.',
    outcome: null,
  },
  {
    id: 'audit-07',
    occurredAt: daysAgo(3),
    actorName: 'Marcus Okafor',
    action: 'Document uploaded',
    resourceType: 'document',
    resourceName: 'Cutover Checklist',
    details: 'Added to Projects as Draft 1.',
    outcome: null,
  },
  {
    id: 'audit-08',
    occurredAt: daysAgo(4),
    actorName: 'Marcus Okafor',
    action: 'Document submitted',
    resourceType: 'document',
    resourceName: 'Workplace Standards',
    details: 'Draft 4 was submitted for approval in HR Policies.',
    outcome: 'pending',
  },
  {
    id: 'audit-09',
    occurredAt: daysAgo(5),
    actorName: 'Krishna Patel',
    action: 'Document uploaded',
    resourceType: 'document',
    resourceName: 'Quarterly Outlook',
    details: 'Added to Economics as Draft 1.',
    outcome: null,
  },
  {
    id: 'audit-10',
    occurredAt: daysAgo(6),
    actorName: 'Marcus Okafor',
    action: 'Document submitted',
    resourceType: 'document',
    resourceName: 'Remote Working Guidelines',
    details: 'Draft 2 was submitted for approval in HR Policies.',
    outcome: 'pending',
  },
  {
    id: 'audit-11',
    occurredAt: daysAgo(7),
    actorName: 'Sarah Chen',
    action: 'Collection created',
    resourceType: 'collection',
    resourceName: 'Company Information',
    details: 'Knowledge shelf created for shared organizational reference material.',
    outcome: null,
  },
  {
    id: 'audit-12',
    occurredAt: daysAgo(8),
    actorName: 'Alex Torres',
    action: 'Document uploaded',
    resourceType: 'document',
    resourceName: 'Recruitment Referral Guidance',
    details: 'Added to HR Policies as Draft 1.',
    outcome: null,
  },
  {
    id: 'audit-13',
    occurredAt: daysAgo(9),
    actorName: 'Alex Torres',
    action: 'Document submitted',
    resourceType: 'document',
    resourceName: 'Supplier Onboarding Form',
    details: 'Draft 1 was submitted for approval in Accountancy.',
    outcome: 'pending',
  },
  {
    id: 'audit-14',
    occurredAt: daysAgo(10),
    actorName: 'Sarah Chen',
    action: 'Document rejected',
    resourceType: 'document',
    resourceName: 'Audit Preparation Notes',
    details: 'Draft 3 was not accepted for approval in Accountancy.',
    outcome: 'rejected',
  },
  {
    id: 'audit-15',
    occurredAt: daysAgo(11),
    actorName: 'Priya Raman',
    action: 'User signed in',
    resourceType: 'user',
    resourceName: 'priya.raman@acme.example',
    details: 'Signed in to Acme Organization.',
    outcome: null,
  },
  {
    id: 'audit-16',
    occurredAt: daysAgo(12),
    actorName: 'Alex Torres',
    action: 'User joined organization',
    resourceType: 'organization',
    resourceName: 'Acme Organization',
    details: 'Accepted an invitation and joined as a member.',
    outcome: null,
  },
  {
    id: 'audit-17',
    occurredAt: daysAgo(13),
    actorName: 'Sarah Chen',
    action: 'User signed in',
    resourceType: 'user',
    resourceName: 'sarah.chen@acme.example',
    details: 'Signed in to Acme Organization.',
    outcome: null,
  },
]

const RESOURCE_TYPE_LABELS: Record<AuditResourceType, string> = {
  document: 'Document',
  collection: 'Collection',
  organization: 'Organization',
  user: 'User',
}

export function auditResourceTypeLabel(type: AuditResourceType): string {
  return RESOURCE_TYPE_LABELS[type]
}

/**
 * MOCK FIXTURE — local record only.
 * Newest event first. No network call, no storage, no recording, no mutation.
 */
export async function getAuditEvents(): Promise<GetAuditEventsResult> {
  try {
    await new Promise((resolve) => setTimeout(resolve, 220))
    const events = [...auditEventFixtures].sort(
      (a, b) => Date.parse(b.occurredAt) - Date.parse(a.occurredAt),
    )
    return { kind: 'success', events, generatedAt: new Date().toISOString() }
  } catch {
    return { kind: 'network' }
  }
}