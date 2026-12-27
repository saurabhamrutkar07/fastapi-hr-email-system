import { jobsApi } from '../../api/jobs'
import useApi from '../../hooks/useApi'

// Words and colour for each level. "unknown" is never shown (the JD names too few skills)
const LEVELS = {
    strong: { text: 'Strong fit', tone: 'bg-ok-soft text-ok-text' },
    medium: { text: 'Medium fit', tone: 'bg-warn-soft text-warn-text' },
    weak:   { text: 'Weak fit',   tone: 'bg-err-soft text-err-text' },
}

// How my active resume fits this job: skills the JD asks for vs skills my resume shows.
// The job's skills are read once by the AI (Step 21); until then a basic list finds them,
// and the line says so. My resume never goes to the AI. Shows nothing without a resume (400).
export default function JobMatch({ jobId }) {
    const match = useApi(() => jobsApi.match(jobId))
    if (match.loading || match.error || match.data.level === 'unknown') return null
    const { level, matched, missing, wanted, source } = match.data
    const look = LEVELS[level]
    return (
        <p className={`rounded-lg px-3 py-2 text-[13px] ${look.tone}`}>
            <strong>{look.text}</strong> · {matched.length}/{wanted} skills
            {missing.length > 0 && ` · missing: ${missing.join(', ')}`}
            {source === 'list' && ' · basic skill check'}
        </p>
    )
}