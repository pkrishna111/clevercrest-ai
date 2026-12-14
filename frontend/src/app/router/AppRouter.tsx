import { Navigate, Route, Routes } from 'react-router-dom'
import { RequireAuth } from '../auth/RequireAuth'
import { RequireOwner } from '../auth/RequireOwner'
import { RequirePermission } from '../auth/RequirePermission'
import {
  AuthenticatedLayout,
  AuthenticatedRootRedirect,
} from '../../features/application/ApplicationRoute'
import { AccessRequestsPage } from '../../features/access-requests/AccessRequestsPage'
import { DashboardPage } from '../../features/dashboard/DashboardPage'
import { SearchPage } from '../../features/search/SearchPage'
import { ApprovalQueuePage } from '../../features/approval-queue/ApprovalQueuePage'
import { ApprovalReviewPage } from '../../features/approval-queue/ApprovalReviewPage'
import { ProcessingJobsPage } from '../../features/processing-jobs/ProcessingJobsPage'
import { AuditLogsPage } from '../../features/audit-logs/AuditLogsPage'
import { AIAnalyticsPage } from '../../features/ai-analytics/AIAnalyticsPage'
import { NotificationsPage } from '../../features/notifications/NotificationsPage'
import { AIAssistantPage } from '../../features/ai-assistant/AIAssistantPage'
import { MembersPage } from '../../features/members/MembersPage'
import { DepartmentsPage } from '../../features/departments/DepartmentsPage'
import { CollectionsPage } from '../../features/collections/CollectionsPage'
import { CollectionDetailsPage } from '../../features/collections/CollectionDetailsPage'
import { UploadDocumentPage } from '../../features/documents/UploadDocumentPage'
import { DocumentsPage } from '../../features/documents/DocumentsPage'
import { DocumentDetailPage } from '../../features/documents/DocumentDetailPage'
import { RolesPermissionsPage } from '../../features/roles-permissions/RolesPermissionsPage'
import { SettingsPage } from '../../features/settings/SettingsPage'
import { AcceptInvitationPage } from '../../features/public-routes/AcceptInvitationPage'
import { ForgotPasswordPage } from '../../features/public-routes/ForgotPasswordPage'
import { LoginPage } from '../../features/public-routes/LoginPage'
import { PublicRoutePlaceholder } from '../../features/public-routes/PublicRoutePlaceholder'
import { RegisterPage } from '../../features/public-routes/RegisterPage'
import { ResetPasswordPage } from '../../features/public-routes/ResetPasswordPage'
import { VerifyEmailPage } from '../../features/public-routes/VerifyEmailPage'
import { publicRouteDefinitions, routePaths } from './routes'

export function AppRouter() {
  return <Routes>
    <Route path="/" element={<Navigate to={routePaths.app} replace />} />
    <Route path={routePaths.login} element={<LoginPage />} />
    <Route path={routePaths.register} element={<RegisterPage />} />
    {publicRouteDefinitions.map(({ path, title }) => <Route key={path} path={path} element={<PublicRoutePlaceholder title={title} />} />)}
    <Route path={routePaths.verifyEmail} element={<VerifyEmailPage />} />
    <Route path={routePaths.acceptInvitation} element={<AcceptInvitationPage />} />
    <Route path="/invitations/accept" element={<AcceptInvitationPage />} />
    <Route path={routePaths.forgotPassword} element={<ForgotPasswordPage />} />
    <Route path={routePaths.resetPassword} element={<ResetPasswordPage />} />
    <Route path={routePaths.app} element={<RequireAuth><AuthenticatedLayout /></RequireAuth>}>
      <Route index element={<AuthenticatedRootRedirect />} />
      <Route path={routePaths.dashboard.replace(`${routePaths.app}/`, '')} element={<DashboardPage />} />
      <Route path={routePaths.search.replace(`${routePaths.app}/`, '')} element={<RequirePermission permissions={['documents.view', 'documents.manage']}><SearchPage /></RequirePermission>} />
      <Route path={routePaths.aiAssistant.replace(`${routePaths.app}/`, '')} element={<RequirePermission permissions={['documents.view', 'documents.manage']}><AIAssistantPage /></RequirePermission>} />
      <Route path={routePaths.collections.replace(`${routePaths.app}/`, '')} element={<RequirePermission permissions={['collections.view', 'collections.manage']}><CollectionsPage /></RequirePermission>} />
      <Route path={routePaths.collectionDetail.replace(`${routePaths.app}/`, '')} element={<RequirePermission permissions={['collections.view', 'collections.manage']}><CollectionDetailsPage /></RequirePermission>} />
      <Route path={routePaths.documents.replace(`${routePaths.app}/`, '')} element={<RequirePermission permissions={['documents.view', 'documents.manage']}><DocumentsPage /></RequirePermission>} />
      <Route path={routePaths.documentDetail.replace(`${routePaths.app}/`, '')} element={<RequirePermission permissions={['documents.view', 'documents.manage']}><DocumentDetailPage /></RequirePermission>} />
      <Route path={routePaths.documentUpload.replace(`${routePaths.app}/`, '')} element={<RequirePermission permissions={['documents.upload', 'documents.manage']}><UploadDocumentPage /></RequirePermission>} />
      <Route path={routePaths.approvalQueue.replace(`${routePaths.app}/`, '')} element={<RequirePermission permissions={['documents.review', 'documents.approve', 'documents.manage']}><ApprovalQueuePage /></RequirePermission>} />
      <Route path={routePaths.approvalQueueDetail.replace(`${routePaths.app}/`, '')} element={<RequirePermission permissions={['documents.view', 'documents.upload', 'documents.review', 'documents.approve', 'documents.manage']}><ApprovalReviewPage /></RequirePermission>} />
      <Route path={routePaths.processingJobs.replace(`${routePaths.app}/`, '')} element={<RequirePermission permissions={['processing.view', 'processing.manage']}><ProcessingJobsPage /></RequirePermission>} />
      <Route path={routePaths.members.replace(`${routePaths.app}/`, '')} element={<RequirePermission permissions={['members.view', 'members.manage']}><MembersPage /></RequirePermission>} />
      <Route path={routePaths.departments.replace(`${routePaths.app}/`, '')} element={<RequirePermission permissions={['departments.view', 'departments.manage']}><DepartmentsPage /></RequirePermission>} />
      <Route path={routePaths.rolesPermissions.replace(`${routePaths.app}/`, '')} element={<RequirePermission permissions={['roles.view', 'roles.manage']}><RolesPermissionsPage /></RequirePermission>} />
      <Route path={routePaths.accessRequests.replace(`${routePaths.app}/`, '')} element={<RequirePermission permissions={['collections.view', 'documents.view', 'collections.manage', 'organization.manage']}><AccessRequestsPage /></RequirePermission>} />
      <Route path={routePaths.notifications.replace(`${routePaths.app}/`, '')} element={<NotificationsPage />} />
      <Route path={routePaths.auditLogs.replace(`${routePaths.app}/`, '')} element={<RequirePermission permissions={['audit_logs.view']}><AuditLogsPage /></RequirePermission>} />
      <Route path={routePaths.aiAnalytics.replace(`${routePaths.app}/`, '')} element={<RequireOwner><AIAnalyticsPage /></RequireOwner>} />
      <Route path={routePaths.settings.replace(`${routePaths.app}/`, '')} element={<RequirePermission permissions={['settings.view', 'settings.manage', 'organization.view']}><SettingsPage /></RequirePermission>} />
    </Route>
    <Route path="*" element={<Navigate to={routePaths.app} replace />} />
  </Routes>
}
