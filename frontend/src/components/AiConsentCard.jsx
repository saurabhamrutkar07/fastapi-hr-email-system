import { useState } from 'react'
import { aiApi } from '../api/ai'
import { getErrorMessage } from '../api/client'
import Alert from './Alert'
import Button from './Button'

// What the AI terms say (Step 21 t6). Shown before any AI feature until the user agrees,
// on the Send page, the AI Upload page and in Settings. A new wording = a new TERMS_VERSION on the server.
export function AiTerms() {
  return (
    <ul className="list-disc space-y-1 pl-5 text-[13.5px] text-muted">
      <li>Your resume text and job descriptions go to <b>Google Gemini</b> (to write drafts) and <b>Voyage AI</b> (to find the parts that fit a job). Emails, phone numbers, links and your name are removed first.</li>
      <li>What you share in AI Upload (screenshots, PDFs or text) goes to <b>Google Gemini</b> to read the HR’s and the job’s details. Contact details in it are not removed: they are what the AI reads.</li>
      <li>These are free AI plans: the companies may keep what they receive to improve their services.</li>
      <li>You can turn this off any time in Settings. We stop at once and delete the AI data made from your resume; text already sent can’t be called back.</li>
      <li>Without it, everything else still works: resumes, adding HR details yourself, templates, sending and match scores.</li>
    </ul>
  )
}

// "Turn on AI features": the terms and an I agree button. onAgreed(answer) runs after the yes is saved.
export default function AiConsentCard({ onAgreed }) {
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState('')

  async function agree() {
    setSaving(true)
    setError('')
    try {
      onAgreed(await aiApi.agree())
    } catch (err) {
      setError(getErrorMessage(err))
    } finally {
      setSaving(false)
    }
  }

  return (
    <section className="flex flex-col gap-3 rounded-xl border border-line bg-surface p-4 sm:p-5">
      <div>
        <p className="font-semibold">✨ Turn on AI features</p>
        <p className="text-[13px] text-muted">AI drafts and AI Upload need your OK first. Here is what happens:</p>
      </div>
      <AiTerms />
      <Alert>{error}</Alert>
      <div>
        <Button loading={saving} onClick={agree}>I agree, turn on AI</Button>
      </div>
    </section>
  )
}
