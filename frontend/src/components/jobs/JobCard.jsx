import { useState } from 'react'
import { Link } from 'react-router'
import { getErrorMessage } from '../../api/client'
import { ButtonLink } from '../Button'
import Icon from '../Icon'
import SimilarJobs from './SimilarJobs'
import JobMatch from './JobMatch'
import { APPLICATION_STATUSES, statusInfo } from './applicationStatus'
const DAY = 24 * 60 * 60 * 1000

// "today", "yesterday", "4 days ago"
function ago(date) {
    const days = Math.floor((Date.now() - new Date(date)) / DAY)
    if (days <= 0) return 'today'
    if (days === 1) return 'yesterday'
    return `${days} days ago`
}

// "Zoho" -> "ZO", "Tata Consultancy Services" -> "TC"
function initials(company) {
    const words = company.split(/\s+/).filter(Boolean)
    const letters = words.length > 1 ? words[0][0] + words[1][0] : company.slice(0, 2)
    return letters.toUpperCase()
}

const AMBER = { tone: 'bg-warn-soft text-warn-text', dot: 'bg-warn' }

// The coloured label: green while open, amber in its last 3 days and while it waits for review
function statusLabel(job) {
    if (job.status === 'approved') {
        const left = Math.max(1, Math.ceil((new Date(job.expires_at) - Date.now()) / DAY))
        if (left <= 3) return { text: `Open · closes in ${left} day${left === 1 ? '' : 's'}`, ...AMBER }
        return { text: `Open · ${left} days left`, tone: 'bg-ok-soft text-ok-text', dot: 'bg-ok' }
    }
    return {
        pending: { text: 'Waiting for review', ...AMBER },
        rejected: { text: 'Rejected', tone: 'bg-err-soft text-err-text', dot: 'bg-err' },
        closed: { text: 'Closed', tone: 'bg-surface-2 text-muted', dot: 'bg-muted' },
    }[job.status]
}

// "1 HR", "6 HRs"
const hrs = (n) => `${n} HR${n === 1 ? '' : 's'}`

// Open jobs only: the button to email the company's HRs, how many I already emailed, or why there is no button
function EmailRow({ job, canAddHr }) {
    if (job.status !== 'approved') return null
    const total = job.hr_count
    const done = Math.min(job.emailed_count, total)   // an HR who moved to another company still counts as emailed
    const left = total - done 

    if (total === 0){
        return(
            <p className="text-[13px] text-muted">
                No HRs saved at {job.company} yet.{' '}
                {canAddHr && <Link to="/contacts" className="font-semibold text-link hover:underline">Add an HR</Link>}
            </p>   
        )
    }
    return (
        <div className="flex flex-wrap items-center gap-3">
            {left > 0 && (
                <ButtonLink to={`/send?job=${job.id}`}>
                    <Icon name="send" />
                    {done > 0 ? `Email ${left} more` : `Email ${hrs(total)} at ${job.company}`}
                </ButtonLink>
            )}
            {done > 0 && (
                <span className="text-[13px] font-semibold text-ok-text">
                    ✓ Emailed {left > 0 ? `${done} of ${hrs(total)}` : `all ${hrs(total)}`}
                </span>
            )}
        </div>
    )
}

// My application status for an approved or closed job: pick one, change it, or stop tracking.
// `onChange(job, value)` saves it ('' = stop tracking); a failure shows under the box.
function StatusPicker({ job, onChange }) {
    const [saving, setSaving] = useState(false)
    const [error, setError] = useState('')
    if (!onChange || !['approved', 'closed'].includes(job.status)) return null

    async function pick(event) {
        setSaving(true)
        setError('')
        try {
            await onChange(job, event.target.value)
        } catch (err) {
            setError(getErrorMessage(err))
        } finally {
            setSaving(false)
        }
    }

    const tone = statusInfo(job.my_status)?.tone ?? 'bg-surface text-muted'
    return (
        <div className="flex flex-col gap-1">
            <select
                value={job.my_status ?? ''}
                onChange={pick}
                disabled={saving}
                aria-label={`My application status for ${job.title}`}
                className={`min-h-10 rounded-lg border border-line px-3 text-sm font-semibold outline-none focus:border-primary focus:ring-3 focus:ring-primary-soft disabled:opacity-60 ${tone}`}
            >
                <option value="">{job.my_status ? 'Stop tracking' : 'Track this job…'}</option>
                {APPLICATION_STATUSES.map((s) => (
                    <option key={s.value} value={s.value}>{s.label}</option>
                ))}
            </select>
            {error && <span role="alert" className="max-w-48 text-xs text-err-text">{error}</span>}
        </div>
    )
}

// Admins only: "3 tracking", which opens the list of who and where they are
function Trackers({ trackers }) {
    const [open, setOpen] = useState(false)
    if (!trackers?.length) return null
    return (
        <div className="text-[13px]">
            <button type="button" onClick={() => setOpen(!open)} aria-expanded={open} className="font-semibold text-link hover:underline">
                {trackers.length} tracking {open ? '▴' : '▾'}
            </button>
            {open && (
                <ul className="mt-1 flex flex-wrap gap-1.5">
                    {trackers.map((t, i) => (
                        <li key={i} className={`rounded-full px-2.5 py-0.5 text-xs font-semibold ${statusInfo(t.status)?.tone}`}>
                            {t.name}: {statusInfo(t.status)?.label}
                        </li>
                    ))}
                </ul>
            )}
        </div>
    )
}
// One job. `actions` are the buttons on the right (edit, approve...), given by the page.
// `canAddHr`: show the "Add an HR" link when the company has none (admins only).
// `showSimilar`: list saved jobs like this one (an admin reviewing a pending job)
// `onStatusChange`: saves my application status (see StatusPicker)
export default function JobCard({ job, actions, canAddHr, showSimilar, onStatusChange }) {
    const [showJd, setShowJd] = useState(false)
    const status = statusLabel(job)
    const details = [job.company, job.location, job.experience, `added ${ago(job.created_at)}`].filter(Boolean).join(' · ')

    return (
        <article className="flex flex-wrap items-start gap-4 rounded-xl border border-line bg-surface px-5 py-4">
            <span aria-hidden="true" className="grid size-11 shrink-0 place-items-center rounded-lg bg-brand-soft font-bold text-brand-ink">
                {initials(job.company)}
            </span>

            <div className="flex min-w-0 flex-[1_1_300px] flex-col gap-1.5">
                <div className="flex flex-wrap items-center gap-2">
                    <h3 className="text-base font-bold">{job.title}</h3>
                    <span className={`inline-flex items-center gap-1.5 rounded-full px-2.5 py-0.5 text-xs font-semibold ${status.tone}`}>
                        <i className={`size-1.5 rounded-full ${status.dot}`} />
                        {status.text}
                    </span>
                    {job.submitted_by_me && <span className="text-xs font-semibold text-muted">Added by you</span>}
                </div>
                <p className="text-[13px] text-muted">{details}</p>

                {job.status === 'rejected' && job.reject_reason && (
                    <p className="rounded-lg bg-err-soft px-3 py-2 text-[13px] text-err-text">
                        <strong>Reason:</strong> {job.reject_reason}
                    </p>
                )}
                {showSimilar && <SimilarJobs jobId={job.id} />}
                {job.status === 'approved' && <JobMatch jobId={job.id} />}
                {/* The JD: two lines until opened. React shows it as plain text, never as HTML */}
                {job.description && (
                    <p className={showJd ? 'whitespace-pre-line text-sm leading-relaxed' : 'line-clamp-2 text-sm text-muted'}>
                        {job.description}
                    </p>
                )}

                <div className="flex flex-wrap gap-4 text-sm font-semibold">
                    {job.description && (
                        <button type="button" onClick={() => setShowJd(!showJd)} aria-expanded={showJd} className="text-link hover:underline">
                            {showJd ? 'Hide JD' : 'Read full JD'}
                        </button>
                    )}
                    {job.source_url && (
                        <a href={job.source_url} target="_blank" rel="noopener noreferrer" className="text-link hover:underline">
                            Where it was posted ↗
                        </a>
                    )}
                </div>
                <EmailRow job={job} canAddHr={canAddHr} />
                <Trackers trackers={job.trackers} />
            </div>

            <div className="flex flex-wrap items-start gap-2">
                <StatusPicker job={job} onChange={onStatusChange} />
                {actions}
            </div>
        </article>
    )
}