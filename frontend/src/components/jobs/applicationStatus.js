// The application tracker's statuses, in the order a job hunt usually goes.
// The same six the backend accepts (APPLICATION_STATUSES in app/models/models.py).
export const APPLICATION_STATUSES = [
    { value: 'saved', label: 'Saved', tone: 'bg-surface-2 text-fg' },
    { value: 'emailed', label: 'Emailed', tone: 'bg-brand-soft text-brand-ink' },
    { value: 'applied', label: 'Applied', tone: 'bg-primary-soft text-fg' },
    { value: 'interview', label: 'Interview', tone: 'bg-warn-soft text-warn-text' },
    { value: 'offer', label: 'Offer', tone: 'bg-ok-soft text-ok-text' },
    { value: 'rejected', label: 'Rejected', tone: 'bg-err-soft text-err-text' },
]

// 'interview' -> its { value, label, tone }
export const statusInfo = (value) => APPLICATION_STATUSES.find((s) => s.value === value)