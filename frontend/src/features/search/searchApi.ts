/**
 * Search service boundary (frontend only).
 *
 * STATUS
 * ------
 * There is no search backend, no search index, and no search API. Search here is
 * a plain, deterministic, case-insensitive filter over a small local fixture
 * dataset. Nothing is persisted, no request is made, and no result is produced
 * by retrieval, ranking, or AI.
 *
 * Deliberately NOT implemented here (see project implementation boundary):
 * - any search API endpoint, database query, or server-side filtering
 * - PostgreSQL full-text search, Elasticsearch, or OpenSearch
 * - retrieval, embeddings, vector search, or hybrid search (DESIGN.md §33
 *   lists hybrid search as a future extension and says not to build it now)
 * - WebSockets, Server-Sent Events, background polling, or push
 * - search persistence, saved searches, or result history
 * - permission enforcement, organization scoping, or authorization
 *
 * THE DATASET IS LOCAL AND DELIBERATELY SMALL. It is not a production index
 * and does not mirror the whole organization. Names are reused from fixtures
 * that already exist in the application so results read consistently; nothing
 * large is duplicated and no other module's data is imported.
 *
 * Because this is a synchronous local filter, there is no request to be in
 * flight and no network failure to report. The service therefore exposes no
 * loading state and no error result rather than simulating either.
 */

/** The resource domains documented for search. */
export type SearchResourceType = 'document' | 'collection' | 'user' | 'role'

/** `all` is the unrestricted default; the rest narrow to one domain. */
export type SearchResourceFilter = 'all' | SearchResourceType

export interface SearchFilterOption {
  value: SearchResourceFilter
  label: string
}

/** The documented filter set, using the project's established terminology. */
export const SEARCH_FILTER_OPTIONS: readonly SearchFilterOption[] = [
  { value: 'all', label: 'All' },
  { value: 'document', label: 'Documents' },
  { value: 'collection', label: 'Collections' },
  { value: 'user', label: 'Users' },
  { value: 'role', label: 'Roles' },
]

const RESOURCE_TYPE_LABELS: Record<SearchResourceType, string> = {
  document: 'Document',
  collection: 'Collection',
  user: 'User',
  role: 'Role',
}

export function searchResourceTypeLabel(type: SearchResourceType): string {
  return RESOURCE_TYPE_LABELS[type]
}

export function searchFilterLabel(filter: SearchResourceFilter): string {
  return (
    SEARCH_FILTER_OPTIONS.find((option) => option.value === filter)?.label ?? 'All'
  )
}

/**
 * One searchable record. A discriminated union so the fields that are matched
 * are explicit and typed per domain, rather than a loose bag of strings.
 */
type SearchRecord =
  | {
      id: string
      resourceType: 'document'
      name: string
      description: string
      collectionName: string
      version: string
    }
  | {
      id: string
      resourceType: 'collection'
      name: string
      description: string
      stewardGroup: string
    }
  | { id: string; resourceType: 'user'; name: string; email: string }
  | { id: string; resourceType: 'role'; name: string; description: string }

/**
 * A rendered search hit. Carries only what the results list displays.
 */
export interface SearchResult {
  id: string
  resourceType: SearchResourceType
  name: string
  /** Concise supporting information: a description, or an address for a user. */
  context: string
  /** Secondary metadata line, or `null` when the domain has none to show. */
  metadata: string | null
}

/**
 * MOCK FIXTURE — a small local sample, not a production index.
 *
 * Document and collection names, and the people's names and addresses, are
 * reused from fixtures that already exist elsewhere in the application. Role
 * names follow the four system roles the product already defines. Short
 * descriptions are presentation text for this local sample only.
 */
const searchRecords: readonly SearchRecord[] = [
  // Documents — name, description, and collection are searched.
  {
    id: 'search-doc-01',
    resourceType: 'document',
    name: 'Leave Policy',
    description: 'Annual leave, carry-over, and how time away is requested and approved.',
    collectionName: 'HR Policies',
    version: 'Version 2',
  },
  {
    id: 'search-doc-02',
    resourceType: 'document',
    name: 'Code of Conduct',
    description: 'The behaviour expected of everyone, and how concerns are raised.',
    collectionName: 'HR Policies',
    version: 'Version 3',
  },
  {
    id: 'search-doc-03',
    resourceType: 'document',
    name: 'Workplace Standards',
    description: 'Health, safety, and working standards for office and remote teams.',
    collectionName: 'HR Policies',
    version: 'Draft 4',
  },
  {
    id: 'search-doc-04',
    resourceType: 'document',
    name: 'Platform Migration Charter',
    description: 'Scope, phases, and ownership for moving services onto the new platform.',
    collectionName: 'Projects',
    version: 'Version 2',
  },
  {
    id: 'search-doc-05',
    resourceType: 'document',
    name: 'Integration Notes',
    description: 'Working notes on connecting the identity and storage services.',
    collectionName: 'Projects',
    version: 'Draft 3',
  },
  {
    id: 'search-doc-06',
    resourceType: 'document',
    name: 'Access Control Standard',
    description: 'How access to systems and knowledge is requested, granted, and reviewed.',
    collectionName: 'IT Guidelines',
    version: 'Version 4',
  },
  {
    id: 'search-doc-07',
    resourceType: 'document',
    name: 'Information Handling Rules',
    description: 'Classification and handling rules for confidential information.',
    collectionName: 'IT Guidelines',
    version: 'Version 1',
  },
  {
    id: 'search-doc-08',
    resourceType: 'document',
    name: 'Organizational Overview',
    description: 'How the organization is structured and how its parts work together.',
    collectionName: 'Company Information',
    version: 'Version 3',
  },
  {
    id: 'search-doc-09',
    resourceType: 'document',
    name: 'Expense Policy',
    description: 'Claiming, approving, and reimbursing business expenses.',
    collectionName: 'Accountancy',
    version: 'Version 3',
  },
  {
    id: 'search-doc-10',
    resourceType: 'document',
    name: 'Pricing Framework',
    description: 'How prices are set, reviewed, and published across the business.',
    collectionName: 'Economics',
    version: 'Version 2',
  },

  // Collections — name and description are searched.
  {
    id: 'search-collection-01',
    resourceType: 'collection',
    name: 'HR Policies',
    description: 'Approved people policies covering leave, conduct, and progression.',
    stewardGroup: 'People Operations',
  },
  {
    id: 'search-collection-02',
    resourceType: 'collection',
    name: 'Projects',
    description: 'Project charters, specifications, and delivery notes across workstreams.',
    stewardGroup: 'Delivery Office',
  },
  {
    id: 'search-collection-03',
    resourceType: 'collection',
    name: 'IT Guidelines',
    description: 'Internal standards for devices, access, service desk, and information handling.',
    stewardGroup: 'Technology Services',
  },
  {
    id: 'search-collection-04',
    resourceType: 'collection',
    name: 'Accountancy',
    description: 'Financial procedures, expense policy, and reporting guidance.',
    stewardGroup: 'Finance',
  },

  // Users — name and address are searched.
  { id: 'search-user-01', resourceType: 'user', name: 'Sarah Chen', email: 'sarah.chen@acme.example' },
  { id: 'search-user-02', resourceType: 'user', name: 'Marcus Okafor', email: 'marcus.okafor@acme.example' },
  { id: 'search-user-03', resourceType: 'user', name: 'Priya Raman', email: 'priya.raman@acme.example' },
  { id: 'search-user-04', resourceType: 'user', name: 'Alex Torres', email: 'alex.torres@acme.example' },
  { id: 'search-user-05', resourceType: 'user', name: 'Krishna Patel', email: 'krishna.patel@acme.example' },

  // Roles — name and description are searched.
  {
    id: 'search-role-01',
    resourceType: 'role',
    name: 'Owner',
    description: 'Full control of the organization, its members, roles, and knowledge.',
  },
  {
    id: 'search-role-02',
    resourceType: 'role',
    name: 'Admin',
    description: 'Manages organization settings, members, roles, and knowledge settings.',
  },
  {
    id: 'search-role-03',
    resourceType: 'role',
    name: 'Member',
    description: 'Works with organizational knowledge and can view members and roles.',
  },
  {
    id: 'search-role-04',
    resourceType: 'role',
    name: 'Viewer',
    description: 'Read-only access to the organization, its documents, and its collections.',
  },
]

/** How many records the local sample holds per domain, for the initial state. */
export function searchDatasetCounts(): Record<SearchResourceType, number> {
  const counts: Record<SearchResourceType, number> = {
    document: 0,
    collection: 0,
    user: 0,
    role: 0,
  }
  for (const record of searchRecords) counts[record.resourceType] += 1
  return counts
}

/** The searchable text of a record, per domain. Matched case-insensitively. */
function searchableFields(record: SearchRecord): readonly string[] {
  switch (record.resourceType) {
    case 'document':
      return [record.name, record.description, record.collectionName]
    case 'collection':
      return [record.name, record.description]
    case 'user':
      return [record.name, record.email]
    case 'role':
      return [record.name, record.description]
  }
}

function toSearchResult(record: SearchRecord): SearchResult {
  switch (record.resourceType) {
    case 'document':
      return {
        id: record.id,
        resourceType: 'document',
        name: record.name,
        context: record.description,
        metadata: `${record.collectionName} · ${record.version}`,
      }
    case 'collection':
      return {
        id: record.id,
        resourceType: 'collection',
        name: record.name,
        context: record.description,
        metadata: `Steward: ${record.stewardGroup}`,
      }
    case 'user':
      return {
        id: record.id,
        resourceType: 'user',
        name: record.name,
        context: record.email,
        metadata: null,
      }
    case 'role':
      return {
        id: record.id,
        resourceType: 'role',
        name: record.name,
        context: record.description,
        metadata: null,
      }
  }
}

/**
 * Local, deterministic search. Both constraints apply together: the resource
 * filter narrows the domains, and the query narrows the text. An empty query
 * matches every record within the chosen filter. Results keep fixture order,
 * so mixed results stay grouped by domain and the same input always returns the
 * same list.
 */
export function searchLocalResources(
  query: string,
  filter: SearchResourceFilter,
): SearchResult[] {
  const needle = query.trim().toLowerCase()
  const results: SearchResult[] = []

  for (const record of searchRecords) {
    if (filter !== 'all' && record.resourceType !== filter) continue
    if (needle.length > 0) {
      const matches = searchableFields(record).some((field) =>
        field.toLowerCase().includes(needle),
      )
      if (!matches) continue
    }
    results.push(toSearchResult(record))
  }

  return results
}