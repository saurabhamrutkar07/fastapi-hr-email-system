import { useEffect, useState } from 'react'
import { getErrorMessage } from '../../api/client'
import { draftsApi } from '../../api/drafts'
import Alert from '../Alert'
import Button from '../Button'
import DraftView from './DraftView'

const POLL_MS = 4000                                // how often to ask "is it written yet?" (a draft takes 2-4 minutes)
const WAITING = ['queued', 'processing']            // the statuses that mean "not ready yet"

// "Write this email with AI" on the Send page, for one job: asks the laptop AI for a draft
// from my active resume, waits for it, then shows it. onUse(template): the template it was saved as.
export default function AiDraft({job, onUse}) {
    const [draft, setDraft] = useState(null)        // the latest answer from the server
    const [error, setError] = useState('')
    const [asking, setAsking] = useState(false)
    const waiting = Boolean(draft) && WAITING.includes(draft.status)

    // The button: queue a draft (400 without a resume, 409 until the AI has read the job and resume)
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
                        {error && draft ? 'Try again' : draft ? 'Write another' : 'Write with AI'}
                    </Button>
                )}
            </div>

            <Alert>{error}</Alert>

            {waiting && !error && (
                <p role="status" className="flex items-center gap-2 text-[13.5px] text-muted">
                    <span className="size-4 animate-spin rounded-full border-2 border-current border-r-transparent" aria-hidden="true" />
                    The AI is writing it on your laptop… this takes 2–4 minutes. If nothing happens for 10 minutes, check that the laptop worker is on.
                </p>
            )}
            {draft?.status === 'failed' && <Alert>The AI couldn’t write it: {draft.error}</Alert>}
            {draft?.status === 'done' && <DraftView key={draft.id} draft={draft} job={job} onUse={onUse} />}
        </section>
    )
    
    }