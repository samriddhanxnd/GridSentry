import { toneOf, tones } from '../../lib'
import type { NodePrediction } from '../../types'

export function edgeLook(source: NodePrediction, target: NodePrediction) {
  const s = toneOf(source), t = toneOf(target)
  if (source.status === 'FAILED') {
    // The dependent is still fine, so a redundant provider is covering for this one.
    if (t === 'ok') return { color: '#66789a', width: 1.5, dash: '3 5', animated: false, state: 'covered' }
    if (target.status === 'FAILED') return { color: tones[t].hex, width: 2.5, dash: undefined, animated: false, state: 'broken' }
    return { color: tones[t].hex, width: 2.5, dash: '7 5', animated: true, state: 'cascading' }
  }
  if (s !== 'ok') return { color: tones[s].hex, width: 1.75, dash: '7 5', animated: true, state: 'threatened' }
  if (t === 'repair' || t === 'down') return { color: tones[t].hex, width: 1.5, dash: '3 5', animated: false, state: 'idle' }
  return { color: '#3d5a8a', width: 1.5, dash: undefined, animated: false, state: 'healthy' }
}
