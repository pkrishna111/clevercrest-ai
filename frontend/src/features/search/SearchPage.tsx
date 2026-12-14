import { useEffect, useState } from 'react'
import { SearchInput } from '../../components/ui/SearchInput'
import {
  SEARCH_FILTER_OPTIONS,
  searchFilterLabel,
  searchOrganization,
  type SearchResourceFilter,
  type SearchResult,
} from './searchApi'
import { SearchResults } from './components/SearchResults'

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
  const [results, setResults] = useState<SearchResult[]>([])
  const [loading, setLoading] = useState(false)
  const [hasSearched, setHasSearched] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const trimmedQuery = query.trim()
  const isInitialSearch = trimmedQuery.length === 0 && filter === 'all' && !hasSearched

  useEffect(() => {
    let cancelled = false

    const timer = setTimeout(async () => {
      if (trimmedQuery.length === 0 && filter === 'all') {
        if (!cancelled) {
          setResults([])
          setHasSearched(false)
          setError(null)
          setLoading(false)
        }
        return
      }

      setLoading(true)
      setError(null)

      const res = await searchOrganization(trimmedQuery, filter)
      if (cancelled) return
      setLoading(false)
      setHasSearched(true)
      if (res.kind === 'success') {
        setResults(res.results)
      } else if (res.kind === 'unauthenticated') {
        setError('Please sign in to search organizational resources.')
      } else {
        setError('Unable to perform search. Please check your connection and try again.')
      }
    }, 250)

    return () => {
      cancelled = true
      clearTimeout(timer)
    }
  }, [trimmedQuery, filter])

  const resultNoun = results.length === 1 ? 'result' : 'results'
  const summary = isInitialSearch
    ? 'Ready to search'
    : loading
      ? 'Searching…'
      : `${results.length} ${resultNoun} for ${describeScope(trimmedQuery, filter)}`

  return (
    <section className="search-page" aria-labelledby="search-title">
      <header className="search-header">
        <div className="crest-divider" aria-hidden="true"><span /><span /></div>
        <p className="eyebrow">Overview</p>
        <h1 id="search-title" className="search-title">Search</h1>
        <p className="search-subheading">
          Search across the documents, collections, users, and roles in this
          organization. Matching is case-insensitive and respects your department and collection access boundaries.
        </p>
      </header>

      <form
        className="foundation-card search-controls"
        role="search"
        onSubmit={(event) => event.preventDefault()}
      >
        <div className="search-field">
          <label className="search-label" htmlFor="search-query">Search CleverCrest</label>
          <SearchInput
            id="search-query"
            value={query}
            onChange={(event) => setQuery(event.target.value)}
            onClear={() => setQuery('')}
            placeholder="Search documents, collections, users, and roles"
            autoComplete="off"
            aria-describedby="search-query-hint"
            className="search-input-field"
          />
          <p className="search-hint" id="search-query-hint">
            Results update as you type. Choose a resource type to narrow your results.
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

      {error && (
        <div className="search-empty" role="alert">
          <p className="eyebrow">Search error</p>
          <p>{error}</p>
        </div>
      )}

      {isInitialSearch && !error && (
        <div className="search-initial">
          <p className="eyebrow">Ready to search</p>
          <p>
            Enter a search term or select a resource type filter to browse authorized
            documents, collections, users, and roles in your organization.
          </p>
        </div>
      )}

      {!isInitialSearch && !loading && !error && results.length > 0 && (
        <SearchResults results={results} />
      )}

      {!isInitialSearch && !loading && !error && results.length === 0 && (
        <div className="search-empty">
          <p className="eyebrow">No matches</p>
          <p>
            {`No matching resources were found for ${describeScope(trimmedQuery, filter)}. Check the spelling, or search across all resource types.`}
          </p>
        </div>
      )}

      <p className="search-footnote">
        Search results reflect live, authorized resources across your organization.
      </p>
    </section>
  )
}

export default SearchPage
