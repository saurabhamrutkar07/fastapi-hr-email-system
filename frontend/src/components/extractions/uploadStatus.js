// What each upload status means to the person who sent it, in the order an upload moves
export const UPLOAD_STATUSES = {
  queued: { label: 'Waiting for the AI', tone: 'bg-warn-soft text-warn-text' },
  processing: { label: 'AI is reading', tone: 'bg-brand-soft text-brand-ink' },
  done: { label: 'Ready to check', tone: 'bg-ok-soft text-ok-text' },
  failed: { label: 'Couldn’t read', tone: 'bg-err-soft text-err-text' },
  submitted: { label: 'Waiting for an admin', tone: 'bg-warn-soft text-warn-text' },
  approved: { label: 'Approved', tone: 'bg-ok-soft text-ok-text' },
  rejected: { label: 'Rejected', tone: 'bg-err-soft text-err-text' },
  discarded: { label: 'Discarded', tone: 'bg-surface-2 text-muted' },
}

export function uploadStatus(status) {
  return UPLOAD_STATUSES[status] ?? { label: status, tone: 'bg-surface-2 text-muted' }
}