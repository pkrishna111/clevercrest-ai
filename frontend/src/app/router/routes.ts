export const routePaths = {
  app: '/app',
  dashboard: '/app/dashboard',
  search: '/app/search',
  aiAssistant: '/app/ai-assistant',
  collections: '/app/collections',
  collectionDetail: '/app/collections/:collectionId',
  documents: '/app/documents',
  documentDetail: '/app/documents/:documentId',
  documentUpload: '/app/documents/upload',
  approvalQueue: '/app/approval-queue',
  approvalQueueDetail: '/app/approval-queue/:documentId',
  processingJobs: '/app/processing-jobs',
  members: '/app/members',
  departments: '/app/departments',
  rolesPermissions: '/app/roles-permissions',
  accessRequests: '/app/access-requests',
  notifications: '/app/notifications',
  auditLogs: '/app/audit-logs',
  aiAnalytics: '/app/ai-analytics',
  settings: '/app/settings',
  login: '/login',
  register: '/register',
  verifyEmail: '/verify-email',
  // Public because the recipient is not yet a member of the inviting
  // organization; acceptance itself still requires an authenticated session.
  acceptInvitation: '/accept-invitation',
  forgotPassword: '/forgot-password',
  resetPassword: '/reset-password',
} as const

// Placeholder scaffold for routes that are reserved but not yet implemented.
// /forgot-password and /reset-password have graduated to dedicated pages
// (ForgotPasswordPage / ResetPasswordPage) and are wired up explicitly in
// AppRouter, so they are no longer listed here.
export const publicRouteDefinitions: readonly { path: string; title: string }[] = []

export const authenticatedNavigation: readonly { label: string; path: string; eyebrow: string }[] = [
  { label: 'Dashboard', path: routePaths.dashboard, eyebrow: 'Overview' },
  { label: 'Search', path: routePaths.search, eyebrow: 'Overview' },
  { label: 'AI Assistant', path: routePaths.aiAssistant, eyebrow: 'Knowledge' },
  { label: 'Collections', path: routePaths.collections, eyebrow: 'Knowledge' },
  { label: 'Documents', path: routePaths.documents, eyebrow: 'Knowledge' },
  { label: 'Access Requests', path: routePaths.accessRequests, eyebrow: 'Knowledge' },
  { label: 'Approval Queue', path: routePaths.approvalQueue, eyebrow: 'Operations' },
  { label: 'Processing Jobs', path: routePaths.processingJobs, eyebrow: 'Operations' },
  { label: 'Members', path: routePaths.members, eyebrow: 'Organization' },
  { label: 'Departments', path: routePaths.departments, eyebrow: 'Organization' },
  { label: 'Roles & Permissions', path: routePaths.rolesPermissions, eyebrow: 'Organization' },
  { label: 'AI Analytics', path: routePaths.aiAnalytics, eyebrow: 'Governance' },
  { label: 'Notifications', path: routePaths.notifications, eyebrow: 'Account' },
  { label: 'Audit Logs', path: routePaths.auditLogs, eyebrow: 'Account' },
  { label: 'Settings', path: routePaths.settings, eyebrow: 'Account' },
] as const
