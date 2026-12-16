import { Route, Routes } from 'react-router'
import { RequireAdmin, RequireAuth, RequireGuest } from './auth/guards'
import AppLayout from './layouts/AppLayouts'
import AuthLayout from './layouts/AuthLayout'
import JobsPage from './pages/JobsPage'
import UploadsPage from './pages/UploadsPage'
import UploadDetailPage from './pages/UploadDetailPage'
import ComingSoon from './pages/ComingSoon'
import LoginPage from './pages/auth/LoginPage'
import SignupPage from './pages/auth/SignupPage'
import ForgotPasswordPage from './pages/auth/ForgotPasswordPage'
import OAuthSuccessPage from './pages/auth/OAuthSuccessPage'
import DashboardPage from './pages/DashboardPage'
import ContactsPage from './pages/ContactsPage'
import SettingsPage from './pages/SettingsPage'
import TemplatesPage from './pages/TemplatesPage'
import TemplateEditorPage from './pages/TemplateEditorPage'
import ResumesPage from './pages/ResumesPage'
import SendPage from './pages/SendPage'
import HistoryPage from './pages/HistoryPage'
import AdminUsersPage from './pages/AdminUsersPage'

export default function App() {
  return (
    <Routes>
      {/* Sign in / sign up pages: only for signed-out users. Navy panel + form, no sidebar */}
      <Route element={<RequireGuest />}>
        <Route element={<AuthLayout />}>
          <Route path="login" element={<LoginPage />} />
          <Route path="signup" element={<SignupPage />} />
          <Route path="forgot-password" element={<ForgotPasswordPage />} />
          <Route path='oauth-success' element={<OAuthSuccessPage/>}/>

        </Route>
      </Route>

      {/* Everything else needs a signed-in user and gets the sidebar / top bar / bottom nav */}
      <Route element={<RequireAuth />}>
        <Route element={<AppLayout />}>
          <Route index element={<DashboardPage />} />
          <Route path="contacts" element={<ContactsPage />} />
          <Route path="jobs" element={<JobsPage />} />
          <Route path="uploads" element={<UploadsPage />} />
          <Route path="uploads/:id" element={<UploadDetailPage />} />
          <Route path="send" element={<SendPage />} />
          <Route path="history" element={<HistoryPage />} />
          <Route path="templates" element={<TemplatesPage />} />
          <Route path="templates/new" element={<TemplateEditorPage />} />
          <Route path="templates/:id" element={<TemplateEditorPage />} />
          <Route path="resumes" element={<ResumesPage />} />
          <Route path="settings" element={<SettingsPage />} />

          <Route element={<RequireAdmin />}>
            <Route path="admin/users" element={<AdminUsersPage />} />
          </Route>

          <Route path="*" element={<ComingSoon title="Page not found" description="Check the address or pick a page from the menu." />} />
        </Route>
      </Route>
    </Routes>
  )
}
