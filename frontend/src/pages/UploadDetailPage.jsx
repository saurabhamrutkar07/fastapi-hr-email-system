import { useState } from 'react'
import { Link, useParams } from 'react-router'
import { getErrorMessage } from '../api/client'
import { extractionsApi } from '../api/extractions'
import { useAuth } from '../auth/context'
import Alert from '../components/Alert'
import Button from '../components/Button'
import ConfirmDialog from '../components/ConfirmDialog'
import Icon from '../components/Icon'
import Modal from '../components/Modal'
import ResultEditor from '../components/extractions/ResultEditor'
import ReviewPanel from '../components/extractions/ReviewPanel'
import { toBody, toForm } from '../components/extractions/resultForm'
import { uploadStatus } from '../components/extractions/uploadStatus'
import useApi from '../hooks/useApi'
import { formatDateTime } from '../utils/format'

// One upload: what was sent, what the AI found; the uploader fixes it, then sends it to an admin or discards it
export default function UploadDetailPage() {
  const { id } = useParams()
  const upload = useApi(() => extractionsApi.get(id))

  if (upload.error) {
    return (
      <div className="flex max-w-3xl flex-col items-start gap-3">
        <BackLink />
        <Alert>Couldn’t load upload #{id}. {upload.error}</Alert>
        <Button variant="secondary" onClick={upload.reload}>
          Try again
        </Button>
      </div>
    )
  }
  if (upload.loading) {
    return <div className="h-64 max-w-3xl animate-pulse rounded-xl border border-line bg-surface" aria-hidden="true" />
  }
  return <UploadDetail initial={upload.data} />
}

function BackLink() {
  return (
    <Link to="/uploads" className="text-[13.5px] font-semibold text-link hover:underline">
      ← AI upload
    </Link>
  )
}

function UploadDetail({ initial }) {
  const { user } = useAuth()
  const isAdmin = user?.role === 'admin'
  const [data, setData] = useState(initial)
  const [form, setForm] = useState(() => toForm(initial.result))
  const [saved, setSaved] = useState(() => JSON.stringify(toForm(initial.result)))
  const [busy, setBusy] = useState('')
  const [notice, setNotice] = useState('')
  const [error, setError] = useState('')
  const [confirmDiscard, setConfirmDiscard] = useState(false)

  const shown = uploadStatus(data.status)
  const mine = data.uploaded_by_me
  // The same rules as the server: the uploader while it's ready to check; an admin also while reviewing
  const canEdit = data.result !== null && (data.status === 'done' || (isAdmin && data.status === 'submitted'))
  const changed = JSON.stringify(form) !== saved
  // An admin reviews what was sent; their own upload they may approve straight away
  const canReview = isAdmin && data.result !== null && (data.status === 'submitted' || (mine && data.status === 'done'))

  function took(next, message) {
    setData(next)
    setForm(toForm(next.result))
    setSaved(JSON.stringify(toForm(next.result)))
    setNotice(message)
  }

  async function run(action, work) {
    setBusy(action)
    setError('')
    setNotice('')
    try {
      await work()
    } catch (err) {
      setError(getErrorMessage(err))
    } finally {
      setBusy('')
    }
  }

  const save = () => run('save', async () => took(await extractionsApi.saveResult(data.id, toBody(form)), 'Changes saved.'))

  // Unsaved fixes are saved first, so the admin sees what's on the screen
  const submit = () => run('submit', async () => {
    if (changed) took(await extractionsApi.saveResult(data.id, toBody(form)), '')
    took(await extractionsApi.submit(data.id), 'Sent. An admin will check it and save the HRs and the job.')
  })

  async function discard() {
    took(await extractionsApi.discard(data.id), 'Discarded. You can upload this post again.')
    setConfirmDiscard(false)
  }

  return (
    <div className="flex max-w-3xl flex-col gap-5">
      <BackLink />
      <div className="flex flex-wrap items-center gap-2">
        <h2 className="font-display text-[22px] font-bold text-brand-ink sm:text-[26px]">Upload #{data.id}</h2>
        <span className={`rounded-full px-2.5 py-0.5 text-[12px] font-semibold ${shown.tone}`}>{shown.label}</span>
        <span className="text-[12.5px] text-muted">
          {formatDateTime(data.created_at)}
          {!mine && ` · by ${data.uploaded_by}`}
        </span>
      </div>

      <Alert tone="success">{notice}</Alert>
      <Alert>{error}</Alert>
      {data.error && <Alert>{data.error}</Alert>}
      {data.reject_reason && <Alert>Rejected: {data.reject_reason}</Alert>}

      <section className="flex flex-col gap-2">
        <h3 className="font-display text-base font-bold text-brand-ink">What was sent</h3>
        {data.files.length > 0 ? (
          <ul className="flex flex-wrap gap-2">
            {data.files.map((file) => (
              <li key={file.url}>
                <a href={file.url} target="_blank" rel="noreferrer"
                  className="inline-flex items-center gap-1.5 rounded-lg border border-line bg-surface px-3 py-2 text-[13.5px] font-semibold text-link hover:bg-surface-2">
                  <Icon name="file" className="size-4" />
                  {file.name}
                </a>
              </li>
            ))}
          </ul>
        ) : (
          <p className="max-h-48 overflow-y-auto whitespace-pre-wrap rounded-xl border border-line bg-surface px-4 py-3 text-[13.5px]">
            {data.text}
          </p>
        )}
      </section>

      {data.warnings.length > 0 && (
        <Alert tone="info">
          The server fixed some of the AI’s answer; check these:
          <ul className="mt-1 list-disc pl-5">
            {data.warnings.map((warning) => <li key={warning}>{warning}</li>)}
          </ul>
        </Alert>
      )}

      {data.result ? (
        <ResultEditor form={form} onChange={setForm} readOnly={!canEdit} />
      ) : (
        <p className="text-[13.5px] text-muted">The AI hasn’t read this yet.</p>
      )}

      {canEdit && (
        <div className="flex flex-wrap gap-2 border-t border-line pt-4">
          {mine && data.status === 'done' && (
            <Button onClick={submit} loading={busy === 'submit'} disabled={Boolean(busy)}>
              <Icon name="send" />
              Send for review
            </Button>
          )}
          <Button variant="secondary" onClick={save} loading={busy === 'save'} disabled={Boolean(busy) || !changed}>
            <Icon name="check" />
            Save changes
          </Button>
          {mine && data.status === 'done' && (
            <Button variant="danger" onClick={() => setConfirmDiscard(true)} disabled={Boolean(busy)} className="sm:ml-auto">
              <Icon name="trash" />
              Discard
            </Button>
          )}
        </div>
      )}

      {/* key: a save gives a new `saved`, which remounts the panel and loads a fresh preview */}
      {canReview && <ReviewPanel key={saved} upload={data} changed={changed} onDone={took} />}

      <Modal open={confirmDiscard} onClose={() => setConfirmDiscard(false)} title="Discard this upload?">
        {confirmDiscard && (
          <ConfirmDialog
            message="Nothing from it will be saved."
            note="You can upload the same post again later."
            confirmLabel="Discard"
            onConfirm={discard}
            onCancel={() => setConfirmDiscard(false)}
          />
        )}
      </Modal>
    </div>
  )
}
