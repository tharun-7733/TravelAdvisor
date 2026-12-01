import { Routes, Route, Navigate } from 'react-router-dom'
import HeroPage from './pages/HeroPage'
import PlanPage from './pages/PlanPage'
import ResultPage from './pages/ResultPage'
import AboutPage from './pages/AboutPage'

export default function App() {
  return (
    <Routes>
      <Route path="/" element={<HeroPage />} />
      <Route path="/plan" element={<PlanPage />} />
      <Route path="/result" element={<ResultPage />} />
      <Route path="/result/:tripId" element={<ResultPage />} />
      <Route path="/about" element={<AboutPage />} />
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  )
}

