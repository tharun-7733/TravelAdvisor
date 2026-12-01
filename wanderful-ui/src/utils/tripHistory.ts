export interface StoredTripData {
  id: string
  createdAt: string
  final_plan: string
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
}

export type TripPayloadInput = Omit<StoredTripData, 'id' | 'createdAt'> & {
  id?: string
  createdAt?: string
}

const STORAGE_KEY = 'voyaura:trip-history:v1'
const MAX_STORED_TRIPS = 20

function makeTripId(destination?: string): string {
  const slug = (destination || 'trip')
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, '-')
    .replace(/^-|-$/g, '')
    .slice(0, 32) || 'trip'
  const suffix = Math.random().toString(36).slice(2, 7)
  return `${slug}-${Date.now().toString(36)}-${suffix}`
}

export function loadTripHistory(): StoredTripData[] {
  try {
    const raw = localStorage.getItem(STORAGE_KEY)
    if (!raw) return []
    const parsed = JSON.parse(raw)
    if (!Array.isArray(parsed)) return []
    return parsed.filter(item => item && typeof item.id === 'string' && typeof item.final_plan === 'string')
  } catch {
    return []
  }
}

function persistTripHistory(trips: StoredTripData[]) {
  try {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(trips.slice(0, MAX_STORED_TRIPS)))
  } catch {
    // If storage quota is full, trim older entries and retry once
    try {
      localStorage.setItem(STORAGE_KEY, JSON.stringify(trips.slice(0, 5)))
    } catch {
      // Ignore storage errors in restricted environments
    }
  }
}

export function saveTripToHistory(input: TripPayloadInput): StoredTripData {
  const existing = loadTripHistory()
  const matchKey = (t: Pick<TripPayloadInput, 'destination' | 'travel_dates' | 'travelers' | 'budget'>) =>
    `${(t.destination || '').trim().toLowerCase()}|${(t.travel_dates || '').trim()}|${t.travelers || 1}|${(t.budget || '').trim().toLowerCase()}`

  const targetKey = matchKey(input)
  const previous = input.id
    ? existing.find(t => t.id === input.id)
    : existing.find(t => matchKey(t) === targetKey)

  const record: StoredTripData = {
    ...input,
    id: input.id || previous?.id || makeTripId(input.destination),
    createdAt: input.createdAt || new Date().toISOString(),
  }

  const filtered = existing.filter(t => t.id !== record.id && matchKey(t) !== targetKey)
  const updated = [record, ...filtered].slice(0, MAX_STORED_TRIPS)
  persistTripHistory(updated)
  return record
}

export function getTripFromHistory(tripId?: string): StoredTripData | null {
  const trips = loadTripHistory()
  if (trips.length === 0) return null
  if (!tripId) return trips[0] ?? null
  return trips.find(t => t.id === tripId) ?? null
}

export function deleteTripFromHistory(tripId: string): StoredTripData[] {
  const next = loadTripHistory().filter(t => t.id !== tripId)
  persistTripHistory(next)
  return next
}

export function clearTripHistory(): StoredTripData[] {
  try {
    localStorage.removeItem(STORAGE_KEY)
  } catch {
    // ignore
  }
  return []
}
