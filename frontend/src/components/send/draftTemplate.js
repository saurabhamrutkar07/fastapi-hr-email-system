// "Use this draft": the AI's email (after my edits) becomes a normal template, so the
// existing send flow (pick HRs, review, send) stays the same. The AI writes no greeting
// and no signature (see SYSTEM in app/ai/drafting.py), so they are added here, with the
// same variables every template gets when an email is sent.

const GREETING = 'Hi {{ hr_name }},\n\n'

const SIGNATURE = '\n\nWarm regards,\n{{ applicant_name }}\n{{ email }}'
    + '{% if contact_number %} · {{ contact_number }}{% endif %}'
    + '{% if linkedin_url %}\n{{ linkedin_url }}{% endif %}'

// job: { title, company }   subject, email: the text after my edits
// -> the body for templatesApi.create
export function draftTemplate(job, subject, email) {
    return {
        name: `AI draft: ${job.title} at ${job.company}`.slice(0, 100),
        subject: subject.trim(),
        content: GREETING + email.trim() + SIGNATURE,
        is_default: false,
    }
}