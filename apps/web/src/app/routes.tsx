import { QueryClientProvider } from "@tanstack/react-query";
import { useState } from "react";
import { Outlet, type RouteObject } from "react-router";
import { useViewer } from "../api/account";
import { AppShell } from "../components/app-shell/AppShell";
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

/** The sidebar with the session from GET /api/me (Sign in, or Account and Admin). */
function Shell() {
  const { algorithm } = useHashAlgorithm();
  return (
    <AppShell viewer={useViewer()} hashAlgorithm={algorithm}>
      <Outlet />
    </AppShell>
  );
}

/** One query client for the app's lifetime, inside the routes so every render of them has one. */
function RootLayout() {
  const [queryClient] = useState(createQueryClient);
  return (
    <QueryClientProvider client={queryClient}>
      <HashAlgorithmProvider>
        <Shell />
      </HashAlgorithmProvider>
    </QueryClientProvider>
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
