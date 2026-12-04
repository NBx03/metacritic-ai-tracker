import { BrowserRouter, Route, Routes } from 'react-router-dom'
import { Navbar } from './components/Navbar'
import { CrawlerProvider } from './context/CrawlerContext'
import { CatalogPage } from './pages/CatalogPage'
import { GameDetailPage } from './pages/GameDetailPage'
import { MonitorPage } from './pages/MonitorPage'

export function App() {
  return (
    <BrowserRouter>
      <CrawlerProvider>
        <div className="min-h-screen bg-[#0b0d12] text-slate-100">
          <Navbar />
          <main className="mx-auto max-w-7xl px-4 py-6 sm:px-6">
            <Routes>
              <Route path="/" element={<CatalogPage />} />
              <Route path="/games/:slug" element={<GameDetailPage />} />
              <Route path="/monitor" element={<MonitorPage />} />
            </Routes>
          </main>
        </div>
      </CrawlerProvider>
    </BrowserRouter>
  )
}

export default App
