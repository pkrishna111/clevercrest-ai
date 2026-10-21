import { useMemo, useState } from 'react'
import {
  SEARCH_FILTER_OPTIONS,
  searchDatasetCounts,
  searchFilterLabel,
  searchLocalResources,
  type SearchResourceFilter,
} from './searchApi'
import { SearchResults } from './components/SearchResults'

/**
 * Describes the active query and filter in words, so the current search scope
 * is always stated in text rather than implied by the controls alone.
 */
function describeScope(query: string, filter: SearchResourceFilter): string {
  const hasQuery = query.length > 0
  const hasFilter = filter !== 'all'
  if (hasQuery && hasFilter) return `“${query}” in ${searchFilterLabel(filter)}`
  if (hasQuery) return `“${query}”`
  return searchFilterLabel(filter)
}

export function SearchPage() {
  const [query, setQuery] = useState('')
  const [filter, setFilter] = useState<SearchResourceFilter>('all')

  const trimmedQuery = query.trim()
  const isInitialSearch = trimmedQuery.length === 0 && filter === 'all'

  const results = useMemo(
    () => (isInitialSearch ? [] : searchLocalResources(trimmedQuery, filter)),
    [isInitialSearch, trimmedQuery, filter],
  )

  const counts = useMemo(() => searchDatasetCounts(), [])

  const resultNoun = results.length === 1 ? 'result' : 'results'
  const summary = isInitialSearch
    ? 'Ready to search'
    : `${results.length} ${resultNoun} for ${describeScope(trimmedQuery, filter)}`

  return (
    <section className="search-page" aria-labelledby="search-title">
      <header className="search-header">
        <div className="crest-divider" aria-hidden="true"><span /><span /></div>
        <p className="eyebrow">Overview</p>
        <h1 id="search-title" className="search-title">Search</h1>
        <p className="search-subheading">
          Search across the documents, collections, users, and roles in this
          organization. Matching is case-insensitive and covers the name and
          descriptive text of each record.
        </p>
      </header>

      <form
        className="foundation-card search-controls"
        role="search"
        onSubmit={(event) => event.preventDefault()}
      >
        <div className="search-field">
          <label className="search-label" htmlFor="search-query">Search CleverCrest</label>
          <input
            id="search-query"
            className="search-input"
            type="search"
            value={query}
            onChange={(event) => setQuery(event.target.value)}
            placeholder="Search documents, collections, users, and roles"
            autoComplete="off"
            aria-describedby="search-query-hint"
          />
          <p className="search-hint" id="search-query-hint">
            Results update as you type. Leave this empty to list everything in the
            chosen resource type.
          </p>
        </div>

        <div className="search-field">
          <label className="search-label" htmlFor="search-resource">Resource type</label>
          <select
            id="search-resource"
            className="search-select"
            value={filter}
            onChange={(event) => setFilter(event.target.value as SearchResourceFilter)}
          >
            {SEARCH_FILTER_OPTIONS.map((option) => (
              <option key={option.value} value={option.value}>{option.label}</option>
            ))}
          </select>
          <p className="search-hint">
            Restrict results to one resource type, or search across all of them.
          </p>
        </div>
      </form>

      <p className="eyebrow search-summary">{summary}</p>

      {isInitialSearch && (
        <div className="search-initial">
          <p className="eyebrow">Nothing searched yet</p>
          <p>
            Enter a name or a phrase to search this organization's documents,
            collections, users, and roles. Narrow the search with the resource type
            control when you know what you are looking for.
          </p>
          <p className="search-initial-scope">
            {`${counts.document} documents · ${counts.collection} collections · ${counts.user} users · ${counts.role} roles available to search`}
          </p>
        </div>
      )}

      {!isInitialSearch && results.length > 0 && (
        <SearchResults results={results} />
      )}

      {!isInitialSearch && results.length === 0 && (
        <div className="search-empty">
          <p className="eyebrow">No matches</p>
          <p>
            {`No matching resources were found for ${describeScope(trimmedQuery, filter)}. Check the spelling, or search across all resource types.`}
          </p>
        </div>
      )}

      <p className="search-footnote">
        Search is running in your browser against a small local sample, not a
        CleverCrest index. Results are not produced by retrieval or AI, nothing is
        stored, and the sample does not represent the whole organization.
      </p>
    </section>
  )
}

export default SearchPage