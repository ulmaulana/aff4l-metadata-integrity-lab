import { Outlet, type RouteObject } from "react-router";
import { AppShell, type Viewer } from "../components/app-shell/AppShell";
import { AccountPage, AdminPage, SignInPage } from "../pages/AccountPages";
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

/** Until the session API exists every visitor is treated as signed out. */
const SIGNED_OUT: Viewer = { status: "signed-out" };

function Shell() {
  const { algorithm, setAlgorithm } = useHashAlgorithm();
  return (
    <AppShell viewer={SIGNED_OUT} hashAlgorithm={algorithm} onHashAlgorithmChange={setAlgorithm}>
      <Outlet />
    </AppShell>
  );
}

function RootLayout() {
  return (
    <HashAlgorithmProvider>
      <Shell />
    </HashAlgorithmProvider>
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
          { path: "*", element: <NotFoundPage /> },
        ],
      },
    ],
  },
];
