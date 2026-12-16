// What the AI found <-> the edit form. The form holds strings ('' for nothing),
// so every input is controlled; the server turns '' back into null.

export const EMPTY_CONTACT = { name: '', job_title: '', email: '', phone: '' }
export const EMPTY_JOB = { title: '', location: '', experience: '', skills: '', description: '' }

// The server's result -> the form
export function toForm(result) {
  const r = result ?? { company: null, contacts: [], job: null }
  return {
    company: r.company ?? '',
    contacts: r.contacts.map((c) => ({
      name: c.name ?? '', job_title: c.job_title ?? '', email: c.email ?? '', phone: c.phone ?? '',
    })),
    job: r.job && {
      title: r.job.title ?? '', location: r.job.location ?? '', experience: r.job.experience ?? '',
      skills: r.job.skills.join(', '), description: r.job.description ?? '',
    },
  }
}

// The form -> PUT /extractions/{id}/result. Skills are typed as "Python, SQL"
export function toBody(form) {
  return {
    ...form,
    job: form.job && {
      ...form.job,
      skills: form.job.skills.split(',').map((s) => s.trim()).filter(Boolean),
    },
  }
}

// Approving saves only an HR with a name and an email (the server checks the same)
export function willSave(contact) {
  return Boolean(contact.name.trim() && contact.email.trim())
}
