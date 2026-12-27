import { useEffect, useState } from 'react'
import { getErrorMessage } from '../../api/client'
import { aiApi } from '../../api/ai'
import { draftsApi } from '../../api/drafts'
import useApi from '../../hooks/useApi'
import AiConsentCard from '../AiConsentCard'
import Alert from '../Alert'
import Button from '../Button'
import DraftView from './DraftView'

const POLL_MS = 4000                                // how often to ask "is it written yet?" (the server takes ~10 seconds)
const WAITING = ['queued', 'processing']            // the statuses that mean "not ready yet"

// "Write this email with AI" on the Send page, for one job: asks the server's AI for a draft
// from my active resume, waits for it, then shows it. onUse(template): the template it was saved as.
// onReady(id | null): a written draft is on screen that hasn't been used yet (null once used or gone).
// Hidden while an admin has switched AI off.
export default function AiDraft({job, onUse, onReady}) {
    const ai = useApi(aiApi.status)
    const consent = useApi(aiApi.consent)          // my yes/no to the AI terms (Step 21 t6)
    const [draft, setDraft] = useState(null)        // the latest answer from the server
    const [error, setError] = useState('')
    const [asking, setAsking] = useState(false)
    const waiting = Boolean(draft) && WAITING.includes(draft.status)

    // The button: queue a draft (400 without a resume, 429 after today's limit, 503 if AI was just switched off)
    async function ask() {
        setAsking(true)
        setError('')
        try{
            setDraft(await draftsApi.request(job.id))
        }catch(err){
            setError(getErrorMessage(err))
        }finally{
            setAsking(false)
        }
    }

    // Coming back to this job: show my last draft again instead of asking the AI for a new one.
    // A waiting one picks up polling by itself (the effect below runs when `draft` is set).
    // null clears the previous job's draft when only the ?job= in the URL changed.
    useEffect(() => {
        draftsApi.latest(job.id)
            .then(setDraft)
            .catch(() => {})                                            // can't read it: the button still works
    }, [job.id])

    // Tell the Send page when a written draft is on screen (it warns before "Review & send")
    const readyId = draft?.status === 'done' ? draft.id : null
    useEffect(() => { onReady?.(readyId) }, [readyId, onReady])

    // Polling: while the draft waits, ask again after POLL_MS. Every new answer changes `draft`,
    // which runs this again, so it keeps asking until the status is done or failed.
    
    useEffect(() => {
        if (!draft || !WAITING.includes(draft.status)) return
        const timer = setTimeout(async () => {
            try{
            setDraft(await draftsApi.get(draft.id))
            } catch(err){
                setError(getErrorMessage(err))      // stops asking; "Try again" asks for the same draft
            }
        }, POLL_MS)
        return () => clearTimeout(timer)       // page closed before the timer fired -> cancel it
    }, [draft])

    // AI switched off: no box at all (the user writes the email with a template as before).
    // If the status call itself failed, show the box anyway: the server still says 503 when it's off.
    if (ai.loading || ai.data?.enabled === false) return null
    // No yes to the AI terms yet: the terms and an I agree button instead of the draft box
    if (consent.loading) return null
    if (!consent.data?.granted) return <AiConsentCard onAgreed={consent.refresh} />

    return (
        <section className="flex flex-col gap-3 rounded-xl border border-line bg-surface p-4 sm:p-5">
            <div className="flex flex-wrap items-center justify-between gap-3">
                <div>
                    <p className="font-semibold">✨ Write this email with AI</p>
                    <p className="text-[13px] text-muted">
                        From your active resume and this job’s JD. It only uses facts from your resume, but read it before you use it.
                    </p>
                </div>
                {!waiting && (
                    <Button variant="secondary" loading={asking} onClick={ask}>
                        {draft?.status === 'done' ? 'Write another' : draft ? 'Try again' : 'Write with AI'}
                    </Button>
                )}
            </div>

            <Alert>{error}</Alert>

            {waiting && !error && (
                <p role="status" className="flex items-center gap-2 text-[13.5px] text-muted">
                    <span className="size-4 animate-spin rounded-full border-2 border-current border-r-transparent" aria-hidden="true" />
                    The AI is writing it… this usually takes under a minute.
                </p>
            )}
            {draft?.status === 'failed' && <Alert>{draft.error}</Alert>}
            {draft?.status === 'done' && <DraftView key={draft.id} draft={draft} job={job} onUse={(t) => { onReady?.(null); onUse(t) }} />}
        </section>
    )
    
    }