import { api } from './client'

// The AI switch (Step 20 t8) and my AI consent (Step 21 t6).
export const aiApi = {
  // { enabled } - anyone signed in; the Send page hides the AI box when it's off
  status: () => api.get('/ai/status').then((res) => res.data),

  // admins only: { enabled } -> { enabled }
  set: (enabled) => api.put('/ai/status', { enabled }).then((res) => res.data),

  // My answer to the AI terms: { granted, terms_version, answered_at }
  consent: () => api.get('/ai/consent').then((res) => res.data),
  // I agree (drafts, AI Upload and resume vectors allowed) -> the new answer
  agree: () => api.post('/ai/consent').then((res) => res.data),
  // I take it back: waiting drafts stop, my resume vectors are deleted -> the new answer
  withdraw: () => api.delete('/ai/consent').then((res) => res.data),
}
