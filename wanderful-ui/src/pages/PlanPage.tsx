import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { MapPin, Calendar, Users, Wallet, Loader2, ArrowRight, History, Trash2, Clock } from 'lucide-react'
import Header from '../components/Header'
import { parseTripDates } from '../utils/guideParser'
import { clearTripHistory, deleteTripFromHistory, loadTripHistory, saveTripToHistory, type StoredTripData } from '../utils/tripHistory'

export default function PlanPage() {
  const navigate = useNavigate()
  const [formData, setFormData] = useState({
    destination: '',
    start_date: '',
    end_date: '',
    travelers: 1,
    budget: 'mid-range'
  })
  const [loading, setLoading] = useState(false)
  const [statusMsg, setStatusMsg] = useState('')
  const [error, setError] = useState('')
  const [savedTrips, setSavedTrips] = useState<StoredTripData[]>(() => loadTripHistory())

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!formData.destination || !formData.start_date || !formData.end_date) return
    if (formData.end_date < formData.start_date) {
      setError('The end date must be on or after the start date.')
      return
    }

    setLoading(true)
    setError('')
    setStatusMsg('Assembling your travel team...')

    try {
      const API_BASE = import.meta.env.VITE_API_URL || ''
      const response = await fetch(`${API_BASE}/api/plan`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          destination: formData.destination,
          travel_dates: `${formData.start_date} to ${formData.end_date}`,
          travelers: formData.travelers,
          budget: formData.budget,
        })
      })

      if (!response.ok || !response.body) {
        throw new Error('Failed to connect to the server')
      }

      const reader = response.body.getReader()
      const decoder = new TextDecoder()
      let buffer = ''

      while (true) {
        const { value, done } = await reader.read()
        if (done) break

        buffer += decoder.decode(value, { stream: true })
        
        const parts = buffer.split('\n\n')
        buffer = parts.pop() || ''

        for (const part of parts) {
          if (part.startsWith('data: ')) {
            const dataStr = part.slice(6)
            try {
              const data = JSON.parse(dataStr)
              if (data.type === 'start') {
                setStatusMsg(data.message)
              } else if (data.type === 'agent_done') {
                setStatusMsg(`${data.label} completed their task...`)
              } else if (data.type === 'complete') {
                const stored = saveTripToHistory(data)
                setSavedTrips(loadTripHistory())
                navigate(`/result/${stored.id}`, { state: stored })
                return
              } else if (data.type === 'error') {
                setError(data.message)
                setLoading(false)
                return
              }
            } catch (e) {
              console.error('Error parsing SSE', e)
            }
          }
        }
      }
      
      // If the loop finished without receiving 'complete' or 'error'
      setError('The server closed the connection before completing the guide.')
      setLoading(false)
    } catch (err: any) {
      setError(err.message || 'Something went wrong connecting to the backend.')
      setLoading(false)
    }
  }

  return (
    <div
      className="min-h-screen flex flex-col bg-[#0a0a0a] text-white"
      style={{ fontFamily: "'Inter', sans-serif" }}
    >
      <Header />

      {/* pt-[72px] offsets the fixed header; then we add breathing room */}
      <main id="guidebook" className="flex-1 flex flex-col items-center px-4 pt-[72px] pb-16 sm:px-6 scroll-mt-24">

        {/* Page header */}
        <div className="w-full max-w-2xl text-center pt-14 pb-10">
          <h1
            className="text-white font-medium tracking-tight mb-3"
            style={{ fontSize: 'clamp(28px, 4vw, 42px)', letterSpacing: '-0.025em' }}
          >
            Design your escape
          </h1>
          <p className="text-white/45" style={{ fontSize: '15px' }}>
            Tell us where you want to go, we handle the rest.
          </p>
        </div>

        {/* Form card */}
        <div className="w-full max-w-2xl bg-[#111] border border-white/[0.08] rounded-2xl p-8 sm:p-10 shadow-2xl relative overflow-hidden">

          {/* Ambient glow */}
          <div className="absolute top-0 left-1/2 -translate-x-1/2 w-[500px] h-[300px] bg-white/[0.04] blur-[100px] rounded-full pointer-events-none" />

          <form onSubmit={handleSubmit} className="relative z-10 flex flex-col gap-6">

            {/* DESTINATION */}
            <div className="flex flex-col gap-2">
              <label
                className="text-white/55 uppercase tracking-[0.13em]"
                style={{ fontSize: '10px', fontWeight: 600 }}
              >
                Destination
              </label>
              <div className="relative">
                <MapPin className="absolute left-4 top-1/2 -translate-y-1/2 w-4 h-4 text-white/35 pointer-events-none" />
                <input
                  type="text"
                  required
                  placeholder="e.g. Kyoto, Japan"
                  value={formData.destination}
                  onChange={e => setFormData({ ...formData, destination: e.target.value })}
                  className="w-full bg-white/[0.04] border border-white/[0.08] rounded-xl pl-11 pr-4 text-white text-sm placeholder:text-white/25 focus:outline-none focus:border-white/25 focus:bg-white/[0.06] transition-all"
                  style={{ height: '48px' }}
                />
              </div>
            </div>

            {/* DATE RANGE */}
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-6">
              {[['start_date', 'Start date'], ['end_date', 'End date']].map(([field, label]) => (
                <div className="flex flex-col gap-2" key={field}>
                  <label htmlFor={field} className="text-white/55 uppercase tracking-[0.13em]" style={{ fontSize: '10px', fontWeight: 600 }}>
                    {label}
                  </label>
                  <div className="relative">
                    <Calendar className="absolute left-4 top-1/2 -translate-y-1/2 w-4 h-4 text-white/35 pointer-events-none" />
                    <input
                      id={field}
                      type="date"
                      required
                      min={field === 'end_date' ? formData.start_date : undefined}
                      value={formData[field as 'start_date' | 'end_date']}
                      onChange={e => setFormData({ ...formData, [field]: e.target.value })}
                      className="w-full bg-white/[0.04] border border-white/[0.08] rounded-xl pl-11 pr-4 text-white text-sm focus:outline-none focus:border-white/25 focus:bg-white/[0.06] transition-all"
                      style={{ height: '48px', colorScheme: 'dark' }}
                    />
                  </div>
                </div>
              ))}
            </div>

            {/* TRAVELERS + BUDGET row */}
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-6">

              {/* TRAVELERS */}
              <div className="flex flex-col gap-2">
                <label
                  className="text-white/55 uppercase tracking-[0.13em]"
                  style={{ fontSize: '10px', fontWeight: 600 }}
                >
                  Travelers
                </label>
                <div className="relative">
                  <Users className="absolute left-4 top-1/2 -translate-y-1/2 w-4 h-4 text-white/35 pointer-events-none" />
                  <input
                    type="number"
                    min="1"
                    required
                    value={formData.travelers}
                    onChange={e => setFormData({ ...formData, travelers: parseInt(e.target.value) || 1 })}
                    className="w-full bg-white/[0.04] border border-white/[0.08] rounded-xl pl-11 pr-4 text-white text-sm focus:outline-none focus:border-white/25 focus:bg-white/[0.06] transition-all"
                    style={{ height: '48px' }}
                  />
                </div>
              </div>

              {/* BUDGET */}
              <div className="flex flex-col gap-2">
                <label
                  className="text-white/55 uppercase tracking-[0.13em]"
                  style={{ fontSize: '10px', fontWeight: 600 }}
                >
                  Budget
                </label>
                <div className="relative">
                  <Wallet className="absolute left-4 top-1/2 -translate-y-1/2 w-4 h-4 text-white/35 pointer-events-none z-10" />
                  <select
                    value={formData.budget}
                    onChange={e => setFormData({ ...formData, budget: e.target.value })}
                    className="w-full border border-white/[0.08] rounded-xl pl-11 pr-4 text-white text-sm focus:outline-none focus:border-white/25 transition-all appearance-none cursor-pointer"
                    style={{
                      height: '48px',
                      background: 'rgba(255,255,255,0.04)',
                    }}
                  >
                    <option value="budget" style={{ background: '#1a1a1a' }}>Budget</option>
                    <option value="mid-range" style={{ background: '#1a1a1a' }}>Mid-range</option>
                    <option value="luxury" style={{ background: '#1a1a1a' }}>Luxury</option>
                  </select>
                </div>
              </div>
            </div>

            {/* Error */}
            {error && (
              <div className="p-3.5 bg-red-500/10 border border-red-500/20 rounded-xl text-red-400 text-sm text-center">
                {error}
              </div>
            )}

            {/* CTA */}
            <button
              type="submit"
              disabled={loading}
              className="w-full bg-white text-black font-medium rounded-full flex items-center justify-center gap-2.5 group transition-all duration-200 hover:bg-white/90 active:scale-[0.98] disabled:opacity-50 disabled:cursor-not-allowed disabled:active:scale-100"
              style={{ height: '52px', fontSize: '15px' }}
              onMouseEnter={e => !loading && (e.currentTarget.style.boxShadow = '0 0 28px 2px rgba(255,255,255,0.15)')}
              onMouseLeave={e => (e.currentTarget.style.boxShadow = 'none')}
            >
              {loading ? (
                <>
                  <Loader2 className="w-4 h-4 animate-spin" />
                  <span>{statusMsg || 'Loading...'}</span>
                </>
              ) : (
                <>
                  <span>Plan my escape</span>
                  <ArrowRight className="w-4 h-4 group-hover:translate-x-1 transition-transform" />
                </>
              )}
            </button>
          </form>
        </div>

        {/* Previously analyzed trips */}
        {savedTrips.length > 0 && (
          <section className="mt-10 w-full max-w-2xl">
            <div className="mb-4 flex items-center justify-between gap-3">
              <div className="flex items-center gap-2">
                <History className="h-4 w-4 text-white/60" />
                <h2 className="text-sm font-semibold uppercase tracking-[0.12em] text-white/75">
                  Previously analyzed trips ({savedTrips.length})
                </h2>
              </div>
              <button
                type="button"
                onClick={() => setSavedTrips(clearTripHistory())}
                className="text-xs text-white/45 transition-colors hover:text-white/80"
              >
                Clear all
              </button>
            </div>

            <div className="grid gap-3 sm:grid-cols-2">
              {savedTrips.map(trip => {
                const summary = parseTripDates(trip.travel_dates, trip.total_days, trip.total_nights)
                const savedDate = new Date(trip.createdAt).toLocaleDateString(undefined, {
                  month: 'short',
                  day: 'numeric',
                })
                return (
                  <div
                    key={trip.id}
                    className="group relative flex flex-col justify-between rounded-2xl border border-white/[0.08] bg-[#111] p-4 transition-colors hover:border-white/20"
                  >
                    <button
                      type="button"
                      onClick={() => navigate(`/result/${trip.id}`, { state: trip })}
                      className="text-left"
                    >
                      <div className="pr-7 text-base font-semibold text-white group-hover:text-[#ff9a83] transition-colors">
                        {trip.destination || 'Saved Trip'}
                      </div>
                      <div className="mt-1.5 flex flex-wrap items-center gap-2 text-xs text-white/55">
                        <span>{summary.formattedRange}</span>
                        {summary.totalDays !== null && (
                          <span className="rounded-full bg-white/[0.06] px-2 py-0.5 text-[11px] text-white/75">
                            {summary.totalDays}d{summary.totalNights !== null ? ` / ${summary.totalNights}n` : ''}
                          </span>
                        )}
                      </div>
                      <div className="mt-3 flex items-center justify-between text-[11px] text-white/40">
                        <span className="capitalize">
                          {trip.travelers || 1} traveler{(trip.travelers || 1) === 1 ? '' : 's'} · {(trip.budget || 'mid-range').replace(/-/g, ' ')}
                        </span>
                        <span className="inline-flex items-center gap-1">
                          <Clock className="h-3 w-3" /> {savedDate}
                        </span>
                      </div>
                    </button>

                    <button
                      type="button"
                      aria-label={`Delete ${trip.destination || 'trip'}`}
                      onClick={e => {
                        e.stopPropagation()
                        setSavedTrips(deleteTripFromHistory(trip.id))
                      }}
                      className="absolute right-3 top-3 rounded-lg p-1.5 text-white/35 transition-colors hover:bg-white/[0.08] hover:text-red-400"
                    >
                      <Trash2 className="h-3.5 w-3.5" />
                    </button>
                  </div>
                )
              })}
            </div>
          </section>
        )}
      </main>
    </div>
  )
}

