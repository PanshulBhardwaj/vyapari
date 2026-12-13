import { StrictMode, lazy, Suspense, type ReactNode } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter, Navigate, Route, Routes, useLocation } from "react-router-dom";
import { MotionConfig } from "motion/react";
import "./index.css";
import { AuthProvider, useAuth } from "./lib/auth";
import { Spinner, ToastProvider } from "./components/ui";
import Layout from "./components/Layout";

const Landing = lazy(() => import("./pages/Landing"));
const Auth = lazy(() => import("./pages/Auth"));
const Onboarding = lazy(() => import("./pages/Onboarding"));
const Dashboard = lazy(() => import("./pages/Dashboard"));
const InvoiceList = lazy(() => import("./pages/InvoiceList"));
const Upload = lazy(() => import("./pages/Upload"));
const InvoiceReview = lazy(() => import("./pages/InvoiceReview"));
const Gst = lazy(() => import("./pages/Gst"));
const Transactions = lazy(() => import("./pages/Transactions"));
const Vendors = lazy(() => import("./pages/Vendors"));
const Analytics = lazy(() => import("./pages/Analytics"));
const Assistant = lazy(() => import("./pages/Assistant"));
const Clients = lazy(() => import("./pages/Clients"));
const Settings = lazy(() => import("./pages/Settings"));

function Loading() {
  return <div className="grid min-h-[50vh] place-items-center"><Spinner className="size-6" /></div>;
}

function Protected({ children }: { children: ReactNode }) {
  const { ready, user } = useAuth();
  const loc = useLocation();
  if (!ready) return <Loading />;
  if (!user) return <Navigate to="/login" replace state={{ from: loc.pathname }} />;
  return <>{children}</>;
}

function App() {
  const app = (el: ReactNode) => <Protected><Layout>{el}</Layout></Protected>;
  return (
    <Suspense fallback={<Loading />}>
      <Routes>
        <Route path="/" element={<Landing />} />
        <Route path="/login" element={<Auth mode="login" />} />
        <Route path="/register" element={<Auth mode="register" />} />
        <Route path="/forgot-password" element={<Auth mode="forgot" />} />
        <Route path="/reset-password" element={<Auth mode="reset" />} />
        <Route path="/verify-email" element={<Auth mode="verify" />} />
        <Route path="/onboarding" element={<Protected><Onboarding /></Protected>} />
        <Route path="/app" element={app(<Dashboard />)} />
        <Route path="/app/invoices" element={app(<InvoiceList />)} />
        <Route path="/app/invoices/upload" element={app(<Upload />)} />
        <Route path="/app/invoices/:id" element={app(<InvoiceReview />)} />
        <Route path="/app/gst" element={app(<Gst view="list" />)} />
        <Route path="/app/gst/import" element={app(<Gst view="import" />)} />
        <Route path="/app/gst/:batchId" element={app(<Gst view="batch" />)} />
        <Route path="/app/transactions" element={app(<Transactions />)} />
        <Route path="/app/vendors" element={app(<Vendors />)} />
        <Route path="/app/vendors/:id" element={app(<Vendors />)} />
        <Route path="/app/analytics" element={app(<Analytics view="expenses" />)} />
        <Route path="/app/analytics/forecast" element={app(<Analytics view="forecast" />)} />
        <Route path="/app/analytics/anomalies" element={app(<Analytics view="anomalies" />)} />
        <Route path="/app/analytics/health" element={app(<Analytics view="health" />)} />
        <Route path="/app/assistant" element={app(<Assistant />)} />
        <Route path="/app/clients" element={app(<Clients />)} />
        <Route path="/app/settings" element={app(<Settings view="org" />)} />
        <Route path="/app/profile" element={app(<Settings view="profile" />)} />
        <Route path="/app/audit" element={app(<Settings view="audit" />)} />
        <Route path="*" element={<Navigate to="/" replace />} />
      </Routes>
    </Suspense>
  );
}

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <MotionConfig reducedMotion="user">
      <BrowserRouter>
        <AuthProvider>
          <ToastProvider>
            <App />
          </ToastProvider>
        </AuthProvider>
      </BrowserRouter>
    </MotionConfig>
  </StrictMode>,
);
