'use client'
import { usePathname } from 'next/navigation'

const links = [
  { href: '/scan', label: 'Scan' },
  { href: '/derivatives', label: 'F&O' },
  { href: '/ipo', label: 'IPO' },
  { href: '/market', label: 'Market' },
  { href: '/investing', label: 'Investing' },
  { href: '/track-record', label: 'Track Record' },
]

// Only show Pricing when paywall is enabled
if (process.env.NEXT_PUBLIC_PAYWALL_ENABLED === 'true') {
  links.push({ href: '/pricing', label: 'Pricing' })
}

export function NavLinks() {
  const pathname = usePathname()
  return (
    <div className="flex gap-1 min-w-0 overflow-x-auto [scrollbar-width:none] [&::-webkit-scrollbar]:hidden">
      {links.map(({ href, label }) => {
        const isActive = href === '/' ? pathname === '/' : pathname.startsWith(href)
        return (
          <a key={href} href={href}
            className={`shrink-0 whitespace-nowrap px-3 py-1.5 rounded-lg text-xs font-medium transition ${
              isActive
                ? 'bg-[var(--surface-light)] text-[var(--text)]'
                : 'text-[var(--text-muted)] hover:text-[var(--text)] hover:bg-[var(--surface-light)]/50'
            }`}>
            {label}
          </a>
        )
      })}
    </div>
  )
}
