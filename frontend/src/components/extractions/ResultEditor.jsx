import Button from '../Button'
import Field from '../Field'
import Icon from '../Icon'
import Input from '../Input'
import Textarea from '../Textarea'
import { EMPTY_CONTACT, EMPTY_JOB, willSave } from './resultForm'

/*
    The company, HRs and job the AI found, as a form. `form` comes from toForm();
    every change calls onChange with the whole new form. readOnly shows the same
    fields without letting anyone type (an upload that was sent or approved).
*/
export default function ResultEditor({ form, onChange, readOnly = false }) {
  function setContact(index, field, value) {
    onChange({ ...form, contacts: form.contacts.map((c, i) => (i === index ? { ...c, [field]: value } : c)) })
  }

  function setJob(field, value) {
    onChange({ ...form, job: { ...form.job, [field]: value } })
  }

  return (
    <fieldset disabled={readOnly} className="flex flex-col gap-5">
      <Field id="company" label="Company">
        <Input id="company" value={form.company} maxLength={150} onChange={(e) => onChange({ ...form, company: e.target.value })} />
      </Field>

      <section className="flex flex-col gap-3">
        <h3 className="font-display text-base font-bold text-brand-ink">HRs ({form.contacts.length})</h3>
        {form.contacts.length === 0 && <p className="text-[13.5px] text-muted">The AI found no HR.</p>}
        {form.contacts.map((contact, index) => (
          <div key={index} className="flex flex-col gap-3 rounded-xl border border-line bg-surface p-4">
            <div className="grid gap-3 sm:grid-cols-2">
              {[
                ['name', 'Name', 100],
                ['job_title', 'Role', 150],
                ['email', 'Email', 254],
                ['phone', 'Phone', 20],
              ].map(([field, label, max]) => (
                <Field key={field} id={`contact-${index}-${field}`} label={label}>
                  <Input
                    id={`contact-${index}-${field}`}
                    value={contact[field]}
                    maxLength={max}
                    type={field === 'email' ? 'email' : 'text'}
                    onChange={(e) => setContact(index, field, e.target.value)}
                  />
                </Field>
              ))}
            </div>
            <div className="flex flex-wrap items-center justify-between gap-2">
              {willSave(contact) ? (
                <span className="text-[13px] text-ok-text">Will be saved</span>
              ) : (
                <span className="text-[13px] text-warn-text">Won’t be saved: add a name and an email</span>
              )}
              {!readOnly && (
                <Button
                  variant="secondary"
                  onClick={() => onChange({ ...form, contacts: form.contacts.filter((_, i) => i !== index) })}
                >
                  <Icon name="trash" />
                  Remove
                </Button>
              )}
            </div>
          </div>
        ))}
        {!readOnly && (
          <div>
            <Button variant="secondary" onClick={() => onChange({ ...form, contacts: [...form.contacts, EMPTY_CONTACT] })}>
              <Icon name="plus" />
              Add an HR
            </Button>
          </div>
        )}
      </section>

      <section className="flex flex-col gap-3">
        <h3 className="font-display text-base font-bold text-brand-ink">Job</h3>
        {form.job ? (
          <div className="flex flex-col gap-3 rounded-xl border border-line bg-surface p-4">
            <div className="grid gap-3 sm:grid-cols-2">
              <Field id="job-title" label="Title">
                <Input id="job-title" value={form.job.title} maxLength={200} onChange={(e) => setJob('title', e.target.value)} />
              </Field>
              <Field id="job-location" label="Location">
                <Input id="job-location" value={form.job.location} maxLength={100} onChange={(e) => setJob('location', e.target.value)} />
              </Field>
              <Field id="job-experience" label="Experience">
                <Input id="job-experience" value={form.job.experience} maxLength={50} onChange={(e) => setJob('experience', e.target.value)} />
              </Field>
              <Field id="job-skills" label="Skills" hint="Separate with commas">
                <Input id="job-skills" value={form.job.skills} onChange={(e) => setJob('skills', e.target.value)} />
              </Field>
            </div>
            <Field id="job-description" label="Description">
              <Textarea id="job-description" rows={5} value={form.job.description} maxLength={10000}
                onChange={(e) => setJob('description', e.target.value)} />
            </Field>
            {!readOnly && (
              <div>
                <Button variant="secondary" onClick={() => onChange({ ...form, job: null })}>
                  <Icon name="trash" />
                  Remove the job
                </Button>
              </div>
            )}
          </div>
        ) : (
          <div className="flex flex-col items-start gap-2">
            <p className="text-[13.5px] text-muted">No job in this post.</p>
            {!readOnly && (
              <Button variant="secondary" onClick={() => onChange({ ...form, job: EMPTY_JOB })}>
                <Icon name="plus" />
                Add a job
              </Button>
            )}
          </div>
        )}
      </section>
    </fieldset>
  )
}
