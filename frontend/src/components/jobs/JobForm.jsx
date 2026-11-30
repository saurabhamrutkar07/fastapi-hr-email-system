import { useState } from 'react'
import { getErrorMessage } from '../../api/client'
import { jobsApi } from '../../api/jobs'
import Alert from '../Alert'
import Button from '../Button'
import Field from '../Field'
import Input from '../Input'
import Textarea from '../Textarea'

const MAX_JD = 20000

// Form values for a new job, or for editing one
function startingValues(job) {
    return {
        company: job?.company ?? '',
        title: job?.title ?? '',
        location: job?.location ?? '',
        experience: job?.experience ?? '',
        source_url: job?.source_url ?? '',
        description: job?.description ?? '',
    }
}

// The same limits the backend checks (app/schemas/jobs.py), so most mistakes show before sending
function validate(form) {
    const errors = {}
    if (!form.company.trim()) errors.company = 'Enter the company name.'
    else if (form.company.trim().length > 150) errors.company = 'Keep the company under 150 characters.'
    if (form.title.trim().length < 2) errors.title = 'Enter the job title (at least 2 letters).'
    else if (form.title.trim().length > 200) errors.title = 'Keep the title under 200 characters.'
    if (form.location.trim().length > 100) errors.location = 'Keep the location under 100 characters.'
    if (form.experience.trim().length > 50) errors.experience = 'Keep this under 50 characters.'
    const link = form.source_url.trim()
    if (link && !/^https?:\/\/\S+\.\S+/i.test(link)) errors.source_url = 'Use a full web link that starts with https://'
    if (form.description.length > MAX_JD) errors.description = `Keep the JD under ${MAX_JD.toLocaleString('en-IN')} characters.`
    return errors
}

// The body the backend expects: empty boxes become null
function toPayload(form) {
    const clean = (value) => value.trim() || null
    return {
        company_name: form.company.trim(),
        title: form.title.trim(),
        location: clean(form.location),
        experience: clean(form.experience),
        source_url: clean(form.source_url),
        description: clean(form.description),
    }
}

/*
    Add a job, or edit one when `job` is given.
    An admin's new job goes live at once, so the admin confirms it first.
    Calls onSaved(job) with the saved job from the backend.
*/
export default function JobForm({ job, isAdmin, onSaved, onCancel }) {
    const [form, setForm] = useState(() => startingValues(job))
    const [fieldErrors, setFieldErrors] = useState({})
    const [error, setError] = useState('')
    const [saving, setSaving] = useState(false)
    const [confirming, setConfirming] = useState(false)   // the admin's "Publish this job now?" step

    function edit(key, value) {
        setForm((prev) => ({ ...prev, [key]: value }))
        setFieldErrors((prev) => ({ ...prev, [key]: undefined }))
    }

    function handleSubmit(event) {
        event.preventDefault()
        const errors = validate(form)
        setFieldErrors(errors)
        if (Object.keys(errors).length > 0) return
        if (isAdmin && !job) setConfirming(true)   // ask first, save on "Publish"
        else save()
    }

    async function save() {
        setError('')
        setSaving(true)
        try {
            const payload = toPayload(form)
            onSaved(job ? await jobsApi.update(job.id, payload) : await jobsApi.add(payload))
        } catch (err) {
            setError(getErrorMessage(err))
            setConfirming(false)
            setSaving(false)
        }
    }

    if (confirming) {
        return (
            <>
                <div className="flex flex-col gap-3 px-5 py-4">
                    <p className="font-semibold">Publish this job now?</p>
                    <p>
                        <strong>{form.title.trim()}</strong> at <strong>{form.company.trim()}</strong> will skip review and
                        be visible to every user right away. It closes by itself in 30 days.
                    </p>
                </div>
                <div className="flex justify-end gap-2 border-t border-line px-5 py-4">
                    <Button type="button" variant="secondary" onClick={() => setConfirming(false)} disabled={saving}>
                        Go back
                    </Button>
                    <Button type="button" loading={saving} onClick={save}>
                        Publish
                    </Button>
                </div>
            </>
        )
    }

    return (
        <form onSubmit={handleSubmit} noValidate>
            <div className="flex flex-col gap-4 px-5 py-4">
                <Alert>{error}</Alert>
                {!isAdmin && !job && (
                    <Alert tone="info">An admin checks every job before others see it. Until then you can still edit or delete it.</Alert>
                )}

                <div className="grid gap-4 sm:grid-cols-2">
                    <Field id="job-company" label="Company *" error={fieldErrors.company}>
                        <Input id="job-company" value={form.company} onChange={(e) => edit('company', e.target.value)}
                            aria-invalid={Boolean(fieldErrors.company)} placeholder="Zoho" />
                    </Field>
                    <Field id="job-title" label="Job title *" error={fieldErrors.title}>
                        <Input id="job-title" value={form.title} onChange={(e) => edit('title', e.target.value)}
                            aria-invalid={Boolean(fieldErrors.title)} placeholder="Python Developer" />
                    </Field>
                    <Field id="job-location" label="Location" error={fieldErrors.location}>
                        <Input id="job-location" value={form.location} onChange={(e) => edit('location', e.target.value)}
                            aria-invalid={Boolean(fieldErrors.location)} placeholder="Pune, Remote" />
                    </Field>
                    <Field id="job-experience" label="Experience" error={fieldErrors.experience}>
                        <Input id="job-experience" value={form.experience} onChange={(e) => edit('experience', e.target.value)}
                            aria-invalid={Boolean(fieldErrors.experience)} placeholder="2-4 years" />
                    </Field>
                </div>

                <Field id="job-link" label="Link to the post" hint="A full web link that starts with https://" error={fieldErrors.source_url}>
                    <Input id="job-link" type="url" value={form.source_url} onChange={(e) => edit('source_url', e.target.value)}
                        aria-invalid={Boolean(fieldErrors.source_url)} placeholder="https://www.linkedin.com/jobs/view/..." />
                </Field>

                <Field id="job-jd" label="Job description"
                    hint={`${form.description.length.toLocaleString('en-IN')} / ${MAX_JD.toLocaleString('en-IN')}`}
                    error={fieldErrors.description}>
                    <Textarea id="job-jd" rows={6} value={form.description} onChange={(e) => edit('description', e.target.value)}
                        aria-invalid={Boolean(fieldErrors.description)} placeholder="Paste the JD here" />
                </Field>
            </div>

            <div className="flex flex-wrap items-center justify-between gap-2 border-t border-line px-5 py-4">
                <span className="text-xs text-muted">{isAdmin ? 'Your jobs go live after you confirm.' : 'You can add 20 jobs a day.'}</span>
                <div className="flex gap-2">
                    <Button type="button" variant="secondary" onClick={onCancel}>Cancel</Button>
                    <Button type="submit" loading={saving}>
                        {job ? 'Save changes' : isAdmin ? 'Publish…' : 'Send for review'}
                    </Button>
                </div>
            </div>
        </form>
    )
}