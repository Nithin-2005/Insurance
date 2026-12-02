import { CircularProgress, Stack } from "@mui/material";
import { lazy, Suspense, type ReactNode } from "react";
import { Navigate, Route, Routes, useLocation } from "react-router-dom";
import { useAppSelector } from "./app/store";
import Layout from "./components/Layout";
import { isStaff } from "./features/auth/authSlice";
import ForgotPassword from "./pages/auth/ForgotPassword";
import Login from "./pages/auth/Login";
import Register from "./pages/auth/Register";

// Route-level code splitting: customers never download admin bundles
const Dashboard = lazy(() => import("./pages/customer/Dashboard"));
const Policies = lazy(() => import("./pages/customer/Policies"));
const PolicyDetail = lazy(() => import("./pages/customer/PolicyDetail"));
const Claims = lazy(() => import("./pages/customer/Claims"));
const ClaimDetail = lazy(() => import("./pages/customer/ClaimDetail"));
const Payments = lazy(() => import("./pages/customer/Payments"));
const Assistant = lazy(() => import("./pages/customer/Assistant"));
const AdminDashboard = lazy(() => import("./pages/admin/AdminDashboard"));
const Users = lazy(() => import("./pages/admin/Users"));
const PolicyMgmt = lazy(() => import("./pages/admin/PolicyMgmt"));
const ClaimsMgmt = lazy(() => import("./pages/admin/ClaimsMgmt"));
const Reports = lazy(() => import("./pages/admin/Reports"));
const AIMonitoring = lazy(() => import("./pages/admin/AIMonitoring"));

function RequireAuth({ children, staff }: { children: ReactNode; staff?: boolean }) {
  const { refreshToken, roles } = useAppSelector((s) => s.auth);
  const loc = useLocation();
  if (!refreshToken) return <Navigate to="/login" state={{ from: loc }} replace />;
  if (staff && !isStaff(roles)) return <Navigate to="/" replace />;   // UI guard; APIs enforce RBAC server-side
  return <>{children}</>;
}

const Loading = () => <Stack alignItems="center" py={10}><CircularProgress /></Stack>;

export default function App() {
  const roles = useAppSelector((s) => s.auth.roles);
  return (
    <Suspense fallback={<Loading />}>
      <Routes>
        <Route path="/login" element={<Login />} />
        <Route path="/register" element={<Register />} />
        <Route path="/forgot-password" element={<ForgotPassword />} />
        <Route element={<RequireAuth><Layout /></RequireAuth>}>
          <Route index element={isStaff(roles) ? <Navigate to="/admin" replace /> : <Dashboard />} />
          <Route path="policies" element={<Policies />} />
          <Route path="policies/:id" element={<PolicyDetail />} />
          <Route path="claims" element={<Claims />} />
          <Route path="claims/:id" element={<ClaimDetail />} />
          <Route path="payments" element={<Payments />} />
          <Route path="assistant" element={<Assistant />} />
          <Route path="admin" element={<RequireAuth staff><AdminDashboard /></RequireAuth>} />
          <Route path="admin/users" element={<RequireAuth staff><Users /></RequireAuth>} />
          <Route path="admin/policies" element={<RequireAuth staff><PolicyMgmt /></RequireAuth>} />
          <Route path="admin/claims" element={<RequireAuth staff><ClaimsMgmt /></RequireAuth>} />
          <Route path="admin/reports" element={<RequireAuth staff><Reports /></RequireAuth>} />
          <Route path="admin/ai" element={<RequireAuth staff><AIMonitoring /></RequireAuth>} />
        </Route>
        <Route path="*" element={<Navigate to="/" replace />} />
      </Routes>
    </Suspense>
  );
}
