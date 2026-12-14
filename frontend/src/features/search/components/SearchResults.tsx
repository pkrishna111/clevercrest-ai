import {
  searchResourceTypeLabel,
  type SearchResult,
} from '../searchApi'

export interface SearchResultsProps {
  results: readonly SearchResult[]
}

/**
 * Result list rather than a table: hits mix domains and carry prose, so a list
 * reads better than columns. One open surface holds every hit, separated by
 * hairline rules, and the resource type is stated in text on each row.
 */
export function SearchResults({ results }: SearchResultsProps) {
  return (
    <ul className="search-results" aria-label="Search results">
      {results.map((result) => (
        <li key={result.id} className="search-result">
          <div className="search-result-head">
            <p className="eyebrow">{searchResourceTypeLabel(result.resourceType)}</p>
          </div>
          <p className="search-result-name">{result.name}</p>
          <p className="search-result-context">{result.context}</p>
          {result.metadata ? (
            <p className="search-result-metadata">{result.metadata}</p>
          ) : null}
        </li>
      ))}
    </ul>
  )
}