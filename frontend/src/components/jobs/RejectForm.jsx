import { useState } from 'react'
import { getErrorMessage } from '../../api/client'
import { jobsApi } from '../../api/jobs'
import Alert from '../Alert'
import Button from '../Button'
import Field from '../Field'
import Textarea from '../Textarea'

// Admin: reject a pending job with a reason. Only the person who added it sees the reason.
export default function RejectForm({ job, onRejected, onCancel }) {
    const [reason, setReason] = useState('')
    const [fieldError, setFieldError] = useState('')
    const [error, setError] = useState('')
    const [saving, setSaving] = useState(false)

    async function handleSubmit(event) {
        event.preventDefault()
        const text = reason.trim()
        if (text.length < 3 || text.length > 300) {
            setFieldError('Write a reason of 3 to 300 characters.')
            return
        }
        setError('')
        setSaving(true)
        try {
            await jobsApi.reject(job.id, text)
            onRejected()
        } catch (err) {
            setError(getErrorMessage(err))
            setSaving(false)
        }
    }

    return (
        <form onSubmit={handleSubmit} noValidate>
            <div className="flex flex-col gap-4 px-5 py-4">
                <Alert>{error}</Alert>
                <p>
                    The person who added <strong>{job.title}</strong> at <strong>{job.company}</strong> will see your
                    reason. Nobody else sees the job.
                </p>
                <Field id="reject-reason" label="Reason *" hint="3 to 300 characters" error={fieldError}>
                    <Textarea id="reject-reason" rows={3} value={reason} aria-invalid={Boolean(fieldError)}
                        onChange={(e) => { setReason(e.target.value); setFieldError('') }}
                        placeholder="The link is broken" />
                </Field>
            </div>
            <div className="flex justify-end gap-2 border-t border-line px-5 py-4">
                <Button type="button" variant="secondary" onClick={onCancel}>Cancel</Button>
                <Button type="submit" variant="danger" loading={saving}>Reject job</Button>
            </div>
        </form>
    )
}