import { useEffect, useState } from 'react'
import { Link, useNavigate, useLocation } from 'react-router-dom'

const NAV_LINKS = [
  { label: 'JOURNEY', href: '/' },
  { label: 'BENEFITS', href: '/about#benefits' },
  { label: 'ABOUT', href: '/about#about' },
  { label: 'GUIDEBOOK', href: '/plan#guidebook' },
]

export default function Header({ solid = false }: { solid?: boolean }) {
  const navigate = useNavigate()
  const location = useLocation()
  const [scrolled, setScrolled] = useState(false)

  useEffect(() => {
    const onScroll = () => setScrolled(window.scrollY > 12)
    onScroll()
    window.addEventListener('scroll', onScroll, { passive: true })
    return () => window.removeEventListener('scroll', onScroll)
  }, [])

  useEffect(() => {
    if (location.hash) {
      requestAnimationFrame(() => {
        document.getElementById(location.hash.slice(1))?.scrollIntoView({ behavior: 'smooth', block: 'start' })
      })
    } else {
      window.scrollTo({ top: 0, behavior: 'smooth' })
    }
  }, [location.pathname, location.hash])

  const useOpaqueHeader = solid || scrolled

  return (
    <header
      className={`fixed top-0 left-0 right-0 z-50 flex h-[72px] items-center justify-between gap-3 px-4 sm:px-10 transition-colors duration-200 print:hidden ${
        useOpaqueHeader ? 'border-b border-white/[0.07]' : ''
      }`}
      style={
        useOpaqueHeader
          ? { background: 'rgba(10,10,11,0.92)', backdropFilter: 'blur(14px)', WebkitBackdropFilter: 'blur(14px)' }
          : undefined
      }
    >
      {/* Brand – left */}
      <button
        onClick={() => navigate('/')}
        className="text-white cursor-pointer bg-transparent border-none shrink-0"
        style={{ fontSize: '17px', fontWeight: 600, letterSpacing: '-0.02em' }}
      >
        <span style={{ fontFamily: '"Dirtyline", sans-serif' }}>Voyaura</span><sup className="text-[10px] ml-0.5 align-super opacity-70">TM</sup>
      </button>

      {/* Nav – flows beside brand on mobile, centered on md+ */}
      <div className="min-w-0 max-w-full md:absolute md:left-1/2 md:-translate-x-1/2">
        <nav
          aria-label="Primary navigation"
          className="liquid-glass rounded-full px-1.5 sm:px-2 py-1 flex items-center gap-0.5 overflow-x-auto"
          style={{ scrollbarWidth: 'none' }}
        >
          {NAV_LINKS.map(({ label, href }) => {
            const isActive =
              href === '/'
                ? location.pathname === '/'
                : location.pathname === href || location.hash === href.split('#')[1]
            return (
              <Link
                key={label}
                to={href}
                className={`whitespace-nowrap px-2.5 sm:px-4 py-1.5 rounded-full transition-all duration-200 cursor-pointer ${
                  isActive
                    ? 'bg-white/10 text-white'
                    : 'text-white/70 hover:text-white hover:bg-white/5'
                }`}
                style={{ fontSize: '11px', fontWeight: 500, letterSpacing: '0.12em' }}
              >
                {label}
              </Link>
            )
          })}
        </nav>
      </div>
    </header>
  )
}
