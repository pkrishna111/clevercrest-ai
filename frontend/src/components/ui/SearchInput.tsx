import { forwardRef } from 'react'
import { Search } from 'lucide-react'
import { Input, type InputProps } from './Input'

export interface SearchInputProps extends Omit<InputProps, 'iconLeft' | 'type'> {
  shortcutHint?: string
}

export const SearchInput = forwardRef<HTMLInputElement, SearchInputProps>(function SearchInput(
  {
    shortcutHint,
    clearable = true,
    placeholder = 'Search…',
    className = '',
    ...props
  },
  ref,
) {
  return (
    <Input
      ref={ref}
      type="search"
      placeholder={placeholder}
      clearable={clearable}
      iconLeft={<Search size={16} className="cc-search-icon" />}
      iconRight={
        shortcutHint ? (
          <kbd className="cc-search-shortcut" aria-hidden="true">
            {shortcutHint}
          </kbd>
        ) : undefined
      }
      className={`cc-search-input ${className}`.trim()}
      {...props}
    />
  )
})
