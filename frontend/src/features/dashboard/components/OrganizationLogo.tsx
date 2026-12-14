import { useState } from 'react'

export interface OrganizationLogoProps {
  name: string
  logoUrl?: string | null
  size?: 'md' | 'lg'
}

function getOrgInitials(name: string): string {
  const words = name.trim().split(/\s+/).filter(Boolean)
  if (words.length >= 2) {
    return (words[0][0] + words[1][0]).toUpperCase()
  }
  return name.trim().slice(0, 2).toUpperCase() || 'CC'
}

function LogoImageInner({ src, name }: { src: string; name: string }) {
  const [failed, setFailed] = useState(false)

  if (failed) {
    return (
      <span className="cc-dash-org-initials" aria-hidden="true">
        {getOrgInitials(name)}
      </span>
    )
  }

  return (
    <img
      src={src}
      alt={`${name} logo`}
      className="cc-dash-org-logo-img"
      onError={() => setFailed(true)}
    />
  )
}

export function OrganizationLogo({ name, logoUrl, size = 'lg' }: OrganizationLogoProps) {
  const trimmedUrl = logoUrl?.trim() || ''

  return (
    <div
      className={`cc-dash-org-logo cc-dash-org-logo-${size}`}
      role="img"
      aria-label={`${name} organization emblem`}
    >
      {trimmedUrl ? (
        <LogoImageInner key={trimmedUrl} src={trimmedUrl} name={name} />
      ) : (
        <span className="cc-dash-org-initials" aria-hidden="true">
          {getOrgInitials(name)}
        </span>
      )}
    </div>
  )
}
