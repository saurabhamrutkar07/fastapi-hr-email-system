import { api } from './client'

// Job openings. Anyone adds one; it waits for an admin unless an admin added it.
// A job: { id, company_id, company, title, location, experience, description, source_url,
//   status: 'pending' | 'approved' | 'rejected' | 'closed', reject_reason,
//   approved_at, expires_at, created_at, submitted_by_me, hr_count, emailed_count,
//   my_status: 'saved' ... 'offer' or null, trackers: [{ name, status }] for admins, null for others }
export const jobsApi = {
    // status: 'open' | 'closed' | 'pending' | 'rejected' | 'tracked' (jobs I gave a status).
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
    // Saved jobs at the same company with a close JD (pgvector); [] until the laptop worker made this job's vector
    similar: (id) => api.get(`/jobs/${id}/similar`).then((res) => res.data),
    // How my active resume fits this JD (skills, no AI): {level, matched, missing, ...}; 400 without a resume
    match: (id) => api.get(`/jobs/${id}/match`).then((res) => res.data),
    
    // The application tracker: my status for a job (returns the updated job), or stop tracking it
    setMyStatus: (id, status) => api.put(`/jobs/${id}/my-status`, { status }).then((res) => res.data),
    clearMyStatus: (id) => api.delete(`/jobs/${id}/my-status`),
}