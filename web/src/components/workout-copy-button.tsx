import { useRef, useState } from 'react'
import { Copy } from 'lucide-react'
import type { Workout } from '@/lib/tracking'
import { workoutText } from '@/lib/progress'
import { TrackingDialog } from '@/pages/tracking/dialog'

export default function WorkoutCopyButton({ workout, title }: { workout: Workout; title?: string }) {
  const [copied, setCopied] = useState(false)
  const [manualCopy, setManualCopy] = useState(false)
  const textArea = useRef<HTMLTextAreaElement>(null)
  const text = workoutText(workout, title)

  return <div className="workout-copy">
    <button type="button" onClick={async () => {
      try {
        await navigator.clipboard.writeText(text)
        setCopied(true)
      } catch {
        setCopied(false)
        setManualCopy(true)
      }
    }}><Copy size={16} aria-hidden="true" />Copy workout</button>
    {copied && <small role="status">Workout copied</small>}
    {manualCopy && <TrackingDialog title="Copy entire workout" onClose={() => setManualCopy(false)}>
      <h2>Copy entire workout</h2>
      <p>Select the text below, copy it, and paste it into your other app.</p>
      <textarea ref={textArea} autoFocus aria-label="Workout text to copy" readOnly value={text} rows={14} onFocus={event => event.target.select()} />
      <div className="track-row">
        <button type="button" onClick={() => { textArea.current?.focus(); textArea.current?.select() }}>Select all text</button>
        <button type="button" onClick={() => setManualCopy(false)}>Close</button>
      </div>
    </TrackingDialog>}
  </div>
}
