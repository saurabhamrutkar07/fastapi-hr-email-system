import { api } from './client'

// AI email drafts (Step 20). The server writes them in the background (t8); the page asks, then polls.
export const draftsApi = {
  // { job_id } -> the draft, status "queued" (202). Asking again while it waits returns the same one.
  // 400: no active resume. 429: today's AI drafts are used up. 503: an admin switched AI off.
  request: (jobId) => api.post('/drafts', { job_id: jobId }).then((res) => res.data),

  // { id, status: queued|processing|done|failed, subject, body (with [cN]), email (clean), problems, pieces, error }
  get: (id) => api.get(`/drafts/${id}`).then((res) => res.data),

  // My newest draft for this job, or null: shown again when I come back (no AI call, no daily limit used)
  latest: (jobId) => api.get('/drafts/latest', { params: { job_id: jobId } }).then((res) => res.data),
}
