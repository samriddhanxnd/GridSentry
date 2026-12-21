import { Panel } from '../components/ui/Panel'
import { useApp } from '../state'

export function Settings() {
  const { settings, updateSettings } = useApp()
  const field = 'w-full rounded-md border border-line bg-raised px-3 py-2 text-sm'
  const check = 'flex items-center justify-between gap-4 text-sm'
  return (
    <Panel title="Settings" aside="Changes save automatically in this browser" className="max-w-xl">
      <div className="space-y-6">
        <label className="block text-sm">Operator name
          <input className={`${field} mt-2`} value={settings.operator} onChange={e => updateSettings({ operator: e.target.value })} placeholder="Operator" /></label>
        <label className="block text-sm">Playback speed
          <select className={`${field} mt-2`} value={settings.speedMs} onChange={e => updateSettings({ speedMs: +e.target.value })}>
            <option value={1500}>Slow (15 simulated min every 1.5 s)</option>
            <option value={900}>Normal (15 simulated min every 0.9 s)</option>
            <option value={400}>Fast (15 simulated min every 0.4 s)</option>
          </select></label>
        <label className={check}>Show resource labels on highlighted edges
          <input type="checkbox" className="size-5 accent-[#5b9dff]" checked={settings.showLabels} onChange={e => updateSettings({ showLabels: e.target.checked })} /></label>
        <label className={check}>Animate failing dependency links
          <input type="checkbox" className="size-5 accent-[#5b9dff]" checked={settings.motion} onChange={e => updateSettings({ motion: e.target.checked })} /></label>
      </div>
    </Panel>
  )
}
