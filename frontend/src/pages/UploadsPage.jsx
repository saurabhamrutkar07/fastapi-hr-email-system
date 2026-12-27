import { useEffect, useState } from 'react'
import { Link } from 'react-router'
import { aiApi } from '../api/ai'
import { getErrorMessage } from '../api/client'
import { extractionsApi } from '../api/extractions'
import { useAuth } from '../auth/context'
import AiConsentCard from '../components/AiConsentCard'
import Alert from '../components/Alert'
import Button from '../components/Button'
import Icon from '../components/Icon'
import Textarea from '../components/Textarea'
import { uploadStatus } from '../components/extractions/uploadStatus'
import useApi from '../hooks/useApi'
import { formatDateTime } from '../utils/format'

const MAX_MB = 5
const MAX_SCREENSHOTS = 4
const MIN_TEXT = 20
const MAX_TEXT = 20000
const TYPES = ['.png', '.jpg', '.jpeg', '.webp', '.pdf']
const CHECK_EVERY_MS = 10_000 // how often the page asks again while an upload is waiting
const WAITING = ['queued', 'processing']

// The same rules the server checks, so a mistake shows before anything is sent
function problemWith(files) {
  for (const file of files) {
    const name = file.name.toLowerCase()
    if (!TYPES.some((type) => name.endsWith(type))) return `${file.name} is not a PDF or an image (png, jpg, webp).`
    if (file.size > MAX_MB * 1024 * 1024) return `${file.name} is bigger than ${MAX_MB} MB.`
  }
  if (files.some((f) => f.name.toLowerCase().endsWith('.pdf')) && files.length > 1) return 'Send one PDF on its own.'
  if (files.length > MAX_SCREENSHOTS) return `Send 1 to ${MAX_SCREENSHOTS} screenshots of one post.`
  return ''
}

// Upload a post for the AI: screenshots or a PDF, or pasted text; then see what happened to each upload
export default function UploadsPage() {
  const { user } = useAuth()
  const isAdmin = user?.role === 'admin'
  const [filter, setFilter] = useState('')        // '' = all; 'submitted' = waiting for an admin
  const uploads = useApi(() => extractionsApi.list(filter))
  const ai = useApi(extractionsApi.aiStatus)
  const consent = useApi(aiApi.consent)              // AI Upload needs a yes to the AI terms (Step 21 t6)
  const [tab, setTab] = useState('files')
  const [files, setFiles] = useState([])
  const [text, setText] = useState('')
  const [notice, setNotice] = useState('')
  const [error, setError] = useState('')
  const [sending, setSending] = useState(false)

  // While an upload waits for the AI, the AI is offline, or the last check failed, ask again
  // every 10 s, quietly, and not while the tab is hidden. Otherwise: no more requests.
  const waiting = Boolean(uploads.error) || ai.data?.online === false
    || (uploads.data ?? []).some((u) => WAITING.includes(u.status))
  useEffect(() => {
    if (!waiting) return
    const timer = setInterval(() => {
      if (document.hidden) return
      uploads.refresh()
      ai.refresh()
    }, CHECK_EVERY_MS)
    return () => clearInterval(timer)
    // uploads and ai are new objects each render; only `waiting` decides
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [waiting])

  function changeFilter(next) {
    setFilter(next)
    uploads.reload()              // runs after this render, with the new filter
  }

  function changeTab(next) {
    setTab(next)
    setError('')
  }

  function chooseFiles(event) {
    const picked = [...files, ...event.target.files]
    event.target.value = '' // lets the same file be picked again
    setNotice('')
    setError(problemWith(picked))
    setFiles(picked)
  }

  function removeFile(index) {
    const left = files.filter((_, i) => i !== index)
    setFiles(left)
    setError(problemWith(left))
  }

  async function send() {
    setNotice('')
    const trimmed = text.trim()
    const problem = tab === 'files'
      ? (files.length === 0 ? 'Choose a screenshot or a PDF first.' : problemWith(files))
      : (trimmed.length < MIN_TEXT || trimmed.length > MAX_TEXT ? `Paste ${MIN_TEXT} to 20,000 characters.` : '')
    setError(problem)
    if (problem) return
    setSending(true)
    try {
      await (tab === 'files' ? extractionsApi.uploadFiles(files) : extractionsApi.uploadText(trimmed))
      setFiles([])
      setText('')
      setNotice(ai.data?.on_server
        ? 'Uploaded. The AI is reading it; it’ll be ready to check in a few seconds.'
        : 'Uploaded. The AI reads it when the laptop worker is on; you’ll get an email when it’s ready to check.')
      uploads.reload()
      ai.refresh()
    } catch (err) {
      setError(getErrorMessage(err))
    } finally {
      setSending(false)
    }
  }

  return (
    <div className="flex max-w-3xl flex-col gap-5">
      <div>
        <h2 className="font-display text-[22px] font-bold text-brand-ink sm:text-[26px]">AI upload</h2>
        <p className="mt-0.5 text-muted">
          Share a job post or an HR’s card. The AI reads the HR’s details and the job; you check them, then an admin approves.
        </p>
      </div>

      {consent.loading ? null : consent.data?.granted ? (
        <>
        <div role="tablist" aria-label="What to upload" className="flex gap-x-6 border-b border-line">
          {[{ id: 'files', label: 'Screenshots or PDF' }, { id: 'text', label: 'Paste text' }].map((t) => (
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

        {ai.data && !ai.data.online && (
          <Alert tone="info">
            The AI is offline right now. Uploads wait in line and are read when the laptop worker is back on.
            {ai.data.last_seen && ` Last seen ${formatDateTime(ai.data.last_seen)}.`}
          </Alert>
        )}
        <Alert tone="success">{notice}</Alert>
        <Alert>{error}</Alert>

        {tab === 'files' ? (
          <div className="flex flex-col gap-3">
            <label className="flex cursor-pointer flex-col items-center gap-1 rounded-xl border-2 border-dashed border-line bg-surface px-4 py-7 text-center hover:border-primary hover:bg-surface-2">
              <Icon name="upload" className="size-6 text-muted" />
              <span className="font-semibold">Choose screenshots or a PDF</span>
              <span className="text-[13px] text-muted">
                Up to {MAX_SCREENSHOTS} screenshots of one post (png, jpg, webp), or one PDF. Each up to {MAX_MB} MB.
              </span>
              <input type="file" multiple accept=".png,.jpg,.jpeg,.webp,.pdf" onChange={chooseFiles} className="sr-only" />
            </label>
            {files.length > 0 && (
              <ul className="divide-y divide-line rounded-xl border border-line bg-surface">
                {files.map((file, index) => (
                  <li key={`${file.name}-${index}`} className="flex items-center gap-3 px-4 py-2.5">
                    <Icon name="file" className="size-4 shrink-0 text-muted" />
                    <span className="min-w-0 flex-1 truncate text-[13.5px]">{file.name}</span>
                    <button
                      type="button"
                      onClick={() => removeFile(index)}
                      aria-label={`Remove ${file.name}`}
                      className="grid size-8 place-items-center rounded-lg text-muted hover:bg-err-soft hover:text-err-text"
                    >
                      <Icon name="x" className="size-4" />
                    </button>
                  </li>
                ))}
              </ul>
            )}
          </div>
        ) : (
          <div className="flex flex-col gap-1.5">
            <Textarea
              id="upload-text"
              rows={8}
              value={text}
              onChange={(e) => setText(e.target.value)}
              placeholder="Paste the post or message here, e.g. a WhatsApp forward"
              aria-label="Post text"
            />
            <p className="text-xs text-muted">
              Text is faster and more accurate than a screenshot. {text.trim().length.toLocaleString()} / 20,000
            </p>
          </div>
        )}

        <div>
          <Button onClick={send} loading={sending}>
            <Icon name="upload" />
            Upload for the AI
          </Button>
        </div>
        </>
      ) : (
        <AiConsentCard onAgreed={consent.refresh} />
      )}

      <div className="mt-2 flex flex-wrap items-center justify-between gap-2">
        <h3 className="font-display text-lg font-bold text-brand-ink">{isAdmin ? 'All uploads' : 'My uploads'}</h3>
        {isAdmin && (
          <div className="flex gap-1 rounded-lg border border-line bg-surface p-1" role="group" aria-label="Show">
            {[{ id: '', label: 'All' }, { id: 'submitted', label: 'Waiting for an admin' }].map((f) => (
              <button
                key={f.id}
                type="button"
                aria-pressed={filter === f.id}
                onClick={() => changeFilter(f.id)}
                className={`rounded-md px-3 py-1.5 text-[13px] font-semibold ${
                  filter === f.id ? 'bg-primary text-white' : 'text-muted hover:text-fg'
                }`}
              >
                {f.label}
              </button>
            ))}
          </div>
        )}
      </div>
      {uploads.error ? (
        <div className="flex flex-col items-start gap-3">
          <Alert>Couldn’t load the uploads. {uploads.error}</Alert>
          <Button variant="secondary" onClick={uploads.reload}>
            Try again
          </Button>
        </div>
      ) : uploads.loading ? (
        <div className="h-24 animate-pulse rounded-xl border border-line bg-surface" aria-hidden="true" />
      ) : uploads.data.length === 0 ? (
        <p className="rounded-xl border border-dashed border-line bg-surface px-5 py-8 text-center text-[13.5px] text-muted">
          {filter ? 'Nothing is waiting for an admin.' : 'Nothing uploaded yet.'}
        </p>
      ) : (
        <ul className="divide-y divide-line rounded-xl border border-line bg-surface">
          {uploads.data.map((upload) => {
            const shown = uploadStatus(upload.status)
            return (
              <li key={upload.id} className="relative flex flex-col gap-1 px-4 py-3 hover:bg-surface-2 sm:px-5">
                <div className="flex flex-wrap items-center gap-2">
                  {/* the link covers the whole row (after:inset-0), so a tap anywhere opens the upload */}
                  <Link to={`/uploads/${upload.id}`} className="font-semibold text-link after:absolute after:inset-0 hover:underline">
                    #{upload.id}
                  </Link>
                  <span className={`rounded-full px-2.5 py-0.5 text-[12px] font-semibold ${shown.tone}`}>{shown.label}</span>
                  <span className="text-[12.5px] text-muted">
                    {formatDateTime(upload.created_at)}
                    {isAdmin && !upload.uploaded_by_me && ` · by ${upload.uploaded_by}`}
                  </span>
                </div>
                <p className="truncate text-[13.5px] text-muted">
                  {upload.file_names.length > 0 ? upload.file_names.join(', ') : upload.text}
                </p>
                {upload.error && <p className="text-[13px] text-err-text">{upload.error}</p>}
                {upload.reject_reason && <p className="text-[13px] text-err-text">Rejected: {upload.reject_reason}</p>}
              </li>
            )
          })}
        </ul>
      )}
    </div>
  )
}
