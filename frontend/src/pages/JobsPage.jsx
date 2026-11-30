import { useMemo, useState } from 'react'
import { jobsApi } from '../api/jobs'
import { useAuth } from '../auth/context'
import Alert from '../components/Alert'
import Button from '../components/Button'
import Icon from '../components/Icon'
import Input from '../components/Input'
import JobCard from '../components/jobs/JobCard'
import JobForm from '../components/jobs/JobForm'
import Modal from '../components/Modal'
import Select from '../components/Select'
import useApi from '../hooks/useApi'

// The four tabs. Users see only their own pending and rejected jobs; admins see everyone's
function tabsFor(isAdmin) {
    return [
        { id: 'open', label: 'Open' },
        { id: 'closed', label: 'Closed' },
        { id: 'pending', label: isAdmin ? 'Pending review' : 'My pending' },
        { id: 'rejected', label: isAdmin ? 'Rejected' : 'My rejected' },
    ]
}

// What an empty tab says
const EMPTY = {
    open: ['No open jobs yet', 'Saw an opening? Share it with "Add a job".'],
    closed: ['No closed jobs', 'Jobs close 30 days after approval, or when an admin closes them.'],
    pending: ['Nothing waiting', 'Jobs wait here until an admin checks them.'],
    rejected: ['No rejected jobs', 'If an admin rejects a job, it shows here with the reason.'],
}

export default function JobsPage() {
    const { user } = useAuth()
    const isAdmin = user?.role === 'admin'
    const [tab, setTab] = useState('open')
    const [notice, setNotice] = useState('')
    // The add / edit popup: null = closed, { job: null } = add, { job } = edit that job
    const [formFor, setFormFor] = useState(null)
    // Goes up after every change, so the list below loads again
    const [version, setVersion] = useState(0)

    function changeTab(id) {
        setNotice('')
        setTab(id)
    }

    function openForm(job = null) {
        setNotice('')
        setFormFor({ job })
    }

    // After a save: close the popup, say what happened and show the tab the job is now in
    function handleSaved(saved) {
        const editing = Boolean(formFor.job)
        setFormFor(null)
        if (editing) {
            setNotice('Changes saved.')
        } else if (saved.status === 'pending') {
            setNotice('Sent for review. It shows under "My pending" until an admin checks it.')
            setTab('pending')
        } else {
            setNotice('Job published. Everyone can see it now.')
            setTab('open')
        }
        setVersion((v) => v + 1)
    }

    return (
        <div className="flex flex-col gap-5">
            <div className="flex flex-wrap items-end justify-between gap-3">
                <div>
                    <h2 className="font-display text-[22px] font-bold text-brand-ink sm:text-[26px]">Job openings</h2>
                    <p className="mt-0.5 text-muted">
                        {isAdmin
                            ? 'You see every job and decide which ones go live.'
                            : 'Openings shared by everyone. Pick one and email the HRs at that company.'}
                    </p>
                </div>
                <Button onClick={() => openForm()}>
                    <Icon name="plus" />
                    Add a job
                </Button>
            </div>

            <div role="tablist" aria-label="Which jobs" className="flex flex-wrap gap-x-6 border-b border-line">
                {tabsFor(isAdmin).map((t) => (
                    <button
                        key={t.id}
                        type="button"
                        role="tab"
                        aria-selected={tab === t.id}
                        onClick={() => changeTab(t.id)}
                        className={`-mb-px min-h-11 border-b-2 px-1 text-sm font-semibold ${
                            tab === t.id ? 'border-primary text-brand-ink' : 'border-transparent text-muted hover:text-fg'
                        }`}
                    >
                        {t.label}
                    </button>
                ))}
            </div>

                        <Alert tone="success">{notice}</Alert>

            {/* key: a new tab, or a change, mounts a fresh list, which loads that tab's jobs */}
            <JobsTab key={`${tab}-${version}`} status={tab} />

            <Modal
                open={Boolean(formFor)}
                onClose={() => setFormFor(null)}
                title={formFor?.job ? 'Edit job' : 'Add a job'}
                description={formFor?.job ? undefined : 'Saw an opening? Share it with everyone.'}
            >
                <JobForm job={formFor?.job} isAdmin={isAdmin} onSaved={handleSaved} onCancel={() => setFormFor(null)} />
            </Modal>
        </div>
    )
}

// One tab: loads its jobs, then search and a company filter work on them in the browser
function JobsTab({ status }) {
    const jobs = useApi(() => jobsApi.list(status))
    const [search, setSearch] = useState('')
    const [company, setCompany] = useState('')

    const all = useMemo(() => jobs.data ?? [], [jobs.data])
    const companies = useMemo(() => [...new Set(all.map((j) => j.company))].sort((a, b) => a.localeCompare(b)), [all])
    const matches = useMemo(() => {
        const words = search.trim().toLowerCase()
        return all.filter((j) => {
            if (company && j.company !== company) return false
            if (!words) return true
            return [j.title, j.company, j.location, j.experience].join(' ').toLowerCase().includes(words)
        })
    }, [all, search, company])

    if (jobs.error) {
        return (
            <div className="flex flex-col items-start gap-3">
                <Alert>Couldn't load jobs. {jobs.error}</Alert>
                <Button variant="secondary" onClick={jobs.reload}>Try again</Button>
            </div>
        )
    }

    const [emptyTitle, emptyText] = EMPTY[status]

    return (
        <>
            <div className="flex flex-col gap-2.5 sm:flex-row">
                <label className="relative min-w-0 flex-1">
                    <span className="pointer-events-none absolute inset-y-0 left-3 flex items-center text-muted">
                        <Icon name="search" />
                    </span>
                    <Input
                        type="search"
                        value={search}
                        onChange={(e) => setSearch(e.target.value)}
                        placeholder="Search title, company or location"
                        aria-label="Search jobs"
                        className="pl-10"
                    />
                </label>
                <Select
                    value={company}
                    onChange={(e) => setCompany(e.target.value)}
                    aria-label="Filter by company"
                    className="sm:w-56"
                    disabled={!jobs.data}
                >
                    <option value="">All companies</option>
                    {companies.map((name) => (
                        <option key={name} value={name}>{name}</option>
                    ))}
                </Select>
            </div>

            {jobs.loading ? (
                <p className="text-muted">Loading jobs…</p>
            ) : all.length === 0 ? (
                <EmptyState title={emptyTitle} text={emptyText} />
            ) : matches.length === 0 ? (
                <EmptyState title="No jobs match" text="Try other words or another company." />
            ) : (
                <div className="flex flex-col gap-3">
                    {matches.map((job) => (
                        <JobCard key={job.id} job={job} />
                    ))}
                </div>
            )}
        </>
    )
}

function EmptyState({ title, text }) {
    return (
        <div className="flex flex-col items-center gap-1 rounded-xl border border-line bg-surface px-5 py-12 text-center">
            <span className="mb-2 grid size-11 place-items-center rounded-full bg-surface-2 text-muted">
                <Icon name="briefcase" className="size-5" />
            </span>
            <p className="font-semibold">{title}</p>
            <p className="text-[13px] text-muted">{text}</p>
        </div>
    )
}