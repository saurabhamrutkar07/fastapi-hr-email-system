import { api } from './client'

// Uploads for the AI to read: screenshots, a PDF or pasted text. Each returns the response body.
export const extractionsApi = {
  // Newest first: my uploads (an admin gets everyone's); status = 'submitted' for the ones waiting for an admin
  list: (status) => api.get('/extractions', { params: status ? { status } : {} }).then((res) => res.data),

  // One upload with what the AI found, its warnings and links to its files
  get: (id) => api.get(`/extractions/${id}`).then((res) => res.data),

  // The uploader's fixes -> the upload as saved (422 with a readable message for a bad email or phone)
  saveResult: (id, result) => api.put(`/extractions/${id}/result`, result).then((res) => res.data),

  // Send it to an admin to approve / throw it away
  submit: (id) => api.post(`/extractions/${id}/submit`).then((res) => res.data),
  discard: (id) => api.post(`/extractions/${id}/discard`).then((res) => res.data),

  // Admins: what approving would save / save it -> { upload, new_contacts, merged_contacts, job_id } / reject it
  preview: (id) => api.get(`/extractions/${id}/preview`).then((res) => res.data),
  approve: (id) => api.post(`/extractions/${id}/approve`).then((res) => res.data),
  reject: (id, reason) => api.post(`/extractions/${id}/reject`, { reason }).then((res) => res.data),

  // Is the laptop worker on? -> { online, last_seen }
  aiStatus: () => api.get('/extractions/ai-status').then((res) => res.data),

  // 1 to 4 screenshots, or one PDF -> the new upload, queued
  uploadFiles: (files) => {
    const body = new FormData()
    files.forEach((file) => body.append('files', file))
    return api.post('/extractions', body).then((res) => res.data)
  },

  // Pasted text, 20 to 20,000 characters -> the new upload, queued
  uploadText: (text) => {
    const body = new FormData()
    body.append('text', text)
    return api.post('/extractions', body).then((res) => res.data)
  },
}