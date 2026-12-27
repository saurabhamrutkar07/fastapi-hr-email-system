import { useMemo, useState } from 'react'
import { Link, useSearchParams  } from 'react-router'
import { contactsApi } from '../api/contacts'
import { jobsApi } from '../api/jobs'
import { senderProfilesApi, sendApi, testModeApi } from '../api/sending'
import { templatesApi } from '../api/templates'
import { useAuth } from '../auth/context'
import Alert from '../components/Alert'
import Button from '../components/Button'
import Field from '../components/Field'
import Icon from '../components/Icon'
import Modal from '../components/Modal'
import ReadyChecklist from '../components/ReadyChecklist'
import Select from '../components/Select'
import RecipientPicker, { MAX_RECIPIENTS } from '../components/send/RecipientPicker'
import ReviewDialog from '../components/send/ReviewDialog'
import SendResults from '../components/send/SendResults'
import AiDraft from '../components/send/AiDraft'
import useApi from '../hooks/useApi'
import useSetupStatus from '../hooks/useSetupStatus'

const noTestMode = async () => null
const noJob = async () => null

// Pick recruiters, check the exact emails, send, and watch them go out.
// Opened from a job's card (/send?job=12), or a job picked at the top: the emails are for that job.
export default function SendPage() {
  const { user } = useAuth()
  const setup = useSetupStatus()
  const contacts = useApi(contactsApi.list)
  const profiles = useApi(senderProfilesApi.list)
  const templates = useApi(templatesApi.list)
  const lastSent = useApi(sendApi.lastSent)
  const testMode = useApi(user.role === 'admin' ? testModeApi.get : noTestMode)
  const [params, setParams] = useSearchParams()
  const jobId = Number(params.get('job')) || null
  const job = useApi(() => (jobId ? jobsApi.get(jobId) : noJob()))    // the job in the link when the page opened
  const openJobs = useApi(() => jobsApi.list('open'))                   // for the job picker

  const [profileId, setProfileId] = useState(null)
  const [templateId, setTemplateId] = useState(null)
  // null until the user ticks or unticks someone; until then the job's HRs are ticked (see jobPicks)
  const [picked, setPicked] = useState(null)
  const [reviewing, setReviewing] = useState(false)
  const [unusedDraft, setUnusedDraft] = useState(null)   // id of a written AI draft not saved as a template yet
  const [batch, setBatch] = useState(null)

  // Until the user picks, use their defaults
  const profile = profiles.data?.find((p) => p.id === profileId) ?? profiles.data?.find((p) => p.is_default) ?? profiles.data?.[0]
  const template = templates.data?.find((t) => t.id === templateId) ?? templates.data?.find((t) => t.is_default)

  // Admin test mode: only these addresses can be emailed
  const allowedEmails = useMemo(
    () => (testMode.data?.enabled ? new Set(testMode.data.test_emails.map((e) => e.toLowerCase())) : null),
    [testMode.data],
  )

  // The job these emails are for: only while it is in the address and still open.
  // From the picker's list, or from the link (a job past the list's first 100)
  const linked = job.data?.id === jobId && job.data?.status === 'approved' ? job.data : null
  const opening = jobId ? (openJobs.data?.find((j) => j.id === jobId) ?? linked) : null
  const jobProblem = jobId && !job.loading && !openJobs.loading && !opening
    ? (job.error || 'This job is no longer open.')
    : ''

  // From a job's card: tick the HRs at its company that weren't emailed before (up to the limit)
  const jobPicks = useMemo(() => {
    if (!opening || !contacts.data || !lastSent.data) return new Set()
    const ids = contacts.data
      .filter((c) => c.company_id === opening.company_id && !lastSent.data[c.id])
      .filter((c) => !allowedEmails || allowedEmails.has(c.email.toLowerCase()))
      .map((c) => c.id)
    return new Set(ids.slice(0, MAX_RECIPIENTS))
  }, [opening, contacts.data, lastSent.data, allowedEmails])
  
  const selected = picked ?? jobPicks

  const recipients = (contacts.data ?? []).filter((c) => selected.has(c.id))
  const loading = setup.loading || contacts.loading || profiles.loading || templates.loading || lastSent.loading || testMode.loading || job.loading || openJobs.loading
  const loadError = contacts.error || profiles.error || templates.error || lastSent.error || testMode.error
  const needsDetails = !profiles.loading && profiles.data?.length === 0

  function sendMore() {
    setBatch(null)
    setPicked(new Set())
    lastSent.reload()
  }

  // The picker, "Not for this job" and "Send without a job": the same page, for another job or none.
  // Ticks start again from the new job's HRs; an AI draft belongs to the old job
  function pickJob(id) {
    setParams(id ? { job: String(id) } : {})
    setPicked(null)
    setUnusedDraft(null)
  }

  function leaveJob() {
    pickJob(null)
  }

  return (
    <div className="flex flex-col gap-5">
      <div>
        <h2 className="font-display text-[22px] font-bold text-brand-ink sm:text-[26px]">Send Email</h2>
        <p className="mt-0.5 text-muted">Emails go out from your own Gmail with your active resume attached.</p>
      </div>

      {allowedEmails && (
        <Alert tone="info">
          🧪 Test mode is on: only your {allowedEmails.size} test {allowedEmails.size === 1 ? 'email is' : 'emails are'} listed.
          Change it in <Link to="/settings" className="font-semibold text-link hover:underline">Settings</Link>.
        </Alert>
      )}

      {jobProblem && (
        <Alert tone="info">
          {jobProblem} You can still send emails, they just won’t be linked to a job.{' '}
          <button type="button" onClick={leaveJob} className="font-semibold text-link hover:underline">Send without a job</button>
        </Alert>
      )}

      {loadError ? (
        <Alert>Couldn’t load the page. {loadError}</Alert>
      ) : loading ? (
        <div className="h-64 animate-pulse rounded-xl border border-line bg-surface" aria-hidden="true" />
      ) : !setup.allReady || needsDetails ? (
        <div className="flex max-w-xl flex-col gap-3">
          <p className="font-semibold">Before you send</p>
          {!setup.allReady && <ReadyChecklist setup={setup} />}
          {needsDetails && (
            <Alert tone="info">
              Add your details for emails (job position, experience, skills) in{' '}
              <Link to="/settings" className="font-semibold text-link hover:underline">Settings</Link>.
            </Alert>
          )}
        </div>
      ) : batch ? (
        <SendResults batch={batch} onDone={sendMore} />
      ) : (
        <>
          {/* Pick the job first: the banner, the AI box and the ticks below follow it */}
          <div className="rounded-xl border border-line bg-surface p-4 sm:p-5">
            <Field id="send-job" label="Job (optional)"
              hint={opening ? `Its HRs get ticked, and the AI can write the email for it` : 'A general email, not for one job'}>
              <Select id="send-job" value={opening?.id ?? ''} onChange={(e) => pickJob(Number(e.target.value) || null)}>
                <option value="">No job</option>
                {linked && !openJobs.data?.some((j) => j.id === linked.id) && (
                  <option value={linked.id}>{linked.title} · {linked.company}</option>
                )}
                {(openJobs.data ?? []).map((j) => (
                  <option key={j.id} value={j.id}>{j.title} · {j.company} ({j.hr_count === 1 ? '1 HR' : `${j.hr_count} HRs`})</option>
                ))}
              </Select>
            </Field>
          </div>
          {opening && (
            <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-primary-soft bg-primary-soft px-4 py-3">
              <p className="text-[13.5px]">
                Sending for <strong>{opening.title}</strong> at <strong>{opening.company}</strong>.{' '}
                {opening.hr_count === 0
                  ? <>No HRs are saved for {opening.company} yet: tick anyone below, or add its HRs in HR Contacts first.</>
                  : jobPicks.size === 0
                    ? <>You already emailed its {opening.hr_count === 1 ? 'HR' : `${opening.hr_count} HRs`}, so nobody is ticked.</>
                    : <>Its HRs you haven’t emailed yet are ticked below.</>}{' '}
                <code>{'{{ job_title }}'}</code> in your template becomes “{opening.title}”.
              </p>
              <button type="button" onClick={leaveJob} className="text-[13px] font-semibold text-link hover:underline">
                Not for this job
              </button>
            </div>
          )}
          {opening && (
            <AiDraft
              key={opening.id}
              job={opening}
              onUse={(t) => {
                setTemplateId(t.id)
                templates.refresh()
              }}
              onReady={setUnusedDraft}
            />
          )}
          <div className="grid gap-4 rounded-xl border border-line bg-surface p-4 sm:grid-cols-2 sm:p-5">
            <Field id="send-profile" label="Your details" hint={`${profile.job_position} · ${profile.experience_years} years · ${profile.skills.join(', ')}`}>
              <Select id="send-profile" value={profile.id} onChange={(e) => setProfileId(Number(e.target.value))}>
                {profiles.data.map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.name}{p.is_default ? ' (default)' : ''}
                  </option>
                ))}
              </Select>
            </Field>
            <Field id="send-template" label="Template" hint={template.subject || 'Default subject'}>
              <Select id="send-template" value={template.id} onChange={(e) => setTemplateId(Number(e.target.value))}>
                {templates.data.map((t) => (
                  <option key={t.id} value={t.id}>
                    {t.name}{t.is_default ? ' (default)' : ''}
                  </option>
                ))}
              </Select>
            </Field>
          </div>

          <RecipientPicker
            contacts={contacts.data}
            selected={selected}
            onChange={setPicked}
            lastSent={lastSent.data}
            allowedEmails={allowedEmails}
          />

          {opening && unusedDraft && (
            <p role="status" className="rounded-lg bg-warn-soft px-3 py-2 text-[13px] text-warn-text">
              Your AI draft isn’t used yet. Click <b>Use this draft</b> above to send it, or the template you picked goes out.
            </p>
          )}

          <div className="sticky bottom-0 -mx-4 flex items-center justify-between gap-3 border-t border-line bg-bg/95 px-4 py-3 backdrop-blur sm:mx-0 sm:rounded-xl sm:border sm:bg-surface">
            <span className="text-[13.5px] tabular-nums">
              <b>{recipients.length}</b> {recipients.length === 1 ? 'recruiter' : 'recruiters'} selected
            </span>
            <Button onClick={() => setReviewing(true)} disabled={recipients.length === 0}>
              Review & send
              <Icon name="chevron" className="size-4" />
            </Button>
          </div>
        </>
      )}

      <Modal
        open={reviewing}
        onClose={() => setReviewing(false)}
        title="Check your emails"
        description={`${recipients.length} ${recipients.length === 1 ? 'email' : 'emails'} with “${template?.name}”`}
      >
        <ReviewDialog
          recipients={recipients}
          templateId={template?.id}
          profileId={profile?.id}
          jobId={opening?.id ?? null}
          testMode={Boolean(allowedEmails)}
          onSent={(result) => {
            setReviewing(false)
            setBatch(result)
          }}
          onCancel={() => setReviewing(false)}
        />
      </Modal>
    </div>
  )
}
