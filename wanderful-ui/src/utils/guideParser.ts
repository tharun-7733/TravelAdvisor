export interface TripDateSummary {
  startIso?: string
  endIso?: string
  formattedRange: string
  totalDays: number | null
  totalNights: number | null
  calendarDates: Array<{ dayNumber: number; iso: string; label: string; shortLabel: string }>
}

export interface DestinationSubsection {
  id: 'overview' | 'essentials' | 'other'
  title: string
  content: string
}

export interface ItineraryDay {
  dayNumber: number
  rawDay: string
  dateLabel?: string
  shortDateLabel?: string
  baseCity: string
  morning: string
  afternoon: string
  evening: string
}

export interface BudgetRow {
  category: string
  estimatedCost: string
  notes: string
  isTotal: boolean
}

export interface ParsedBudget {
  rows: BudgetRow[]
  totalRow: BudgetRow | null
  extraNotes: string
}

export interface StayOption {
  property: string
  area: string
  style: string
  nightlyRate: string
  whyItFits: string
}

export interface ParsedStays {
  options: StayOption[]
  extraNotes: string
}

export interface WeatherDay {
  date: string
  dateLabel: string
  conditions: string
  temp: string
  precipitation: string
  wind: string
  daylight: string
}

export interface ParsedWeather {
  conditionsMarkdown: string
  conditionsNotes: string
  forecastDays: WeatherDay[]
  packingMarkdown: string
  packingItems: string[]
  isHistorical: boolean
}

export interface CitationItem {
  index?: number
  section: string
  agent?: string
  provider: string
  title: string
  detail?: string
  excerpt?: string
  url?: string
  retrieved_at?: string
}

const MONTH_NAMES = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']
const WEEKDAY_NAMES = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat']

function parseIsoUtc(iso: string): Date | null {
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(iso.trim())
  if (!m) return null
  const year = Number(m[1])
  const month = Number(m[2])
  const day = Number(m[3])
  const dt = new Date(Date.UTC(year, month - 1, day))
  if (
    dt.getUTCFullYear() !== year ||
    dt.getUTCMonth() !== month - 1 ||
    dt.getUTCDate() !== day
  ) {
    return null
  }
  return dt
}

function formatUtcShort(dt: Date): string {
  return `${MONTH_NAMES[dt.getUTCMonth()]} ${dt.getUTCDate()}`
}

function formatUtcWithWeekday(dt: Date): string {
  return `${WEEKDAY_NAMES[dt.getUTCDay()]}, ${MONTH_NAMES[dt.getUTCMonth()]} ${dt.getUTCDate()}`
}

function formatUtcRange(start: Date, end: Date): string {
  const sameYear = start.getUTCFullYear() === end.getUTCFullYear()
  const sameDay = sameYear && start.getUTCMonth() === end.getUTCMonth() && start.getUTCDate() === end.getUTCDate()
  if (sameDay) {
    return `${MONTH_NAMES[start.getUTCMonth()]} ${start.getUTCDate()}, ${start.getUTCFullYear()}`
  }
  if (sameYear) {
    return `${formatUtcShort(start)} – ${formatUtcShort(end)}, ${end.getUTCFullYear()}`
  }
  return `${formatUtcShort(start)}, ${start.getUTCFullYear()} – ${formatUtcShort(end)}, ${end.getUTCFullYear()}`
}

export function parseTripDates(
  travelDates?: string,
  backendTotalDays?: number | null,
  backendTotalNights?: number | null,
  fallbackDayCount?: number,
): TripDateSummary {
  const matches = travelDates?.match(/\b\d{4}-\d{2}-\d{2}\b/g) ?? []
  const firstMatch = matches[0]
  if (firstMatch) {
    const first = parseIsoUtc(firstMatch)
    const second = parseIsoUtc(matches[1] ?? firstMatch)
    if (first && second) {
      const [start, end] = first.getTime() <= second.getTime() ? [first, second] : [second, first]
      const nights = Math.round((end.getTime() - start.getTime()) / 86_400_000)
      const totalDays = nights + 1
      const calendarDates = Array.from({ length: Math.min(totalDays, 60) }, (_, index) => {
        const dt = new Date(start.getTime() + index * 86_400_000)
        const iso = dt.toISOString().slice(0, 10)
        return {
          dayNumber: index + 1,
          iso,
          label: formatUtcWithWeekday(dt),
          shortLabel: formatUtcShort(dt),
        }
      })
      return {
        startIso: start.toISOString().slice(0, 10),
        endIso: end.toISOString().slice(0, 10),
        formattedRange: formatUtcRange(start, end),
        totalDays,
        totalNights: nights,
        calendarDates,
      }
    }
  }

  const totalDays = backendTotalDays ?? (fallbackDayCount && fallbackDayCount > 0 ? fallbackDayCount : null)
  const totalNights = backendTotalNights ?? (totalDays !== null ? Math.max(0, totalDays - 1) : null)

  return {
    formattedRange: travelDates?.trim() || 'Flexible dates',
    totalDays,
    totalNights,
    calendarDates: [],
  }
}

export function extractMarkdownSection(finalPlan: string, headingRegex: RegExp): string {
  const lines = finalPlan.split('\n')
  let capturing = false
  const collected: string[] = []

  for (const line of lines) {
    const h2Match = /^##\s+(.+)$/.exec(line.trim())
    if (h2Match) {
      if (capturing) break
      if (headingRegex.test(h2Match[1])) {
        capturing = true
      }
      continue
    }
    if (capturing) {
      collected.push(line)
    }
  }
  return collected.join('\n').trim()
}

export function parseDestinationSubsections(markdown: string): DestinationSubsection[] {
  if (!markdown.trim()) return []
  const lines = markdown.split('\n')
  const sections: DestinationSubsection[] = []
  let currentTitle = 'Overview'
  let currentId: DestinationSubsection['id'] = 'overview'
  let buffer: string[] = []

  const classify = (title: string): DestinationSubsection['id'] => {
    const lower = title.toLowerCase()
    if (/quick.?look|overview|snapshot/.test(lower)) return 'overview'
    if (/getting there|legal|visa|flight|transport|logistic|essential/.test(lower)) return 'essentials'
    return 'other'
  }

  const flush = () => {
    const content = buffer.join('\n').trim()
    if (content) {
      sections.push({ id: currentId, title: currentTitle, content })
    }
    buffer = []
  }

  for (const line of lines) {
    const h3 = /^(?:\*\*)?###\s+(.+?)(?:\*\*)?$/.exec(line.trim())
    if (h3) {
      flush()
      currentTitle = h3[1].replace(/[*_`]/g, '').trim()
      currentId = classify(currentTitle)
    } else {
      buffer.push(line)
    }
  }
  flush()
  return sections
}

export interface MarkdownTableResult {
  headers: string[]
  rows: string[][]
  surroundingText: string
}

export function extractFirstMarkdownTable(markdown: string): MarkdownTableResult | null {
  const lines = markdown.split('\n')
  const parseCells = (line: string) =>
    line
      .trim()
      .replace(/^\|/, '')
      .replace(/\|$/, '')
      .split('|')
      .map(cell => cell.trim().replace(/\\\|/g, '|').replace(/<br\s*\/?>/gi, ' · '))

  const isSeparator = (line: string) => /^\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)+\|?$/.test(line.trim())

  for (let i = 0; i < lines.length - 1; i++) {
    if (lines[i].includes('|') && isSeparator(lines[i + 1] ?? '')) {
      const headers = parseCells(lines[i])
      const rows: string[][] = []
      let j = i + 2
      while (j < lines.length && lines[j].includes('|') && lines[j].trim() !== '') {
        const cells = parseCells(lines[j])
        if (cells.some(c => c.length > 0)) {
          rows.push(cells)
        }
        j++
      }
      const surrounding = [...lines.slice(0, i), ...lines.slice(j)].join('\n').trim()
      return { headers, rows, surroundingText: surrounding }
    }
  }
  return null
}

function cleanCell(value: string | undefined): string {
  return (value ?? '').trim().replace(/^[-—]+$/, '') || '—'
}

function findColumnIndex(headers: string[], patterns: RegExp[], fallback: number): number {
  const idx = headers.findIndex(h => patterns.some(re => re.test(h.toLowerCase())))
  return idx >= 0 ? idx : fallback
}

export function parseItineraryDays(
  markdown: string,
  calendarDates: TripDateSummary['calendarDates'],
): { days: ItineraryDay[]; extraNotes: string } {
  const table = extractFirstMarkdownTable(markdown)
  if (!table || table.rows.length === 0) {
    return { days: [], extraNotes: markdown }
  }

  const dayIdx = findColumnIndex(table.headers, [/\bday\b/, /\bdate\b/], 0)
  const cityIdx = findColumnIndex(table.headers, [/base/, /city/, /location/, /place/], 1)
  const morningIdx = findColumnIndex(table.headers, [/morning/], 2)
  const afternoonIdx = findColumnIndex(table.headers, [/afternoon/], 3)
  const eveningIdx = findColumnIndex(table.headers, [/evening/, /night/], 4)

  const days = table.rows.map((row, index) => {
    const rawDay = (row[dayIdx] ?? `Day ${index + 1}`).replace(/[*_`]/g, '').trim()
    const cal = calendarDates[index]
    return {
      dayNumber: index + 1,
      rawDay,
      dateLabel: cal?.label,
      shortDateLabel: cal?.shortLabel,
      baseCity: cleanCell(row[cityIdx]),
      morning: cleanCell(row[morningIdx]),
      afternoon: cleanCell(row[afternoonIdx]),
      evening: cleanCell(row[eveningIdx]),
    }
  })

  return { days, extraNotes: table.surroundingText }
}

export function parseBudgetBreakdown(markdown: string): ParsedBudget {
  const table = extractFirstMarkdownTable(markdown)
  if (!table || table.rows.length === 0) {
    return { rows: [], totalRow: null, extraNotes: markdown }
  }

  const catIdx = findColumnIndex(table.headers, [/category/, /item/, /expense/], 0)
  const notesIdx = findColumnIndex(table.headers, [/note/, /detail/, /comment/], -1)
  const costIndices = table.headers
    .map((h, idx) => ({ h: h.toLowerCase(), idx }))
    .filter(({ h, idx }) => idx !== catIdx && idx !== notesIdx && /cost|estimate|amount|price|usd|eur|jpy|gbp|inr|total/.test(h))
    .map(({ idx }) => idx)

  if (costIndices.length === 0) {
    const fallbackCost = table.headers.findIndex((_, idx) => idx !== catIdx && idx !== notesIdx)
    if (fallbackCost >= 0) costIndices.push(fallbackCost)
  }

  const effectiveNotesIdx =
    notesIdx >= 0
      ? notesIdx
      : table.headers.findIndex((_, idx) => idx !== catIdx && !costIndices.includes(idx))

  const allRows: BudgetRow[] = table.rows.map(row => {
    const category = (row[catIdx] ?? '').replace(/[*_`]/g, '').trim()
    const estimatedCost = costIndices
      .map(idx => (row[idx] ?? '').replace(/[*_`]/g, '').trim())
      .filter(Boolean)
      .join(' · ')
    const notes = effectiveNotesIdx >= 0 ? (row[effectiveNotesIdx] ?? '').trim() : ''
    const isTotal = /\btotal\b/i.test(category)
    return { category, estimatedCost, notes, isTotal }
  })

  const totalRow = allRows.find(r => r.isTotal) ?? null
  const itemRows = allRows.filter(r => !r.isTotal)

  return {
    rows: itemRows,
    totalRow,
    extraNotes: table.surroundingText,
  }
}

export function parseHotelRecommendations(markdown: string): ParsedStays {
  const table = extractFirstMarkdownTable(markdown)
  if (!table || table.rows.length === 0) {
    return { options: [], extraNotes: markdown }
  }

  const propIdx = findColumnIndex(table.headers, [/property/, /hotel/, /name/, /stay/], 0)
  const areaIdx = findColumnIndex(table.headers, [/area/, /neighbor/, /district/, /location/], 1)
  const styleIdx = findColumnIndex(table.headers, [/style/, /tier/, /type/, /vibe/], 2)
  const rateIdx = findColumnIndex(table.headers, [/rate/, /price/, /cost/, /night/], 3)
  const whyIdx = findColumnIndex(table.headers, [/why/, /fit/, /highlight/, /note/], 4)

  const options = table.rows.map(row => ({
    property: (row[propIdx] ?? '').replace(/[*_`]/g, '').trim() || 'Recommended stay',
    area: cleanCell(row[areaIdx]?.replace(/[*_`]/g, '')),
    style: cleanCell(row[styleIdx]?.replace(/[*_`]/g, '')),
    nightlyRate: cleanCell(row[rateIdx]?.replace(/[*_`]/g, '')),
    whyItFits: cleanCell(row[whyIdx]),
  }))

  return { options, extraNotes: table.surroundingText }
}

export function parseWeatherAndPacking(markdown: string): ParsedWeather {
  const isHistorical = /historical|archive/i.test(markdown)
  const lines = markdown.split('\n')

  let mode: 'conditions' | 'packing' = 'conditions'
  const conditionsLines: string[] = []
  const packingLines: string[] = []

  for (const line of lines) {
    const h3 = /^(?:\*\*)?###\s+(.+?)(?:\*\*)?$/.exec(line.trim())
    if (h3) {
      if (/pack/i.test(h3[1])) {
        mode = 'packing'
      } else {
        mode = 'conditions'
      }
      continue
    }
    if (mode === 'packing') {
      packingLines.push(line)
    } else {
      conditionsLines.push(line)
    }
  }

  const conditionsMarkdown = conditionsLines.join('\n').trim() || markdown.trim()
  const table = extractFirstMarkdownTable(conditionsMarkdown)
  let forecastDays: WeatherDay[] = []
  let conditionsNotes = conditionsMarkdown

  const formatDayLabel = (rawDate: string): string => {
    const dt = parseIsoUtc(rawDate.trim())
    if (!dt) return rawDate
    return `${WEEKDAY_NAMES[dt.getUTCDay()]}, ${MONTH_NAMES[dt.getUTCMonth()]} ${dt.getUTCDate()}`
  }

  if (table && table.rows.length > 0) {
    const dateIdx = findColumnIndex(table.headers, [/date/, /day/], 0)
    const condIdx = findColumnIndex(table.headers, [/condition/, /weather/, /sky/], 1)
    const tempIdx = findColumnIndex(table.headers, [/temp/, /high|low/], 2)
    const precipIdx = findColumnIndex(table.headers, [/precip/, /rain/, /snow/], 3)
    const windIdx = findColumnIndex(table.headers, [/wind/], 4)
    const daylightIdx = findColumnIndex(table.headers, [/daylight/, /sun/], 5)

    forecastDays = table.rows
      .map(row => {
        const rawDate = (row[dateIdx] ?? '').trim()
        return {
          date: rawDate,
          dateLabel: formatDayLabel(rawDate),
          conditions: (row[condIdx] ?? '').trim() || 'Variable conditions',
          temp: (row[tempIdx] ?? '').trim() || '—',
          precipitation: (row[precipIdx] ?? '').trim() || '—',
          wind: (row[windIdx] ?? '').trim() || '—',
          daylight: daylightIdx >= 0 ? (row[daylightIdx] ?? '').trim() || '—' : '—',
        }
      })
      .filter(d => d.date)
    conditionsNotes = table.surroundingText
  }

  const packingMarkdown = packingLines.join('\n').trim()
  const packingItems = packingLines
    .map(l => l.trim())
    .filter(l => /^[-*•]\s+/.test(l) || /^\d+\.\s+/.test(l))
    .map(l => l.replace(/^([-*•]|\d+\.)\s+/, '').replace(/\*\*/g, '').trim())
    .filter(Boolean)

  return {
    conditionsMarkdown,
    conditionsNotes,
    forecastDays,
    packingMarkdown,
    packingItems,
    isHistorical,
  }
}

export function normalizeCitations(
  rawCitations?: CitationItem[] | null,
  fallbackFinalPlan?: string,
): CitationItem[] {
  if (Array.isArray(rawCitations) && rawCitations.length > 0) {
    return rawCitations.map((item, idx) => ({
      ...item,
      index: item.index ?? idx + 1,
    }))
  }

  if (!fallbackFinalPlan) return []
  const sectionText = extractMarkdownSection(fallbackFinalPlan, /sources\s*&?\s*citations?/i)
  if (!sectionText) return []

  const inferSection = (text: string): string => {
    const lower = text.toLowerCase()
    if (/open-meteo|wttr|weather|climate|forecast/.test(lower)) return 'weather'
    if (/faiss|rag|currency|exchange|budget|cost|price/.test(lower)) return 'budget'
    if (/sleep|hotel|stay|lodging|district/.test(lower)) return 'stay'
    if (/sights|activities|dining|daylight|itinerary/.test(lower)) return 'itinerary'
    return 'overview'
  }

  const items: CitationItem[] = []
  for (const line of sectionText.split('\n')) {
    const trimmed = line.trim()
    if (!trimmed.startsWith('-')) continue
    const idxMatch = /\[(\d+)\]/.exec(trimmed)
    const providerMatch = /\*\*([^*]+)\*\*/.exec(trimmed)
    const urlMatch = /\[Source\]\((https?:\/\/[^)]+)\)/.exec(trimmed)
    const withoutSource = trimmed.replace(/\s*·\s*\[Source\]\([^)]+\)\s*$/, '').trim()
    const detailMatch = /\(([^)]+)\)\s*$/.exec(withoutSource)
    const titlePart = withoutSource
      .replace(/^-\s*(\[\d+\]\s*)?/, '')
      .replace(/\*\*[^*]+\*\*\s*—?\s*/, '')
      .replace(/\s*\([^)]+\)\s*$/, '')
      .trim()

    const provider = providerMatch?.[1]?.trim() || 'External Source'
    const title = titlePart || 'Retrieved data'
    items.push({
      index: idxMatch ? Number(idxMatch[1]) : items.length + 1,
      section: inferSection(`${provider} ${title}`),
      provider,
      title,
      detail: detailMatch?.[1]?.trim(),
      url: urlMatch?.[1],
    })
  }
  return items
}
