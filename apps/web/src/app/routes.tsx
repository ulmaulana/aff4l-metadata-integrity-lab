import { QueryClientContext, QueryClientProvider } from "@tanstack/react-query";
import { useContext, useState, type ReactNode } from "react";
import { Outlet, type RouteObject } from "react-router";
import { useMe } from "../api/queries";
import { AppShell, type Viewer } from "../components/app-shell/AppShell";
import { AccountPage, AdminPage, RegisterPage, SignInPage } from "../pages/AccountPages";
import { ContainerInspectorPage } from "../pages/ContainerInspectorPage";
import { ContainersPage } from "../pages/ContainersPage";
import { CoverageIndexPage, CoverageMatrixPage } from "../pages/CoveragePages";
import { DiffPage } from "../pages/DiffPage";
import { HomePage } from "../pages/HomePage";
import { MethodPage } from "../pages/MethodPage";
import { MutationsPage } from "../pages/MutationsPage";
import { NotFoundPage, RouteErrorPage } from "../pages/NotFoundPage";
import { RunsPage } from "../pages/RunsPage";
import { SharePage } from "../pages/SharePage";
import { HashAlgorithmProvider, useHashAlgorithm } from "./hash-algorithm";
import { createQueryClient } from "./query-client";

const LOADING: Viewer = { status: "loading" };
const SIGNED_OUT: Viewer = { status: "signed-out" };

function EnsureQueryClient({ children }: { children: ReactNode }) {
  const existing = useContext(QueryClientContext);
  const [fallback] = useState(() => (existing === undefined ? createQueryClient() : null));
  if (existing !== undefined || fallback === null) return <>{children}</>;
  return <QueryClientProvider client={fallback}>{children}</QueryClientProvider>;
}

function Shell() {
  const { algorithm } = useHashAlgorithm();
  const me = useMe();
  const viewer: Viewer = me.isPending
    ? LOADING
    : me.data?.signed_in === true && me.data.user !== null
      ? { status: "signed-in", isAdmin: me.data.user.is_admin }
      : SIGNED_OUT;

  return (
    <AppShell viewer={viewer} hashAlgorithm={algorithm}>
      <Outlet />
    </AppShell>
  );
}

function RootLayout() {
  return (
    <EnsureQueryClient>
      <HashAlgorithmProvider>
        <Shell />
      </HashAlgorithmProvider>
    </EnsureQueryClient>
  );
}

export const routes: RouteObject[] = [
  {
    element: <RootLayout />,
    children: [
      {
        errorElement: <RouteErrorPage />,
        children: [
          { index: true, element: <HomePage /> },
          { path: "containers", element: <ContainersPage /> },
          { path: "containers/:id", element: <ContainerInspectorPage /> },
          { path: "mutations", element: <MutationsPage /> },
          { path: "runs", element: <RunsPage /> },
          { path: "coverage", element: <CoverageIndexPage /> },
          { path: "coverage/:runSetId", element: <CoverageMatrixPage /> },
          { path: "diff", element: <DiffPage /> },
          { path: "method", element: <MethodPage /> },
          { path: "account", element: <AccountPage /> },
          { path: "admin", element: <AdminPage /> },
          // The share token travels in the fragment (/share#<token>), never in the path.
          { path: "share", element: <SharePage /> },
          { path: "sign-in", element: <SignInPage /> },
          { path: "register", element: <RegisterPage /> },
          { path: "*", element: <NotFoundPage /> },
        ],
      },
    ],
  },
];
