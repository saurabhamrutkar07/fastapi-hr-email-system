import { api } from './client'

// AI email drafts (Step 20). The laptop worker writes them; the page asks, then polls.
export const draftsApi = {
  // { job_id } -> the draft, status "queued" (202). Asking again while it waits returns the same one.
  // 400: no active resume. 409: the AI hasn't read this job or the resume yet.
  request: (jobId) => api.post('/drafts', { job_id: jobId }).then((res) => res.data),

  // { id, status: queued|processing|done|failed, subject, body (with [cN]), email (clean), problems, pieces, error }
  get: (id) => api.get(`/drafts/${id}`).then((res) => res.data),
}
