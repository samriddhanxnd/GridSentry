import { Suspense, lazy, useEffect } from 'react'
import { AskGridSentry } from './components/ai/AskGridSentry'
import { AiProvider } from './components/ai/store'
import { ErrorBoundary } from './components/layout/ErrorBoundary'
import { OfflineBanner } from './components/layout/OfflineBanner'
import { NotifyProvider } from './components/notify/store'
import { Toasts } from './components/notify/Toasts'
import { Header } from './components/layout/Header'
import { Sidebar } from './components/layout/Sidebar'
import { AppProvider, useApp } from './state'

// Each page is its own chunk, so the first screen does not download the graph and chart libraries for pages not yet opened.
const page = <K extends string>(load: () => Promise<Record<K, React.ComponentType>>, name: K) => lazy(() => load().then(m => ({ default: m[name] })))
const Crews = page(() => import('./pages/Crews'), 'Crews')
const History = page(() => import('./pages/History'), 'History')
const Network = page(() => import('./pages/Network'), 'Network')
const Overview = page(() => import('./pages/Overview'), 'Overview')
const Settings = page(() => import('./pages/Settings'), 'Settings')
const Simulation = page(() => import('./pages/Simulation'), 'Simulation')

const titles = { overview: 'Overview', network: 'Infrastructure Network', simulation: 'Failure Simulation', crews: 'Crew Dispatcher', history: 'Incident History', settings: 'Settings' }
const views = { overview: Overview, network: Network, simulation: Simulation, crews: Crews, history: History, settings: Settings }

function Shell() {
  const { page, snapshot } = useApp()
  const View = views[page]
  useEffect(() => { document.title = `${titles[page]} | GridSentry` }, [page])
  return (
    <div className="flex min-h-screen flex-col">
      <Header />
      <OfflineBanner />
      <div className="flex flex-1 flex-col md:flex-row">
        <Sidebar />
        <main className="min-w-0 flex-1 space-y-4 p-4 pb-20">
          <h1 className="sr-only">{titles[page]}</h1>
          <ErrorBoundary resetKey={page}><Suspense fallback={<div role="status" className="p-6 text-sm text-muted">Loading page…</div>}><View /></Suspense></ErrorBoundary>
          <p className="pt-2 text-xs text-muted">{snapshot.disclaimer}</p>
        </main>
      </div>
      <AskGridSentry />
      <Toasts />
    </div>
  )
}

export default function App() {
  return <AppProvider><AiProvider><NotifyProvider><Shell /></NotifyProvider></AiProvider></AppProvider>
}
