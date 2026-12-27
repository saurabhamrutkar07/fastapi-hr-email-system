import { useState } from 'react'
import { aiApi } from '../../api/ai'
import { getErrorMessage } from '../../api/client'
import useApi from '../../hooks/useApi'
import Alert from '../Alert'
import Button from '../Button'
import Section from './Section'

/*
    Admins only: the AI switch (Step 20 t8). Off = nobody gets AI drafts (the box is hidden on
    the Send page) and no new vectors are made, until it's turned back on. Use it if the free
    Gemini or Voyage limit runs out, or if the AI starts writing something wrong.
*/
export default function AiSwitchSection() {
  const status = useApi(aiApi.status)
  const [enabled, setEnabled] = useState(null)        // null = not changed yet, show what the server said
  const [error, setError] = useState('')
  const [saving, setSaving] = useState(false)

  const on = enabled ?? status.data?.enabled ?? true

  async function flip() {
    setSaving(true)
    setError('')
    try {
      const saved = await aiApi.set(!on)
      setEnabled(saved.enabled)
    } catch (err) {
      setError(getErrorMessage(err))
    } finally {
      setSaving(false)
    }
  }

  const badge = on ? (
    <span className="rounded-full bg-ok-soft px-2.5 py-0.5 text-[12px] font-semibold text-ok-text">On</span>
  ) : (
    <span className="rounded-full bg-surface-2 px-2.5 py-0.5 text-[12px] font-semibold text-muted">Off</span>
  )

  return (
    <Section
      title="Cloud AI (admin)"
      description="For everyone: Gemini writes drafts, reads AI Uploads and lists job skills; Voyage reads jobs and resumes. Turn it off if a free limit runs out or something looks wrong."
      aside={status.loading ? null : badge}
    >
      <div className="flex flex-col gap-3 px-4 py-4 sm:px-5">
        <Alert>{error || status.error}</Alert>
        <div className="flex flex-wrap items-center justify-between gap-3">
          <p className="text-[13.5px] text-muted">
            {on
              ? 'AI is on: Write with AI on the Send page, and AI Upload reads in seconds.'
              : 'AI is off: no AI drafts or AI Uploads; new vectors and skills wait until you turn it on.'}
          </p>
          <Button variant={on ? 'secondary' : 'primary'} loading={saving} disabled={status.loading} onClick={flip}>
            {on ? 'Turn AI off' : 'Turn AI on'}
          </Button>
        </div>
      </div>
    </Section>
  )
}
