import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { lazy, StrictMode, Suspense } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter, Navigate, Route, Routes, useLocation } from "react-router";

import { AppShell } from "@/components/app-shell";
import { ApiToasts } from "@/components/api-toasts";
import { SessionProvider, useSession } from "@/lib/session";
import { AuthPage } from "@/pages/auth-page";

import "@/styles.css";

const queryClient = new QueryClient({
  defaultOptions: { queries: { staleTime: 15_000, retry: 1 } },
});
const OverviewPage = lazy(() => import("@/pages/overview-page").then((module) => ({ default: module.OverviewPage })));
const HomePage = lazy(() =>
  import("@/pages/home-page").then((module) => ({ default: module.HomePage })),
);
const PlaygroundPage = lazy(() =>
  import("@/pages/playground-page").then((module) => ({
    default: module.PlaygroundPage,
  })),
);
const TracesPage = lazy(() =>
  import("@/pages/traces-page").then((module) => ({
    default: module.TracesPage,
  })),
);
const AnalyticsPage = lazy(() =>
  import("@/pages/analytics-page").then((module) => ({
    default: module.AnalyticsPage,
  })),
);
const ReportsPage = lazy(() => import("@/pages/reports-page").then((module) => ({ default: module.ReportsPage })));
const KnowledgePage = lazy(() =>
  import("@/pages/knowledge-page").then((module) => ({
    default: module.KnowledgePage,
  })),
);
const BenchmarksPage = lazy(() =>
  import("@/pages/benchmarks-page").then((module) => ({
    default: module.BenchmarksPage,
  })),
);
const ProvidersPage = lazy(() =>
  import("@/pages/providers-page").then((module) => ({
    default: module.ProvidersPage,
  })),
);
const AdminPage = lazy(() =>
  import("@/pages/admin-page").then((module) => ({
    default: module.AdminPage,
  })),
);

function AccountGate({ children }: { children: React.ReactNode }) {
  const { account, ready } = useSession();
  const location = useLocation();
  if (!ready) return <div className="route-loading">Checking your session…</div>;
  if (!account) return <Navigate to="/login" state={{ from: location.pathname + location.search }} replace />;
  return children;
}

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <QueryClientProvider client={queryClient}>
      <SessionProvider>
        <ApiToasts />
        <BrowserRouter>
          <Routes>
            <Route
              path="/"
              element={
                <Suspense
                  fallback={
                    <div className="route-loading">Loading NeuroRoute…</div>
                  }
                >
                  <HomePage />
                </Suspense>
              }
            />
            <Route path="/login" element={<AuthPage mode="login" />} />
            <Route path="/signup" element={<AuthPage mode="signup" />} />
            <Route path="/app" element={<AccountGate><AppShell /></AccountGate>}>
              <Route index element={<Suspense fallback={<div className="app-route-loading">Loading overview…</div>}><OverviewPage /></Suspense>} />
              <Route
                path="playground"
                element={
                  <Suspense
                    fallback={
                      <div className="app-route-loading">
                        Loading playground…
                      </div>
                    }
                  >
                    <PlaygroundPage />
                  </Suspense>
                }
              />
              <Route
                path="traces"
                element={
                  <Suspense
                    fallback={
                      <div className="app-route-loading">Loading traces…</div>
                    }
                  >
                    <TracesPage />
                  </Suspense>
                }
              />
              <Route
                path="analytics"
                element={
                  <Suspense
                    fallback={
                      <div className="app-route-loading">
                        Loading analytics…
                      </div>
                    }
                  >
                    <AnalyticsPage />
                  </Suspense>
                }
              />
              <Route path="reports" element={<Suspense fallback={<div className="app-route-loading">Loading reports…</div>}><ReportsPage /></Suspense>} />
              <Route
                path="knowledge"
                element={
                  <Suspense
                    fallback={
                      <div className="app-route-loading">
                        Loading knowledge base…
                      </div>
                    }
                  >
                    <KnowledgePage />
                  </Suspense>
                }
              />
              <Route
                path="benchmarks"
                element={
                  <Suspense
                    fallback={
                      <div className="app-route-loading">
                        Loading benchmarks…
                      </div>
                    }
                  >
                    <BenchmarksPage />
                  </Suspense>
                }
              />
              <Route
                path="providers"
                element={
                  <Suspense
                    fallback={
                      <div className="app-route-loading">
                        Loading providers…
                      </div>
                    }
                  >
                    <ProvidersPage />
                  </Suspense>
                }
              />
              <Route
                path="admin"
                element={
                  <Suspense
                    fallback={
                      <div className="app-route-loading">
                        Checking admin access…
                      </div>
                    }
                  >
                    <AdminPage />
                  </Suspense>
                }
              />
              <Route path="connect" element={<Navigate to="/app/admin" replace />} />
            </Route>
            <Route
              path="*"
              element={
                <Suspense
                  fallback={
                    <div className="route-loading">Loading NeuroRoute…</div>
                  }
                >
                  <HomePage />
                </Suspense>
              }
            />
          </Routes>
        </BrowserRouter>
      </SessionProvider>
    </QueryClientProvider>
  </StrictMode>,
);
