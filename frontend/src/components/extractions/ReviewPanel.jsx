import { useState } from 'react'
import { getErrorMessage } from '../../api/client'
import { extractionsApi } from '../../api/extractions'
import useApi from '../../hooks/useApi'
import Alert from '../Alert'
import Button from '../Button'
import ConfirmDialog from '../ConfirmDialog'
import Field from '../Field'
import Icon from '../Icon'
import Modal from '../Modal'
import Textarea from '../Textarea'

const TAG = {
  new: 'bg-ok-soft text-ok-text',
  merge: 'bg-brand-soft text-brand-ink',
  warn: 'bg-warn-soft text-warn-text',
  skip: 'bg-surface-2 text-muted',
}

function Tag({ tone, children }) {
  return <span className={`shrink-0 rounded-full px-2.5 py-0.5 text-[12px] font-semibold ${TAG[tone]}`}>{children}</span>
}

const plural = (n, word) => `${n} ${word}${n === 1 ? '' : 's'}`

/*
    Admins: what approving this upload would save, and what is already saved, then Approve or Reject.
    The page remounts it (key) after a save, so the preview always matches the saved result.
    onDone(upload, message) gets the upload as the server sent it back.
*/
export default function ReviewPanel({ upload, changed, onDone }) {
  const preview = useApi(() => extractionsApi.preview(upload.id))
  const [acting, setActing] = useState('')     // '', 'approve' or 'reject'

  async function approve() {
    const res = await extractionsApi.approve(upload.id)
    const parts = [`${plural(res.new_contacts, 'new HR')}`, `${res.merged_contacts} merged into saved HRs`]
    if (res.job_id) parts.push(`job #${res.job_id} added`)
    setActing('')
    onDone(res.upload, `Approved: ${parts.join(', ')}.`)
  }

  const p = preview.data
  const saving = p && p.contacts.filter((c) => c.will_save).length
  return (
    <section className="flex flex-col gap-3 rounded-xl border border-primary bg-primary-soft/40 p-4">
      <h3 className="font-display text-base font-bold text-brand-ink">Admin review</h3>
      {preview.error ? (
        <Alert>Couldn’t check what’s already saved. {preview.error}</Alert>
      ) : preview.loading ? (
        <div className="h-20 animate-pulse rounded-lg bg-surface" aria-hidden="true" />
      ) : (
        <ul className="flex flex-col gap-2 text-[13.5px]">
          <li className="flex flex-wrap items-center gap-2">
            <span className="font-semibold">Company:</span> {p.company ?? 'none'}
            {p.company && (p.company_id ? <Tag tone="merge">Already saved</Tag> : <Tag tone="new">New company</Tag>)}
            {p.did_you_mean.map((s) => (
              <Tag key={s.id} tone="warn">Did you mean {s.name}? ({Math.round(s.similarity * 100)}% alike)</Tag>
            ))}
          </li>
          {p.contacts.map((c, index) => (
            <li key={index} className="flex flex-wrap items-center gap-2">
              <span className="font-semibold">HR:</span> {c.name || 'no name'}{c.email && ` · ${c.email}`}
              {!c.will_save ? <Tag tone="skip">Won’t be saved</Tag>
                : c.merges_into ? (
                  <Tag tone="merge">
                    Merges into HR #{c.merges_into} · {c.merges_into_name}{c.merges_into_company && `, ${c.merges_into_company}`}
                  </Tag>
                )
                : <Tag tone="new">New HR</Tag>}
            </li>
          ))}
          {p.job && (
            <li className="flex flex-wrap items-center gap-2">
              <span className="font-semibold">Job:</span> {p.job.title || 'no title'}
              {!p.job.will_save ? <Tag tone="skip">Won’t be saved: needs a company and a title</Tag>
                : p.job.similar_job_id ? <Tag tone="warn">Similar job already open: #{p.job.similar_job_id}</Tag>
                : <Tag tone="new">New job, open for 30 days</Tag>}
            </li>
          )}
        </ul>
      )}

      {changed && <p className="text-[13px] text-warn-text">Save your changes first, so the review matches them.</p>}
      <div className="flex flex-wrap gap-2">
        <Button onClick={() => setActing('approve')} disabled={changed || !p}>
          <Icon name="check" />
          Approve
        </Button>
        {upload.status === 'submitted' && (
          <Button variant="danger" onClick={() => setActing('reject')}>
            <Icon name="x" />
            Reject
          </Button>
        )}
      </div>

      <Modal open={acting === 'approve'} onClose={() => setActing('')} title="Approve this upload?">
        {acting === 'approve' && (
          <ConfirmDialog
            message={`This saves ${plural(saving, 'HR')}${p.job?.will_save ? ' and the job (open for 30 days)' : ''}. Everyone will see them.`}
            note={null}
            variant="primary"
            confirmLabel="Approve"
            onConfirm={approve}
            onCancel={() => setActing('')}
          />
        )}
      </Modal>
      <Modal open={acting === 'reject'} onClose={() => setActing('')} title="Reject this upload?">
        {acting === 'reject' && (
          <RejectUpload
            id={upload.id}
            onRejected={(next) => { setActing(''); onDone(next, 'Rejected. The uploader sees your reason.') }}
            onCancel={() => setActing('')}
          />
        )}
      </Modal>
    </section>
  )
}

function RejectUpload({ id, onRejected, onCancel }) {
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
      onRejected(await extractionsApi.reject(id, text))
    } catch (err) {
      setError(getErrorMessage(err))
      setSaving(false)
    }
  }

  return (
    <form onSubmit={handleSubmit} noValidate>
      <div className="flex flex-col gap-4 px-5 py-4">
        <Alert>{error}</Alert>
        <p>Nothing will be saved, and this can’t be undone. The uploader sees your reason and can upload the post again.</p>
        <Field id="reject-reason" label="Reason *" hint="3 to 300 characters" error={fieldError}>
          <Textarea id="reject-reason" rows={3} value={reason} maxLength={300} aria-invalid={Boolean(fieldError)}
            onChange={(e) => { setReason(e.target.value); setFieldError('') }}
            placeholder="Not a job post" />
        </Field>
      </div>
      <div className="flex justify-end gap-2 border-t border-line px-5 py-4">
        <Button type="button" variant="secondary" onClick={onCancel}>Cancel</Button>
        <Button type="submit" variant="danger" loading={saving}>Reject upload</Button>
      </div>
    </form>
  )
}
