import { api } from './client'

// Job openings. Anyone adds one; it waits for an admin unless an admin added it.
// A job: { id, company_id, company, title, location, experience, description, source_url,
//   status: 'pending' | 'approved' | 'rejected' | 'closed', reject_reason,
//   approved_at, expires_at, created_at, submitted_by_me }
export const jobsApi = {
    // status: 'open' | 'closed' | 'pending' | 'rejected'.
    // Pending and rejected show only my own jobs (every job for admins)
    list: (status = 'open') => api.get('/jobs', { params: { status, limit: 100 } }).then((res) => res.data),

    // One job, with hr_count and my emailed_count. 404 when I can't see it
    get: (id) => api.get(`/jobs/${id}`).then((res) => res.data),
    add: (job) => api.post('/jobs', job).then((res) => res.data),

    // My own job while it is pending, or any job for an admin
    update: (id, job) => api.put(`/jobs/${id}`, job).then((res) => res.data),
    remove: (id) => api.delete(`/jobs/${id}`),

    // Admins only
    approve: (id) => api.post(`/jobs/${id}/approve`).then((res) => res.data),
    reject: (id, reason) => api.post(`/jobs/${id}/reject`, { reason }).then((res) => res.data),
    close: (id) => api.post(`/jobs/${id}/close`).then((res) => res.data),
}