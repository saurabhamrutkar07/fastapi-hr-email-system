import { api } from './client'

// The AI switch (Step 20 t8). Off = no AI drafts (and no new vectors) for anyone.
export const aiApi = {
  // { enabled } - anyone signed in; the Send page hides the AI box when it's off
  status: () => api.get('/ai/status').then((res) => res.data),

  // admins only: { enabled } -> { enabled }
  set: (enabled) => api.put('/ai/status', { enabled }).then((res) => res.data),
}
