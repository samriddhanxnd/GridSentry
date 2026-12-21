import { Eraser, Pause, Play, RotateCcw } from 'lucide-react'
import { clockLabel } from '../../lib'
import { MAX_MIN, STEP_MIN, useApp } from '../../state'

export function Timeline() {
  const { scenario, mode, setMode, clock, setClock, playing, setPlaying, clearAll, busy } = useApp()
  const btn = 'grid size-9 place-items-center rounded-md border border-line hover:bg-raised coarse:size-11'
  return (
    <div className="flex flex-wrap items-center gap-3 rounded-lg border border-line bg-panel p-3">
      <button className={`${btn} bg-accent text-canvas hover:!bg-accent/85`} aria-label={playing ? 'Pause simulation' : 'Play simulation'}
        onClick={() => { if (!playing && clock >= MAX_MIN) setClock(0); setPlaying(!playing) }}>{playing ? <Pause size={17} /> : <Play size={17} />}</button>
      <button className={btn} aria-label="Restart simulation" title="Back to T+00:00" onClick={() => { setPlaying(false); setClock(0) }}><RotateCcw size={16} /></button>
      <output className="w-20 font-mono text-lg">{clockLabel(clock)}</output>
      <input type="range" aria-label="Simulation time" className="min-w-40 flex-1 accent-[#5b9dff] coarse:h-8" min={0} max={MAX_MIN} step={STEP_MIN} value={clock}
        aria-valuetext={clockLabel(clock)} onChange={e => { setPlaying(false); setClock(+e.target.value) }} />
      <div className="text-xs text-muted">{scenario?.name ?? 'Custom simulation'}</div>
      <div role="group" aria-label="Response mode" className="flex rounded-md border border-line p-0.5 text-xs">
        {([['none', 'Manual dispatch'], ['dispatch', 'Auto-dispatch']] as const).map(([id, label]) => (
          <button key={id} aria-pressed={mode === id} onClick={() => setMode(id)} className={`rounded px-3 py-1.5 coarse:py-2.5 ${mode === id ? 'bg-raised text-ink' : 'text-muted hover:text-ink'}`}>{label}</button>
        ))}
      </div>
      <button className="flex items-center gap-1.5 rounded-md border border-line px-3 py-2 text-xs hover:bg-raised coarse:py-3" disabled={busy} onClick={clearAll}><Eraser size={14} />Clear all failures</button>
    </div>
  )
}
