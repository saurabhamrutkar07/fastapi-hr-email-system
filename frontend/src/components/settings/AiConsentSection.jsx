import { useState } from 'react'
import { aiApi } from '../../api/ai'
import { getErrorMessage } from '../../api/client'
import useApi from '../../hooks/useApi'
import { formatDateTime } from '../../utils/format'
import { AiTerms } from '../AiConsentCard'
import Alert from '../Alert'
import Button from '../Button'
import Section from './Section'

/*
    Every user: my yes/no to the AI terms (Step 21 t6). Turning it off is as easy as turning it on:
    the server stops my waiting drafts and deletes my resume vectors. Each change is a new row in
    the server's consent log, so it can always show when I said yes or no.
*/
export default function AiConsentSection() {
  const consent = useApi(aiApi.consent)
  const [answer, setAnswer] = useState(null)          // null = not changed here yet, show what the server said
  const [error, setError] = useState('')
  const [saving, setSaving] = useState(false)

  const shown = answer ?? consent.data
  const on = Boolean(shown?.granted)

  async function flip() {
    setSaving(true)
    setError('')
    try {
      setAnswer(await (on ? aiApi.withdraw() : aiApi.agree()))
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
      title="AI features"
      description="AI drafts and AI Upload. Your choice, and you can change it any time."
      aside={consent.loading ? null : badge}
    >
      <div className="flex flex-col gap-3 px-4 py-4 sm:px-5">
        <Alert>{error || consent.error}</Alert>
        <AiTerms />
        <div className="flex flex-wrap items-center justify-between gap-3">
          <p className="text-[13.5px] text-muted">
            {on ? 'On.' : 'Off.'}
            {shown?.answered_at && ` You last changed this on ${formatDateTime(shown.answered_at)}.`}
          </p>
          <Button variant={on ? 'secondary' : 'primary'} loading={saving} disabled={consent.loading} onClick={flip}>
            {on ? 'Turn off and delete my AI data' : 'I agree, turn on AI'}
          </Button>
        </div>
      </div>
    </Section>
  )
}
