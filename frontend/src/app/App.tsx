import { Navigate, Route, Routes, useLocation } from "react-router-dom";
import { ErrorBoundary } from "../components/ErrorBoundary";
import { Loading } from "../components/ui";
import { AttentionPage } from "../features/attention/AttentionPage";
import { LoginPage } from "../features/auth/LoginPage";
import { DashboardPage } from "../features/dashboard/DashboardPage";
import { DemoPage } from "../features/demo/DemoPage";
import { JobsPage } from "../features/jobs/JobsPage";
import { NotificationsPage } from "../features/notifications/NotificationsPage";
import { ParentFormPage } from "../features/parent/ParentFormPage";
import { PipelinePage } from "../features/pipeline/PipelinePage";
import { QuestionnairePage } from "../features/questionnaire/QuestionnairePage";
import { PolicyPage } from "../features/settings/PolicyPage";
import { TemplatesPage } from "../features/settings/TemplatesPage";
import { StudentDetailPage } from "../features/student/StudentDetailPage";
import { StudentAppPage } from "../features/studentApp/StudentAppPage";
import { useAuth } from "./auth";
import { Layout } from "./Layout";

function RequireStaff({ admin, children }: { admin?: boolean; children: React.ReactNode }) {
  const { user, loading } = useAuth();
  if (loading) return <Loading />;
  if (!user) return <Navigate to="/login" replace />;
  if (admin && user.role !== "admin") return <div className="p-6 text-sm text-slate-600">This page is for admins only.</div>;
  return <>{children}</>;
}

export function App() {
  const { pathname } = useLocation();
  // Covers public pages and the admin shell; Layout has its own boundary so the sidebar survives.
  return (
    <ErrorBoundary resetKey={pathname}>
      <Routes>
        {/* Public: parent portal and the simulated student app */}
        <Route path="/onboard/:token" element={<ParentFormPage />} />
        <Route path="/app" element={<StudentAppPage />} />
        <Route path="/login" element={<LoginPage />} />
        <Route
          element={
            <RequireStaff>
              <Layout />
            </RequireStaff>
          }
        >
          <Route index element={<DashboardPage />} />
          <Route path="students" element={<PipelinePage />} />
          <Route path="students/:id" element={<StudentDetailPage />} />
          <Route path="attention" element={<AttentionPage />} />
          <Route path="notifications" element={<NotificationsPage />} />
          <Route path="jobs" element={<JobsPage />} />
          <Route path="settings" element={<RequireStaff admin><PolicyPage /></RequireStaff>} />
          <Route path="templates" element={<RequireStaff admin><TemplatesPage /></RequireStaff>} />
          <Route path="questionnaire" element={<RequireStaff admin><QuestionnairePage /></RequireStaff>} />
          <Route path="demo" element={<RequireStaff admin><DemoPage /></RequireStaff>} />
        </Route>
        <Route path="*" element={<Navigate to="/" replace />} />
      </Routes>
    </ErrorBoundary>
  );
}
