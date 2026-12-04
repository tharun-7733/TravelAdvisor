import { useLocation, useNavigate, Navigate } from 'react-router-dom'
import { useEffect, useMemo, useState, Children, isValidElement, type ReactNode } from 'react'
import {
  ArrowLeft,
  Copy,
  Check,
  Download,
  Printer,
  Calendar,
  Users,
  Wallet,
  MapPin,
  Compass,
  Sunrise,
  Sun,
  Moon,
  ChevronLeft,
  ChevronRight,
  Plane,
  BedDouble,
  Utensils,
  Ticket,
  Train,
  Receipt,
  CloudSun,
  Droplets,
  Wind as WindIcon,
  Luggage,
  RotateCcw,
  LayoutList,
  Table2,
  AlertCircle,
  ShieldCheck,
  ExternalLink,
  BookOpenCheck,
} from 'lucide-react'
import ReactMarkdown, { type Components } from 'react-markdown'
import Header from '../components/Header'
import {
  extractMarkdownSection,
  normalizeCitations,
  parseBudgetBreakdown,
  parseDestinationSubsections,
  parseHotelRecommendations,
  parseItineraryDays,
  parseTripDates,
  parseWeatherAndPacking,
  type CitationItem,
} from '../utils/guideParser'

interface ResultData {
  final_plan: string
  origin?: string
  destination?: string
  travel_dates?: string
  total_days?: number | null
  total_nights?: number | null
  travelers?: number
  budget?: string
  destination_info?: string
  itinerary?: string
  budget_estimate?: string
  hotel_recommendations?: string
  weather_info?: string
  citations?: CitationItem[]
}

const NAV_ITEMS = [
  { id: 'overview', label: 'Overview' },
  { id: 'itinerary', label: 'Itinerary' },
  { id: 'budget', label: 'Budget' },
  { id: 'stay', label: 'Stay' },
  { id: 'pack', label: 'Weather & Packing' },
  { id: 'sources', label: 'Sources' },
]

function textFromChildren(children: ReactNode): string {
  return Children.toArray(children).map(child => {
    if (typeof child === 'string' || typeof child === 'number') return String(child)
    if (isValidElement<{ children?: ReactNode }>(child)) return textFromChildren(child.props.children)
    return ''
  }).join('')
}

const markdownComponents: Components = {
  h1: ({ children }) => <h1 className="mb-4 mt-2 text-2xl font-semibold tracking-tight sm:text-3xl" style={{ color: '#f2efe8', fontFamily: "'Fraunces', Georgia, serif" }}>{children}</h1>,
  h2: ({ children }) => <h2 className="mb-3 mt-6 border-b pb-2 text-xl font-semibold first:mt-0" style={{ color: '#f2efe8', borderColor: 'rgba(255,255,255,0.08)', fontFamily: "'Fraunces', Georgia, serif" }}>{children}</h2>,
  h3: ({ children }) => <h3 className="mb-2 mt-5 text-base font-semibold first:mt-0" style={{ color: '#f2efe8' }}>{children}</h3>,
  p: ({ children }) => <p className="my-2.5 text-sm leading-7" style={{ color: 'rgba(242,239,232,0.82)' }}>{children}</p>,
  ul: ({ children }) => <ul className="my-3 list-disc space-y-2 pl-5 text-sm leading-6" style={{ color: 'rgba(242,239,232,0.82)' }}>{children}</ul>,
  ol: ({ children }) => <ol className="my-3 list-decimal space-y-2 pl-5 text-sm leading-6" style={{ color: 'rgba(242,239,232,0.82)' }}>{children}</ol>,
  li: ({ children }) => <li className="pl-1">{children}</li>,
  strong: ({ children }) => <strong className="font-semibold" style={{ color: '#f2efe8' }}>{children}</strong>,
  blockquote: ({ children }) => <blockquote className="my-3 border-l-2 pl-4 text-sm" style={{ borderColor: '#ff6a52', color: '#b9b5aa' }}>{children}</blockquote>,
  a: ({ children, href }) => <a href={href} target="_blank" rel="noreferrer" className="underline underline-offset-4" style={{ color: '#ff9a83' }}>{children}</a>,
}

const inlineMarkdownComponents: Components = {
  p: ({ children }) => <span>{children}</span>,
  strong: ({ children }) => <strong className="font-semibold" style={{ color: '#f2efe8' }}>{children}</strong>,
  a: ({ children, href }) => <a href={href} target="_blank" rel="noreferrer" className="underline underline-offset-2" style={{ color: '#ff9a83' }}>{children}</a>,
}

type MarkdownChunk = { type: 'text'; value: string } | { type: 'table'; rows: string[][] }

function splitMarkdownTables(markdown: string): MarkdownChunk[] {
  const lines = markdown.split('\n')
  const chunks: MarkdownChunk[] = []
  let textLines: string[] = []
  const flushText = () => {
    const value = textLines.join('\n').trim()
    if (value) chunks.push({ type: 'text', value })
    textLines = []
  }
  const parseCells = (line: string) => line.trim().replace(/^\|/, '').replace(/\|$/, '').split('|').map(cell => cell.trim().replace(/\\\|/g, '|').replace(/<br\s*\/?>/gi, ' · '))
  const isSeparator = (line: string) => /^\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)+\|?$/.test(line.trim())

  for (let i = 0; i < lines.length;) {
    if (lines[i].includes('|') && isSeparator(lines[i + 1] ?? '')) {
      flushText()
      const rows = [parseCells(lines[i])]
      i += 2
      while (i < lines.length && lines[i].includes('|') && lines[i].trim() !== '') rows.push(parseCells(lines[i++]))
      chunks.push({ type: 'table', rows })
    } else {
      textLines.push(lines[i++])
    }
  }
  flushText()
  return chunks
}

function StructuredMarkdown({ content }: { content: string }) {
  const chunks = splitMarkdownTables(content)
  return (
    <div>
      {chunks.map((chunk, index) => chunk.type === 'text' ? (
        <ReactMarkdown key={index} components={markdownComponents}>{chunk.value}</ReactMarkdown>
      ) : (
        <div key={index} className="my-4 overflow-x-auto rounded-xl border" style={{ borderColor: 'rgba(255,255,255,0.09)' }}>
          <table className="w-full min-w-[540px] border-collapse text-left">
            <thead style={{ background: '#1a1a1d' }}>
              <tr>
                {chunk.rows[0].map((cell, cellIndex) => (
                  <th key={cellIndex} className="px-4 py-3 text-[10px] font-semibold uppercase tracking-[0.1em] align-top" style={{ color: '#c3beb2', borderBottom: '1px solid rgba(255,255,255,0.09)' }}>
                    {cell}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {chunk.rows.slice(1).map((row, rowIndex) => (
                <tr key={rowIndex} style={{ background: rowIndex % 2 ? 'transparent' : 'rgba(255,255,255,0.02)' }}>
                  {chunk.rows[0].map((_, cellIndex) => (
                    <td key={cellIndex} className="px-4 py-3 text-sm leading-relaxed align-top" style={{ minWidth: '130px', color: 'rgba(242,239,232,0.82)', borderBottom: '1px solid rgba(255,255,255,0.06)' }}>
                      <ReactMarkdown components={inlineMarkdownComponents}>{row[cellIndex] || '—'}</ReactMarkdown>
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ))}
    </div>
  )
}

function budgetIconForCategory(category: string) {
  const lower = category.toLowerCase()
  if (/flight|airfare|air/.test(lower)) return { Icon: Plane, color: '#8fa8ff' }
  if (/lodg|hotel|stay|accom/.test(lower)) return { Icon: BedDouble, color: '#ff9a83' }
  if (/food|dining|meal|eat/.test(lower)) return { Icon: Utensils, color: '#e0b25a' }
  if (/activit|sight|tour|ticket/.test(lower)) return { Icon: Ticket, color: '#58c79a' }
  if (/transport|transit|train|local/.test(lower)) return { Icon: Train, color: '#6fc3df' }
  return { Icon: Receipt, color: '#c3beb2' }
}

const SECTION_LABELS: Record<string, string> = {
  overview: 'Overview',
  itinerary: 'Itinerary',
  budget: 'Budget',
  stay: 'Where to Stay',
  weather: 'Weather',
}

function SectionCitationsBar({
  citations,
  onJumpToCitation,
}: {
  citations: CitationItem[]
  onJumpToCitation: (index: number) => void
}) {
  if (citations.length === 0) return null
  return (
    <div className="mt-4 flex flex-wrap items-center gap-2 border-t pt-3.5" style={{ borderColor: 'rgba(255,255,255,0.07)' }}>
      <span className="inline-flex items-center gap-1 text-[10px] font-semibold uppercase tracking-[0.12em]" style={{ color: '#9d998d' }}>
        <ShieldCheck className="h-3.5 w-3.5" style={{ color: '#58c79a' }} /> Sources:
      </span>
      {citations.map((cit, idx) => {
        const num = cit.index ?? idx + 1
        return (
          <div
            key={`${cit.provider}-${num}`}
            className="inline-flex items-center gap-1 rounded-full border pl-2.5 pr-1.5 py-1 text-[11px]"
            style={{ borderColor: 'rgba(88,199,154,0.25)', background: 'rgba(88,199,154,0.06)', color: '#d7f3e6' }}
          >
            <button
              type="button"
              onClick={() => onJumpToCitation(num)}
              className="rounded px-0.5 font-semibold hover:underline focus-visible:outline focus-visible:outline-2 focus-visible:outline-[#58c79a]"
              style={{ color: '#58c79a' }}
              title={cit.detail ? `${cit.title} — ${cit.detail}` : cit.title}
              aria-label={`Jump to citation [${num}]: ${cit.provider} — ${cit.title}`}
            >
              [{num}] {cit.provider}
            </button>
            {cit.url && (
              <a
                href={cit.url}
                target="_blank"
                rel="noreferrer"
                aria-label={`Open ${cit.provider} source for ${cit.title} in new tab`}
                title={`Open external source: ${cit.url}`}
                className="inline-flex items-center justify-center rounded p-1 opacity-80 transition-opacity hover:bg-white/10 hover:opacity-100 focus-visible:outline focus-visible:outline-2 focus-visible:outline-[#58c79a]"
                style={{ color: '#9ee5c6' }}
              >
                <ExternalLink className="h-3 w-3" />
              </a>
            )}
          </div>
        )
      })}
    </div>
  )
}

export default function ResultPage() {
  const location = useLocation()
  const navigate = useNavigate()
  const data = location.state as ResultData | null
  const [activeSection, setActiveSection] = useState('overview')
  const [copied, setCopied] = useState(false)
  const [selectedDayIndex, setSelectedDayIndex] = useState(0)
  const [itineraryView, setItineraryView] = useState<'explorer' | 'table'>('explorer')
  const [checkedPack, setCheckedPack] = useState<Record<number, boolean>>({})
  const [sourceFilter, setSourceFilter] = useState<string>('all')
  const [highlightedCitation, setHighlightedCitation] = useState<number | null>(null)
  const [expandedExcerpts, setExpandedExcerpts] = useState<Record<number, boolean>>({})

  const md = data?.final_plan ?? ''
  const origin = data?.origin?.trim() || ''
  const destination = data?.destination || md.match(/^#\s+(.+)$/m)?.[1]?.replace(/[*_`—].*$/, '').trim() || 'Your travel guide'

  const destinationRaw = useMemo(
    () => data?.destination_info?.trim() || extractMarkdownSection(md, /destination overview|practical details/i),
    [data?.destination_info, md],
  )
  const itineraryRaw = useMemo(
    () => data?.itinerary?.trim() || extractMarkdownSection(md, /day-by-day|itinerary/i),
    [data?.itinerary, md],
  )
  const budgetRaw = useMemo(
    () => data?.budget_estimate?.trim() || extractMarkdownSection(md, /budget/i),
    [data?.budget_estimate, md],
  )
  const staysRaw = useMemo(
    () => data?.hotel_recommendations?.trim() || extractMarkdownSection(md, /where to stay|hotel|accommodation/i),
    [data?.hotel_recommendations, md],
  )
  const weatherRaw = useMemo(
    () => data?.weather_info?.trim() || extractMarkdownSection(md, /weather|packing/i),
    [data?.weather_info, md],
  )

  const initialDateSummary = useMemo(
    () => parseTripDates(data?.travel_dates, data?.total_days, data?.total_nights),
    [data?.travel_dates, data?.total_days, data?.total_nights],
  )

  const parsedItinerary = useMemo(
    () => parseItineraryDays(itineraryRaw, initialDateSummary.calendarDates),
    [itineraryRaw, initialDateSummary.calendarDates],
  )

  const tripDates = useMemo(
    () => parseTripDates(data?.travel_dates, data?.total_days, data?.total_nights, parsedItinerary.days.length),
    [data?.travel_dates, data?.total_days, data?.total_nights, parsedItinerary.days.length],
  )

  const destinationSubsections = useMemo(() => {
    const subs = parseDestinationSubsections(destinationRaw)
    const order: Record<string, number> = { overview: 0, essentials: 1, other: 2 }
    return [...subs].sort((a, b) => (order[a.id] ?? 2) - (order[b.id] ?? 2))
  }, [destinationRaw])

  const parsedBudget = useMemo(() => parseBudgetBreakdown(budgetRaw), [budgetRaw])
  const parsedStays = useMemo(() => parseHotelRecommendations(staysRaw), [staysRaw])
  const parsedWeather = useMemo(() => parseWeatherAndPacking(weatherRaw), [weatherRaw])
  const citations = useMemo(() => normalizeCitations(data?.citations, md), [data?.citations, md])

  const citationsBySection = useMemo(() => {
    const grouped: Record<string, CitationItem[]> = {
      overview: [],
      itinerary: [],
      budget: [],
      stay: [],
      weather: [],
    }
    for (const cit of citations) {
      const bucket = grouped[cit.section] ? cit.section : 'overview'
      grouped[bucket].push(cit)
    }
    return grouped
  }, [citations])

  useEffect(() => {
    setCheckedPack({})
    setSelectedDayIndex(0)
  }, [md])

  useEffect(() => {
    const observer = new IntersectionObserver(entries => {
      entries.forEach(entry => {
        if (entry.isIntersecting) setActiveSection(entry.target.id)
      })
    }, { rootMargin: '-25% 0px -65% 0px' })
    NAV_ITEMS.forEach(({ id }) => {
      const element = document.getElementById(id)
      if (element) observer.observe(element)
    })
    return () => observer.disconnect()
  }, [md])

  if (!data?.final_plan) return <Navigate to="/plan" replace />

  const travelersCount = data.travelers || 1
  const budgetLabel = data.budget ? data.budget.replace(/-/g, ' ') : 'Mid-range'
  const uniqueBaseCities = Array.from(
    new Set(
      parsedItinerary.days
        .map(d => d.baseCity)
        .filter(c => c && c !== '—'),
    ),
  )

  const durationText = tripDates.totalDays !== null
    ? `${tripDates.totalDays} day${tripDates.totalDays === 1 ? '' : 's'}${tripDates.totalNights !== null ? ` · ${tripDates.totalNights} night${tripDates.totalNights === 1 ? '' : 's'}` : ''}`
    : null

  const dayCountMismatch =
    tripDates.totalDays !== null &&
    parsedItinerary.days.length > 0 &&
    parsedItinerary.days.length !== tripDates.totalDays

  const togglePackItem = (index: number) => {
    setCheckedPack(prev => ({ ...prev, [index]: !prev[index] }))
  }

  const resetPackItems = () => {
    setCheckedPack({})
  }

  const packedCount = parsedWeather.packingItems.filter((_, idx) => !!checkedPack[idx]).length
  const packProgress = parsedWeather.packingItems.length
    ? Math.round((packedCount / parsedWeather.packingItems.length) * 100)
    : 0

  const scrollToSection = (event: React.MouseEvent<HTMLAnchorElement>, id: string) => {
    event.preventDefault()
    const target = document.getElementById(id)
    if (!target) return
    setActiveSection(id)
    const top = target.getBoundingClientRect().top + window.scrollY - 24
    window.scrollTo({ top: Math.max(0, top), behavior: 'smooth' })
  }

  const jumpToCitation = (index: number) => {
    setSourceFilter('all')
    setHighlightedCitation(index)
    window.setTimeout(() => {
      const target = document.getElementById(`source-${index}`) || document.getElementById('sources')
      if (!target) return
      setActiveSection('sources')
      const top = target.getBoundingClientRect().top + window.scrollY - 24
      window.scrollTo({ top: Math.max(0, top), behavior: 'smooth' })
      target.focus({ preventScroll: true })
    }, 30)
    window.setTimeout(() => {
      setHighlightedCitation(prev => (prev === index ? null : prev))
    }, 2600)
  }

  const handleCopy = () => {
    navigator.clipboard.writeText(md).then(() => {
      setCopied(true)
      window.setTimeout(() => setCopied(false), 1800)
    })
  }

  const handleDownload = () => {
    const slug = destination.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '') || 'travel-guide'
    const blob = new Blob([md], { type: 'text/markdown;charset=utf-8' })
    const url = URL.createObjectURL(blob)
    const link = document.createElement('a')
    link.href = url
    link.download = `voyaura-${slug}.md`
    link.click()
    URL.revokeObjectURL(url)
  }

  const activeDay = parsedItinerary.days[Math.min(selectedDayIndex, Math.max(0, parsedItinerary.days.length - 1))]
  const overviewSub = destinationSubsections.find(s => s.id === 'overview')

  // Suppress unused import warning on textFromChildren if needed by keeping JSX tidy
  void textFromChildren

  return (
    <div className="min-h-screen" style={{ background: '#0a0a0b', color: '#f2efe8', fontFamily: "'Inter', system-ui, sans-serif" }}>
      <Header solid />
      <div className="relative z-40 border-b print:hidden" style={{ background: 'rgba(10,10,11,0.92)', borderColor: 'rgba(255,255,255,0.07)' }}>
        <nav aria-label="Guide sections" className="mx-auto flex h-12 max-w-5xl items-center gap-1 overflow-x-auto px-4" style={{ scrollbarWidth: 'none' }}>
          {NAV_ITEMS.map(({ id, label }) => (
            <a
              key={id}
              href={`#${id}`}
              onClick={event => scrollToSection(event, id)}
              aria-current={activeSection === id ? 'location' : undefined}
              className="whitespace-nowrap rounded-full px-3.5 py-1.5 text-xs font-medium transition-colors"
              style={{
                color: activeSection === id ? '#ff9a83' : '#9d998d',
                background: activeSection === id ? 'rgba(255,106,82,0.12)' : 'transparent',
              }}
            >
              {label}
            </a>
          ))}
        </nav>
      </div>

      <main className="mx-auto w-full max-w-5xl px-4 pb-20 pt-8 sm:px-6">
        {/* Top utility actions */}
        <div className="mb-8 flex flex-wrap items-center justify-between gap-3 print:hidden">
          <button
            onClick={() => navigate('/plan')}
            className="flex items-center gap-2 text-xs font-medium transition-colors hover:opacity-80"
            style={{ color: '#aaa69b' }}
          >
            <ArrowLeft className="h-3.5 w-3.5" /> Plan another trip
          </button>

          <div className="flex flex-wrap items-center gap-2">
            <button
              onClick={() => window.print()}
              className="flex items-center gap-1.5 rounded-full border px-3.5 py-2 text-xs font-medium transition-colors hover:bg-white/[0.08]"
              style={{ borderColor: 'rgba(255,255,255,0.12)', background: 'rgba(255,255,255,0.04)', color: '#dedacf' }}
            >
              <Printer className="h-3.5 w-3.5" /> Print / PDF
            </button>
            <button
              onClick={handleDownload}
              className="flex items-center gap-1.5 rounded-full border px-3.5 py-2 text-xs font-medium transition-colors hover:bg-white/[0.08]"
              style={{ borderColor: 'rgba(255,255,255,0.12)', background: 'rgba(255,255,255,0.04)', color: '#dedacf' }}
            >
              <Download className="h-3.5 w-3.5" /> Export .md
            </button>
            <button
              onClick={handleCopy}
              className="flex items-center gap-1.5 rounded-full border px-4 py-2 text-xs font-medium transition-colors hover:bg-white/[0.08]"
              style={{ borderColor: 'rgba(255,255,255,0.14)', background: 'rgba(255,255,255,0.06)', color: '#f2efe8' }}
            >
              {copied ? <Check className="h-3.5 w-3.5" style={{ color: '#58c79a' }} /> : <Copy className="h-3.5 w-3.5" />}
              {copied ? 'Copied' : 'Copy guide'}
            </button>
          </div>
        </div>

        {/* HERO & TRIP SNAPSHOT */}
        <header id="overview" className="mb-10 scroll-mt-6">
          <p className="mb-3 text-[10px] font-semibold uppercase tracking-[0.18em]" style={{ color: '#ff9a83' }}>
            {origin ? `Personalized journey · ${origin} → ${destination}` : 'Personalized travel dossier'}
          </p>
          <h1 className="mb-5 text-4xl font-semibold leading-tight sm:text-6xl" style={{ fontFamily: "'Fraunces', Georgia, serif", color: '#f2efe8' }}>
            {origin ? `${origin} → ${destination}` : destination}
          </h1>

          {/* Meaningful Metadata Chips */}
          <div className="mb-7 flex flex-wrap gap-2">
            <span className="inline-flex items-center gap-1.5 rounded-full border px-3.5 py-1.5 text-xs" style={{ borderColor: 'rgba(255,255,255,0.12)', background: 'rgba(255,255,255,0.04)', color: '#f2efe8' }}>
              <Calendar className="h-3.5 w-3.5" style={{ color: '#ff9a83' }} />
              {tripDates.formattedRange}
            </span>
            {durationText && (
              <span className="inline-flex items-center gap-1.5 rounded-full border px-3.5 py-1.5 text-xs font-medium" style={{ borderColor: 'rgba(255,106,82,0.35)', background: 'rgba(255,106,82,0.12)', color: '#ffb3a1' }}>
                {durationText}
              </span>
            )}
            <span className="inline-flex items-center gap-1.5 rounded-full border px-3.5 py-1.5 text-xs" style={{ borderColor: 'rgba(255,255,255,0.12)', background: 'rgba(255,255,255,0.04)', color: '#dedacf' }}>
              <Users className="h-3.5 w-3.5" style={{ color: '#8fa8ff' }} />
              {travelersCount} traveler{travelersCount === 1 ? '' : 's'}
            </span>
            <span className="inline-flex items-center gap-1.5 rounded-full border px-3.5 py-1.5 text-xs capitalize" style={{ borderColor: 'rgba(255,255,255,0.12)', background: 'rgba(255,255,255,0.04)', color: '#dedacf' }}>
              <Wallet className="h-3.5 w-3.5" style={{ color: '#e0b25a' }} />
              {budgetLabel} style
            </span>
            {citations.length > 0 && (
              <a
                href="#sources"
                onClick={event => scrollToSection(event, 'sources')}
                className="inline-flex items-center gap-1.5 rounded-full border px-3.5 py-1.5 text-xs font-medium transition-colors hover:bg-emerald-500/15"
                style={{ borderColor: 'rgba(88,199,154,0.35)', background: 'rgba(88,199,154,0.08)', color: '#9ee5c6' }}
              >
                <ShieldCheck className="h-3.5 w-3.5" style={{ color: '#58c79a' }} />
                {citations.length} verified data source{citations.length === 1 ? '' : 's'}
              </a>
            )}
          </div>

          {/* 4-Card Snapshot Grid */}
          <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
            <div className="rounded-2xl border p-4" style={{ borderColor: 'rgba(255,255,255,0.08)', background: '#121215' }}>
              <div className="mb-1 flex items-center gap-1.5 text-[11px] uppercase tracking-[0.1em]" style={{ color: '#9d998d' }}>
                <Calendar className="h-3.5 w-3.5" style={{ color: '#ff9a83' }} /> Duration
              </div>
              <div className="text-lg font-semibold" style={{ color: '#f2efe8', fontFamily: "'Fraunces', Georgia, serif" }}>
                {tripDates.totalDays !== null ? `${tripDates.totalDays} Day${tripDates.totalDays === 1 ? '' : 's'}` : 'Flexible'}
              </div>
              <div className="text-xs" style={{ color: '#9d998d' }}>
                {tripDates.totalNights !== null ? `${tripDates.totalNights} night${tripDates.totalNights === 1 ? '' : 's'}` : tripDates.formattedRange}
              </div>
            </div>

            <div className="rounded-2xl border p-4" style={{ borderColor: 'rgba(255,255,255,0.08)', background: '#121215' }}>
              <div className="mb-1 flex items-center gap-1.5 text-[11px] uppercase tracking-[0.1em]" style={{ color: '#9d998d' }}>
                <MapPin className="h-3.5 w-3.5" style={{ color: '#58c79a' }} /> Route Base
              </div>
              <div className="truncate text-lg font-semibold" style={{ color: '#f2efe8', fontFamily: "'Fraunces', Georgia, serif" }}>
                {uniqueBaseCities.length > 0 ? `${uniqueBaseCities.length} Base${uniqueBaseCities.length === 1 ? '' : 's'}` : destination}
              </div>
              <div className="truncate text-xs" style={{ color: '#9d998d' }}>
                {uniqueBaseCities.length > 0 ? uniqueBaseCities.slice(0, 3).join(' · ') : 'Curated exploration'}
              </div>
            </div>

            <div className="rounded-2xl border p-4" style={{ borderColor: 'rgba(255,255,255,0.08)', background: '#121215' }}>
              <div className="mb-1 flex items-center gap-1.5 text-[11px] uppercase tracking-[0.1em]" style={{ color: '#9d998d' }}>
                <Wallet className="h-3.5 w-3.5" style={{ color: '#e0b25a' }} /> Estimated Total
              </div>
              <div className="truncate text-lg font-semibold" style={{ color: '#f2efe8', fontFamily: "'Fraunces', Georgia, serif" }}>
                {parsedBudget.totalRow?.estimatedCost || `${budgetLabel}`}
              </div>
              <div className="truncate text-xs capitalize" style={{ color: '#9d998d' }}>
                {travelersCount} traveler{travelersCount === 1 ? '' : 's'} · {budgetLabel}
              </div>
            </div>

            <div className="rounded-2xl border p-4" style={{ borderColor: 'rgba(255,255,255,0.08)', background: '#121215' }}>
              <div className="mb-1 flex items-center gap-1.5 text-[11px] uppercase tracking-[0.1em]" style={{ color: '#9d998d' }}>
                <CloudSun className="h-3.5 w-3.5" style={{ color: '#6fc3df' }} /> Weather Data
              </div>
              <div className="text-lg font-semibold" style={{ color: '#f2efe8', fontFamily: "'Fraunces', Georgia, serif" }}>
                {parsedWeather.isHistorical ? 'Historical' : 'Live Forecast'}
              </div>
              <div className="text-xs" style={{ color: '#9d998d' }}>
                {parsedWeather.packingItems.length > 0 ? `${parsedWeather.packingItems.length} packing items` : 'Seasonal guidance'}
              </div>
            </div>
          </div>

          {/* Quick-look overview card right in the Hero */}
          {overviewSub && (
            <div className="mt-5 rounded-2xl border p-5 sm:p-6" style={{ borderColor: 'rgba(255,255,255,0.08)', background: '#101012' }}>
              <div className="mb-2 flex items-center gap-2 text-xs font-semibold uppercase tracking-[0.12em]" style={{ color: '#e0b25a' }}>
                <Compass className="h-4 w-4" /> {overviewSub.title}
              </div>
              <StructuredMarkdown content={overviewSub.content} />
              <SectionCitationsBar citations={citationsBySection.overview} onJumpToCitation={jumpToCitation} />
            </div>
          )}
        </header>

        <div className="space-y-10">          
          {/* ITINERARY */}
          <section id="itinerary" className="scroll-mt-6">
            <div className="mb-4 flex flex-wrap items-end justify-between gap-4">
              <div>
                <p className="text-[10px] font-semibold uppercase tracking-[0.16em]" style={{ color: '#ff9a83' }}>
                  {durationText ? `${durationText} · ${tripDates.formattedRange}` : 'Daily schedule'}
                </p>
                <h2 className="text-2xl font-semibold sm:text-3xl" style={{ fontFamily: "'Fraunces', Georgia, serif", color: '#f2efe8' }}>
                  Day-by-day itinerary
                </h2>
              </div>

              {parsedItinerary.days.length > 0 && (
                <div className="inline-flex rounded-full border p-1 print:hidden" style={{ borderColor: 'rgba(255,255,255,0.1)', background: '#141417' }}>
                  <button
                    onClick={() => setItineraryView('explorer')}
                    className="inline-flex items-center gap-1.5 rounded-full px-3 py-1.5 text-xs font-medium transition-colors"
                    style={{
                      background: itineraryView === 'explorer' ? 'rgba(255,106,82,0.16)' : 'transparent',
                      color: itineraryView === 'explorer' ? '#ff9a83' : '#9d998d',
                    }}
                  >
                    <LayoutList className="h-3.5 w-3.5" /> Day Explorer
                  </button>
                  <button
                    onClick={() => setItineraryView('table')}
                    className="inline-flex items-center gap-1.5 rounded-full px-3 py-1.5 text-xs font-medium transition-colors"
                    style={{
                      background: itineraryView === 'table' ? 'rgba(255,106,82,0.16)' : 'transparent',
                      color: itineraryView === 'table' ? '#ff9a83' : '#9d998d',
                    }}
                  >
                    <Table2 className="h-3.5 w-3.5" /> Full Table
                  </button>
                </div>
              )}
            </div>

            {dayCountMismatch && (
              <div className="mb-4 flex items-center gap-2.5 rounded-xl border px-4 py-3 text-xs" style={{ borderColor: 'rgba(224,178,90,0.35)', background: 'rgba(224,178,90,0.08)', color: '#f3d38b' }}>
                <AlertCircle className="h-4 w-4 shrink-0" />
                <span>
                  Your selected dates span <strong>{tripDates.totalDays} days</strong> ({tripDates.formattedRange}), while the generated schedule contains <strong>{parsedItinerary.days.length} day entries</strong>.
                </span>
              </div>
            )}

            {parsedItinerary.days.length > 0 ? (
              itineraryView === 'explorer' && activeDay ? (
                <div className="rounded-2xl border p-5 sm:p-7" style={{ borderColor: 'rgba(255,255,255,0.08)', background: '#101012' }}>
                  {/* Day selector strip */}
                  <div className="mb-6 flex gap-2 overflow-x-auto pb-2" role="tablist" aria-label="Trip days">
                    {parsedItinerary.days.map((day, idx) => {
                      const selected = idx === selectedDayIndex
                      return (
                        <button
                          key={day.dayNumber}
                          role="tab"
                          aria-selected={selected}
                          onClick={() => setSelectedDayIndex(idx)}
                          className="min-w-[126px] shrink-0 rounded-xl border px-3.5 py-2.5 text-left transition-all"
                          style={{
                            borderColor: selected ? '#ff6a52' : 'rgba(255,255,255,0.09)',
                            background: selected ? 'rgba(255,106,82,0.12)' : '#16161a',
                          }}
                        >
                          <div className="flex items-center justify-between gap-2 text-[11px]" style={{ color: selected ? '#ffb3a1' : '#9d998d' }}>
                            <span className="font-semibold">Day {day.dayNumber}</span>
                            {day.shortDateLabel && <span>{day.shortDateLabel}</span>}
                          </div>
                          <div className="mt-1 truncate text-xs font-medium" style={{ color: '#f2efe8' }}>
                            {day.baseCity}
                          </div>
                        </button>
                      )
                    })}
                  </div>

                  {/* Active Day Header */}
                  <div className="mb-5 flex flex-wrap items-center justify-between gap-3 border-b pb-4" style={{ borderColor: 'rgba(255,255,255,0.08)' }}>
                    <div>
                      <div className="text-xs font-medium" style={{ color: '#ff9a83' }}>
                        Day {activeDay.dayNumber} of {parsedItinerary.days.length}
                        {activeDay.dateLabel ? ` · ${activeDay.dateLabel}` : ''}
                      </div>
                      <h3 className="mt-0.5 text-xl font-semibold" style={{ fontFamily: "'Fraunces', Georgia, serif", color: '#f2efe8' }}>
                        {activeDay.baseCity}
                      </h3>
                    </div>
                    <div className="flex items-center gap-2">
                      <button
                        onClick={() => setSelectedDayIndex(i => Math.max(0, i - 1))}
                        disabled={selectedDayIndex === 0}
                        aria-label="Previous day"
                        className="flex h-8 w-8 items-center justify-center rounded-full border transition-colors disabled:opacity-35"
                        style={{ borderColor: 'rgba(255,255,255,0.12)', background: '#16161a' }}
                      >
                        <ChevronLeft className="h-4 w-4" />
                      </button>
                      <button
                        onClick={() => setSelectedDayIndex(i => Math.min(parsedItinerary.days.length - 1, i + 1))}
                        disabled={selectedDayIndex >= parsedItinerary.days.length - 1}
                        aria-label="Next day"
                        className="flex h-8 w-8 items-center justify-center rounded-full border transition-colors disabled:opacity-35"
                        style={{ borderColor: 'rgba(255,255,255,0.12)', background: '#16161a' }}
                      >
                        <ChevronRight className="h-4 w-4" />
                      </button>
                    </div>
                  </div>

                  {/* Morning / Afternoon / Evening Timeline */}
                  <div className="relative space-y-4 pl-6 before:absolute before:bottom-3 before:left-[7px] before:top-3 before:w-[2px] before:bg-white/10">
                    {[
                      { label: 'Morning', content: activeDay.morning, Icon: Sunrise, color: '#e0b25a' },
                      { label: 'Afternoon', content: activeDay.afternoon, Icon: Sun, color: '#ff9a83' },
                      { label: 'Evening', content: activeDay.evening, Icon: Moon, color: '#8fa8ff' },
                    ].map(({ label, content, Icon, color }) => (
                      <div key={label} className="relative rounded-xl border p-4" style={{ borderColor: 'rgba(255,255,255,0.07)', background: '#151518' }}>
                        <span
                          className="absolute -left-[24px] top-5 h-3 w-3 rounded-full border-2"
                          style={{ background: color, borderColor: '#101012' }}
                        />
                        <div className="mb-1.5 flex items-center gap-2 text-xs font-semibold uppercase tracking-[0.1em]" style={{ color }}>
                          <Icon className="h-3.5 w-3.5" /> {label}
                        </div>
                        <div className="text-sm leading-relaxed" style={{ color: 'rgba(242,239,232,0.85)' }}>
                          <ReactMarkdown components={inlineMarkdownComponents}>{content}</ReactMarkdown>
                        </div>
                      </div>
                    ))}
                  </div>
                </div>
              ) : (
                <div className="overflow-x-auto rounded-2xl border" style={{ borderColor: 'rgba(255,255,255,0.09)', background: '#101012' }}>
                  <table className="w-full min-w-[680px] border-collapse text-left">
                    <thead style={{ background: '#18181b' }}>
                      <tr>
                        {['Day', 'Base city', 'Morning', 'Afternoon', 'Evening'].map(col => (
                          <th key={col} className="px-4 py-3.5 text-[10px] font-semibold uppercase tracking-[0.1em]" style={{ color: '#c3beb2', borderBottom: '1px solid rgba(255,255,255,0.09)' }}>
                            {col}
                          </th>
                        ))}
                      </tr>
                    </thead>
                    <tbody>
                      {parsedItinerary.days.map((day, rowIndex) => (
                        <tr key={day.dayNumber} style={{ background: rowIndex % 2 ? 'transparent' : 'rgba(255,255,255,0.02)' }}>
                          <td className="whitespace-nowrap px-4 py-3.5 align-top text-sm font-medium" style={{ color: '#ff9a83', borderBottom: '1px solid rgba(255,255,255,0.06)' }}>
                            <div>Day {day.dayNumber}</div>
                            {day.dateLabel && <div className="text-[11px] font-normal" style={{ color: '#9d998d' }}>{day.dateLabel}</div>}
                          </td>
                          <td className="px-4 py-3.5 align-top text-sm font-medium" style={{ color: '#f2efe8', borderBottom: '1px solid rgba(255,255,255,0.06)' }}>
                            {day.baseCity}
                          </td>
                          {[day.morning, day.afternoon, day.evening].map((slot, sIdx) => (
                            <td key={sIdx} className="px-4 py-3.5 align-top text-sm leading-relaxed" style={{ minWidth: '170px', color: 'rgba(242,239,232,0.82)', borderBottom: '1px solid rgba(255,255,255,0.06)' }}>
                              <ReactMarkdown components={inlineMarkdownComponents}>{slot}</ReactMarkdown>
                            </td>
                          ))}
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )
            ) : (
              <div className="rounded-2xl border p-5 sm:p-7" style={{ borderColor: 'rgba(255,255,255,0.08)', background: '#101012' }}>
                <StructuredMarkdown content={itineraryRaw || 'An itinerary was not available.'} />
              </div>
            )}

            {parsedItinerary.extraNotes && parsedItinerary.days.length > 0 && (
              <div className="mt-3 rounded-xl border px-4 py-3 text-xs" style={{ borderColor: 'rgba(255,255,255,0.07)', background: '#121215', color: '#b9b5aa' }}>
                <StructuredMarkdown content={parsedItinerary.extraNotes} />
              </div>
            )}
            <SectionCitationsBar citations={citationsBySection.itinerary} onJumpToCitation={jumpToCitation} />
          </section>

          {/* BUDGET */}
          <section id="budget" className="scroll-mt-6">
            <div className="mb-4">
              <p className="text-[10px] font-semibold uppercase tracking-[0.16em]" style={{ color: '#e0b25a' }}>
                Financial plan · {budgetLabel}
              </p>
              <h2 className="text-2xl font-semibold sm:text-3xl" style={{ fontFamily: "'Fraunces', Georgia, serif", color: '#f2efe8' }}>
                Budget breakdown
              </h2>
            </div>

            {parsedBudget.rows.length > 0 ? (
              <div className="rounded-2xl border p-5 sm:p-7" style={{ borderColor: 'rgba(255,255,255,0.08)', background: '#101012' }}>
                {parsedBudget.totalRow && (
                  <div className="mb-6 flex flex-wrap items-center justify-between gap-4 rounded-xl border p-5" style={{ borderColor: 'rgba(224,178,90,0.3)', background: 'rgba(224,178,90,0.08)' }}>
                    <div>
                      <div className="text-[11px] font-semibold uppercase tracking-[0.12em]" style={{ color: '#e0b25a' }}>
                        {parsedBudget.totalRow.category || 'Estimated Trip Total'}
                      </div>
                      <div className="mt-1 text-2xl font-semibold sm:text-3xl" style={{ fontFamily: "'Fraunces', Georgia, serif", color: '#f2efe8' }}>
                        {parsedBudget.totalRow.estimatedCost}
                      </div>
                      {parsedBudget.totalRow.notes && (
                        <div className="mt-1 text-xs" style={{ color: '#d7cfbe' }}>
                          <ReactMarkdown components={inlineMarkdownComponents}>{parsedBudget.totalRow.notes}</ReactMarkdown>
                        </div>
                      )}
                    </div>
                    <div className="text-right text-xs" style={{ color: '#c3beb2' }}>
                      <div>{travelersCount} traveler{travelersCount === 1 ? '' : 's'}</div>
                      {durationText && <div>{durationText}</div>}
                    </div>
                  </div>
                )}

                <div className="grid gap-3 sm:grid-cols-2">
                  {parsedBudget.rows.map((row, idx) => {
                    const { Icon, color } = budgetIconForCategory(row.category)
                    return (
                      <div key={idx} className="flex flex-col justify-between rounded-xl border p-4" style={{ borderColor: 'rgba(255,255,255,0.08)', background: '#151518' }}>
                        <div className="flex items-start justify-between gap-3">
                          <div className="flex items-center gap-2.5">
                            <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg" style={{ background: 'rgba(255,255,255,0.05)', color }}>
                              <Icon className="h-4 w-4" />
                            </span>
                            <span className="text-sm font-semibold" style={{ color: '#f2efe8' }}>{row.category}</span>
                          </div>
                          <span className="shrink-0 rounded-full border px-2.5 py-1 text-xs font-semibold" style={{ borderColor: 'rgba(255,255,255,0.1)', background: 'rgba(255,255,255,0.04)', color: '#f2efe8' }}>
                            {row.estimatedCost || '—'}
                          </span>
                        </div>
                        {row.notes && (
                          <p className="mt-2.5 text-xs leading-relaxed" style={{ color: '#aaa69b' }}>
                            <ReactMarkdown components={inlineMarkdownComponents}>{row.notes}</ReactMarkdown>
                          </p>
                        )}
                      </div>
                    )
                  })}
                </div>

                {parsedBudget.extraNotes && (
                  <div className="mt-5 rounded-xl border px-4 py-3 text-xs" style={{ borderColor: 'rgba(255,255,255,0.08)', background: '#141417', color: '#c3beb2' }}>
                    <StructuredMarkdown content={parsedBudget.extraNotes} />
                  </div>
                )}
                <SectionCitationsBar citations={citationsBySection.budget} onJumpToCitation={jumpToCitation} />
              </div>
            ) : (
              <div className="rounded-2xl border p-5 sm:p-7" style={{ borderColor: 'rgba(255,255,255,0.08)', background: '#101012' }}>
                <StructuredMarkdown content={budgetRaw || 'A budget estimate was not available.'} />
                <SectionCitationsBar citations={citationsBySection.budget} onJumpToCitation={jumpToCitation} />
              </div>
            )}
          </section>

          {/* WHERE TO STAY */}
          <section id="stay" className="scroll-mt-6">
            <div className="mb-4">
              <p className="text-[10px] font-semibold uppercase tracking-[0.16em]" style={{ color: '#8fa8ff' }}>
                Curated accommodations{tripDates.totalNights ? ` · ${tripDates.totalNights} night${tripDates.totalNights === 1 ? '' : 's'}` : ''}
              </p>
              <h2 className="text-2xl font-semibold sm:text-3xl" style={{ fontFamily: "'Fraunces', Georgia, serif", color: '#f2efe8' }}>
                Where to stay
              </h2>
            </div>

            {parsedStays.options.length > 0 ? (
              <div className="space-y-4">
                <div className="grid gap-4 md:grid-cols-3">
                  {parsedStays.options.map((stay, idx) => (
                    <div key={idx} className="flex flex-col justify-between rounded-2xl border p-5" style={{ borderColor: 'rgba(255,255,255,0.09)', background: '#101012' }}>
                      <div>
                        <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
                          <span className="rounded-full px-2.5 py-1 text-[11px] font-medium" style={{ background: 'rgba(143,168,255,0.14)', color: '#afc0ff' }}>
                            {stay.style}
                          </span>
                        </div>
                        <h3 className="text-lg font-semibold leading-snug" style={{ fontFamily: "'Fraunces', Georgia, serif", color: '#f2efe8' }}>
                          {stay.property}
                        </h3>
                        <div className="mt-1.5 flex items-center gap-1.5 text-xs" style={{ color: '#9d998d' }}>
                          <MapPin className="h-3.5 w-3.5 shrink-0" style={{ color: '#ff9a83' }} />
                          <span>{stay.area}</span>
                        </div>
                        <p className="mt-3 text-xs leading-relaxed" style={{ color: 'rgba(242,239,232,0.8)' }}>
                          <ReactMarkdown components={inlineMarkdownComponents}>{stay.whyItFits}</ReactMarkdown>
                        </p>
                      </div>

                      <div className="mt-5 border-t pt-3" style={{ borderColor: 'rgba(255,255,255,0.08)' }}>
                        <div className="text-[10px] uppercase tracking-[0.12em]" style={{ color: '#9d998d' }}>Approx. nightly rate</div>
                        <div className="mt-0.5 text-base font-semibold" style={{ color: '#f2efe8' }}>{stay.nightlyRate}</div>
                      </div>
                    </div>
                  ))}
                </div>

                {parsedStays.extraNotes && (
                  <div className="rounded-xl border px-4 py-3 text-xs" style={{ borderColor: 'rgba(255,255,255,0.07)', background: '#121215', color: '#b9b5aa' }}>
                    <StructuredMarkdown content={parsedStays.extraNotes} />
                  </div>
                )}
                <SectionCitationsBar citations={citationsBySection.stay} onJumpToCitation={jumpToCitation} />
              </div>
            ) : (
              <div className="rounded-2xl border p-5 sm:p-7" style={{ borderColor: 'rgba(255,255,255,0.08)', background: '#101012' }}>
                <StructuredMarkdown content={staysRaw || 'Accommodation recommendations were not available.'} />
                <SectionCitationsBar citations={citationsBySection.stay} onJumpToCitation={jumpToCitation} />
              </div>
            )}
          </section>

          {/* WEATHER & PACKING */}
          <section id="pack" className="scroll-mt-6">
            <div className="mb-4">
              <p className="text-[10px] font-semibold uppercase tracking-[0.16em]" style={{ color: '#58c79a' }}>
                {parsedWeather.isHistorical ? 'Historical climate baseline' : 'Forecast & preparation'}
              </p>
              <h2 className="text-2xl font-semibold sm:text-3xl" style={{ fontFamily: "'Fraunces', Georgia, serif", color: '#f2efe8' }}>
                Weather &amp; packing
              </h2>
            </div>

            <div className="grid gap-4 lg:grid-cols-2">
              {/* Conditions */}
              <div className="rounded-2xl border p-5 sm:p-6" style={{ borderColor: 'rgba(255,255,255,0.08)', background: '#101012' }}>
                <div className="mb-3 flex items-center justify-between gap-2">
                  <div className="flex items-center gap-2 text-xs font-semibold uppercase tracking-[0.12em]" style={{ color: '#6fc3df' }}>
                    <CloudSun className="h-4 w-4" /> Conditions
                  </div>
                  <span className="rounded-full border px-2.5 py-0.5 text-[10px] font-medium" style={{ borderColor: 'rgba(255,255,255,0.1)', color: '#c3beb2' }}>
                    {parsedWeather.isHistorical ? 'Historical data' : 'Forecast / API'}
                  </span>
                </div>
                {parsedWeather.forecastDays.length > 0 ? (
                  <div className="space-y-2.5">
                    {parsedWeather.conditionsNotes && (
                      <div className="mb-3 text-xs leading-relaxed" style={{ color: '#b9b5aa' }}>
                        <StructuredMarkdown content={parsedWeather.conditionsNotes} />
                      </div>
                    )}
                    <div className="space-y-2">
                      {parsedWeather.forecastDays.map((day, idx) => (
                        <div
                          key={`${day.date}-${idx}`}
                          className="rounded-xl border p-3.5"
                          style={{ borderColor: 'rgba(255,255,255,0.08)', background: '#151518' }}
                        >
                          <div className="flex flex-wrap items-center justify-between gap-2">
                            <div className="flex items-center gap-2">
                              <span className="text-sm font-semibold" style={{ color: '#f2efe8' }}>
                                {day.dateLabel}
                              </span>
                              {day.dateLabel !== day.date && (
                                <span className="text-[11px]" style={{ color: '#848075' }}>
                                  ({day.date})
                                </span>
                              )}
                            </div>
                            <div className="flex items-center gap-2">
                              <span
                                className="rounded-full border px-2.5 py-0.5 text-[11px] font-medium"
                                style={{ borderColor: 'rgba(111,195,223,0.3)', background: 'rgba(111,195,223,0.08)', color: '#a8e1f4' }}
                              >
                                {day.conditions}
                              </span>
                              <span
                                className="rounded-full border px-2.5 py-0.5 text-xs font-semibold"
                                style={{ borderColor: 'rgba(224,178,90,0.32)', background: 'rgba(224,178,90,0.1)', color: '#f5d28a' }}
                              >
                                {day.temp}
                              </span>
                            </div>
                          </div>
                          <div className="mt-2 flex flex-wrap items-center gap-x-4 gap-y-1 text-xs" style={{ color: '#aaa69b' }}>
                            {day.precipitation !== '—' && (
                              <span className="inline-flex items-center gap-1">
                                <Droplets className="h-3.5 w-3.5" style={{ color: '#6fc3df' }} />
                                Rain: {day.precipitation}
                              </span>
                            )}
                            {day.wind !== '—' && (
                              <span className="inline-flex items-center gap-1">
                                <WindIcon className="h-3.5 w-3.5" style={{ color: '#9d998d' }} />
                                Wind: {day.wind}
                              </span>
                            )}
                            {day.daylight !== '—' && (
                              <span className="inline-flex items-center gap-1">
                                <Sunrise className="h-3.5 w-3.5" style={{ color: '#e0b25a' }} />
                                Daylight: {day.daylight}
                              </span>
                            )}
                          </div>
                        </div>
                      ))}
                    </div>
                  </div>
                ) : (
                  <StructuredMarkdown content={parsedWeather.conditionsMarkdown || 'Weather guidance was not available.'} />
                )}
              </div>

              {/* Interactive Packing Checklist */}
              <div className="rounded-2xl border p-5 sm:p-6" style={{ borderColor: 'rgba(255,255,255,0.08)', background: '#101012' }}>
                <div className="mb-3 flex items-center justify-between gap-2">
                  <div className="flex items-center gap-2 text-xs font-semibold uppercase tracking-[0.12em]" style={{ color: '#58c79a' }}>
                    <Luggage className="h-4 w-4" /> Packing checklist
                  </div>
                  {parsedWeather.packingItems.length > 0 && (
                    <div className="flex items-center gap-3">
                      <span className="text-xs" style={{ color: '#9d998d' }}>
                        {packedCount}/{parsedWeather.packingItems.length} packed
                      </span>
                      {packedCount > 0 && (
                        <button
                          onClick={resetPackItems}
                          className="inline-flex items-center gap-1 text-[11px] transition-opacity hover:opacity-80 print:hidden"
                          style={{ color: '#9d998d' }}
                        >
                          <RotateCcw className="h-3 w-3" /> Reset
                        </button>
                      )}
                    </div>
                  )}
                </div>

                {parsedWeather.packingItems.length > 0 ? (
                  <>
                    <div className="mb-4 h-1.5 w-full overflow-hidden rounded-full" style={{ background: 'rgba(255,255,255,0.08)' }}>
                      <div
                        className="h-full rounded-full transition-all duration-300"
                        style={{ width: `${packProgress}%`, background: '#58c79a' }}
                      />
                    </div>
                    <ul className="space-y-2">
                      {parsedWeather.packingItems.map((item, idx) => {
                        const checked = !!checkedPack[idx]
                        return (
                          <li key={idx}>
                            <label
                              className="flex cursor-pointer items-start gap-3 rounded-xl border px-3.5 py-2.5 text-sm transition-colors"
                              style={{
                                borderColor: checked ? 'rgba(88,199,154,0.3)' : 'rgba(255,255,255,0.07)',
                                background: checked ? 'rgba(88,199,154,0.06)' : '#151518',
                              }}
                            >
                              <input
                                type="checkbox"
                                checked={checked}
                                onChange={() => togglePackItem(idx)}
                                className="mt-0.5 h-4 w-4 shrink-0 accent-[#58c79a]"
                              />
                              <span
                                className="leading-snug"
                                style={{
                                  color: checked ? '#9d998d' : 'rgba(242,239,232,0.88)',
                                  textDecoration: checked ? 'line-through' : 'none',
                                }}
                              >
                                {item}
                              </span>
                            </label>
                          </li>
                        )
                      })}
                    </ul>
                  </>
                ) : (
                  <StructuredMarkdown content={parsedWeather.packingMarkdown || 'No specific packing notes available.'} />
                )}
              </div>
            </div>
            <SectionCitationsBar citations={citationsBySection.weather} onJumpToCitation={jumpToCitation} />
          </section>

          {/* SOURCES & CITATIONS */}
          <section id="sources" className="scroll-mt-6">
            <div className="mb-4">
              <p className="text-[10px] font-semibold uppercase tracking-[0.16em]" style={{ color: '#58c79a' }}>
                Data provenance &amp; verification
              </p>
              <h2 className="text-2xl font-semibold sm:text-3xl" style={{ fontFamily: "'Fraunces', Georgia, serif", color: '#f2efe8' }}>
                Sources &amp; citations
              </h2>
            </div>

            <div className="rounded-2xl border p-5 sm:p-7" style={{ borderColor: 'rgba(255,255,255,0.08)', background: '#101012' }}>
              <div className="mb-5 flex items-start gap-3 rounded-xl border px-4 py-3 text-xs leading-relaxed" style={{ borderColor: 'rgba(88,199,154,0.22)', background: 'rgba(88,199,154,0.06)', color: '#cce9dc' }}>
                <BookOpenCheck className="mt-0.5 h-4 w-4 shrink-0" style={{ color: '#58c79a' }} />
                <span>
                  Recommendations, local context, weather, and exchange rates are grounded in trusted internet travel and reference sources retrieved live during this run — including <strong>Wikivoyage</strong>, <strong>Wikipedia</strong>, <strong>OpenStreetMap</strong>, <strong>Open-Meteo</strong>, <strong>ApiCountries</strong>, and <strong>ExchangeRate-API</strong>. Select any citation below to inspect the original page or dataset.
                </span>
              </div>

              {citations.length > 0 ? (
                <>
                  <div className="mb-4 flex flex-wrap items-center gap-2" role="tablist" aria-label="Filter citations by section">
                    {(['all', 'overview', 'itinerary', 'budget', 'stay', 'weather'] as const).map(sec => {
                      const count = sec === 'all' ? citations.length : (citationsBySection[sec]?.length || 0)
                      if (sec !== 'all' && count === 0) return null
                      const isActive = sourceFilter === sec
                      return (
                        <button
                          key={sec}
                          type="button"
                          role="tab"
                          aria-selected={isActive}
                          onClick={() => setSourceFilter(sec)}
                          className="rounded-full border px-3 py-1 text-xs font-medium transition-colors focus-visible:outline focus-visible:outline-2 focus-visible:outline-[#58c79a]"
                          style={{
                            borderColor: isActive ? 'rgba(88,199,154,0.45)' : 'rgba(255,255,255,0.1)',
                            background: isActive ? 'rgba(88,199,154,0.14)' : '#151518',
                            color: isActive ? '#9ee5c6' : '#c3beb2',
                          }}
                        >
                          {sec === 'all' ? `All (${count})` : `${SECTION_LABELS[sec] || sec} (${count})`}
                        </button>
                      )
                    })}
                  </div>

                  <div className="grid gap-3 sm:grid-cols-2">
                    {citations
                      .filter(cit => sourceFilter === 'all' || (citationsBySection[cit.section] ? cit.section : 'overview') === sourceFilter)
                      .map((cit, idx) => {
                        const num = cit.index ?? idx + 1
                        const sectionLabel = SECTION_LABELS[cit.section] || 'Overview'
                        const isHighlighted = highlightedCitation === num
                        const isExpanded = !!expandedExcerpts[num]
                        return (
                          <article
                            key={`${cit.provider}-${num}`}
                            id={`source-${num}`}
                            tabIndex={-1}
                            aria-label={`Source ${num}: ${cit.provider} — ${cit.title}`}
                            className="flex scroll-mt-6 flex-col justify-between rounded-xl border p-4 transition-all duration-300 focus:outline-none focus-visible:ring-2 focus-visible:ring-[#58c79a]"
                            style={{
                              borderColor: isHighlighted ? '#58c79a' : 'rgba(255,255,255,0.08)',
                              background: isHighlighted ? 'rgba(88,199,154,0.08)' : '#151518',
                            }}
                          >
                            <div>
                              <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
                                <div className="flex items-center gap-2">
                                  <span
                                    className="inline-flex h-5 min-w-[20px] items-center justify-center rounded-md px-1.5 text-[11px] font-semibold"
                                    style={{ background: 'rgba(88,199,154,0.16)', color: '#58c79a' }}
                                  >
                                    [{num}]
                                  </span>
                                  <span className="text-xs font-semibold" style={{ color: '#f2efe8' }}>
                                    {cit.provider}
                                  </span>
                                </div>
                                <span className="rounded-full border px-2 py-0.5 text-[10px]" style={{ borderColor: 'rgba(255,255,255,0.1)', color: '#b9b5aa' }}>
                                  {sectionLabel}
                                </span>
                              </div>

                              <div className="text-sm font-medium leading-snug" style={{ color: '#dedacf' }}>
                                {cit.url ? (
                                  <a
                                    href={cit.url}
                                    target="_blank"
                                    rel="noreferrer"
                                    className="hover:underline focus-visible:outline focus-visible:outline-2 focus-visible:outline-[#58c79a]"
                                  >
                                    {cit.title}
                                  </a>
                                ) : (
                                  cit.title
                                )}
                              </div>
                              {cit.detail && (
                                <p className="mt-1.5 text-xs leading-relaxed" style={{ color: '#9d998d' }}>
                                  {cit.detail}
                                </p>
                              )}
                              {cit.excerpt && (
                                <div className="mt-2">
                                  <button
                                    type="button"
                                    aria-expanded={isExpanded}
                                    onClick={() => setExpandedExcerpts(prev => ({ ...prev, [num]: !prev[num] }))}
                                    className="text-[11px] font-medium underline underline-offset-2 focus-visible:outline focus-visible:outline-2 focus-visible:outline-[#58c79a]"
                                    style={{ color: '#9ee5c6' }}
                                  >
                                    {isExpanded ? 'Hide retrieved passage' : 'View retrieved passage'}
                                  </button>
                                  {isExpanded && (
                                    <blockquote
                                      className="mt-2 rounded-lg border px-3 py-2 text-xs leading-relaxed"
                                      style={{ borderColor: 'rgba(88,199,154,0.2)', background: '#101012', color: '#cfcbbd' }}
                                    >
                                      {cit.excerpt}
                                    </blockquote>
                                  )}
                                </div>
                              )}
                            </div>

                            <div className="mt-3 flex flex-wrap items-center justify-between gap-2 border-t pt-2.5 text-[11px]" style={{ borderColor: 'rgba(255,255,255,0.06)' }}>
                              <span style={{ color: '#848075' }}>
                                {cit.retrieved_at ? `Retrieved ${cit.retrieved_at.replace('T', ' ').replace('Z', ' UTC')}` : 'Live API lookup'}
                              </span>
                              {cit.url && (
                                <a
                                  href={cit.url}
                                  target="_blank"
                                  rel="noreferrer"
                                  aria-label={`Verify ${cit.provider} source: ${cit.title} (opens in new tab)`}
                                  className="inline-flex items-center gap-1 rounded font-medium underline underline-offset-2 hover:opacity-85 focus-visible:outline focus-visible:outline-2 focus-visible:outline-[#58c79a]"
                                  style={{ color: '#58c79a' }}
                                >
                                  Verify source <ExternalLink className="h-3 w-3" />
                                </a>
                              )}
                            </div>
                          </article>
                        )
                      })}
                  </div>
                </>
              ) : (
                <p className="text-sm" style={{ color: '#9d998d' }}>
                  No external API citations were recorded for this guide.
                </p>
              )}
            </div>
          </section>
        </div>

        <footer className="mt-14 border-t pt-8 text-center text-sm" style={{ borderColor: 'rgba(255,255,255,0.08)', color: '#9d998d' }}>
          <p>Safe travels — {destination} awaits. ☆</p>
        </footer>
      </main>
    </div>
  )
}
