export interface StatusChipProps {
  status?: string | null
  label?: string
  ariaLabel?: string
}

function formatStatusLabel(status: string): string {
  return status
    .split('_')
    .map((word) => word.charAt(0).toUpperCase() + word.slice(1))
    .join(' ')
}

export function StatusChip({ status, label, ariaLabel }: StatusChipProps) {
  const variant = status ? ` status-chip-${status}` : ''
  const displayLabel = label ?? (status ? formatStatusLabel(status) : '')
  return (
    <span
      className={`status-chip${variant}`}
      data-status={status ?? undefined}
      aria-label={ariaLabel ?? (displayLabel ? `Status: ${displayLabel}` : undefined)}
    >
      {displayLabel}
    </span>
  )
}
