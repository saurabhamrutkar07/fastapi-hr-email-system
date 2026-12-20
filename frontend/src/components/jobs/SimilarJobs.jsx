import { jobsApi } from '../../api/jobs'
import useApi from '../../hooks/useApi'

// The same words as the label on a job card (the API sends the raw status)
const STATUS_TEXT = { approved: 'open', pending: 'waiting for review', closed: 'closed' }

// For an admin reviewing a pending job: saved jobs at the same company whose JD is close
// (pgvector, the laptop worker's vectors). Shows nothing until this job has a vector,
// or when nothing is close: it's a hint, the admin still decides.
export default function SimilarJobs({ jobId }) {
    const similar = useApi(() => jobsApi.similar(jobId))
    if (similar.loading || similar.error || !similar.data.length) return null
    return (
        <div className="rounded-lg bg-warn-soft px-3 py-2 text-[13px] text-warn-text">
            <p className="font-semibold">Similar jobs at this company</p>
            <ul className="mt-1 flex flex-col gap-0.5">
                {similar.data.map((s) => (
                    <li key={s.job_id}>
                        #{s.job_id} {s.title}{s.location && ` · ${s.location}`} · {STATUS_TEXT[s.status] ?? s.status} ·{Math.round(s.similarity * 100)}% alike
                    </li>
                ))}
            </ul>
        </div>
    )
}