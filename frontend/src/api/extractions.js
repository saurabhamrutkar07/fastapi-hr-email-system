import { api } from './client'

// Uploads for the AI to read: screenshots, a PDF or pasted text. Each returns the response body.
export const extractionsApi = {
  // Newest first: my uploads (an admin gets everyone's)
  list: () => api.get('/extractions').then((res) => res.data),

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