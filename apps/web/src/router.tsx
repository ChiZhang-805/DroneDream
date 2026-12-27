import {
  Navigate,
  createBrowserRouter,
  createHashRouter,
  redirect,
} from "react-router-dom";
import type { RouteObject } from "react-router-dom";

import { Loading } from "./components/States";
import { isDesktopRuntime } from "./desktop/bridge";
import { restoredHostedConsolePath } from "./consoleRouting";
import { getDesktopStartupGateSession } from "./desktop/startupGate";
import {
  BUILD_HAS_FIELD_WORKSPACE,
  BUILD_HAS_LAB_WORKSPACE,
  BUILD_HAS_SIM_WORKSPACE,
  BUILD_EDITION,
  editionLandingPath,
} from "./edition";

function appRoutes(desktopRuntime: boolean): RouteObject[] {
  const requireDesktopReadiness = (feature: "experiment" | "job") =>
    desktopRuntime
      ? () => getDesktopStartupGateSession().status === "ready"
        ? null
        : redirect(`/desktop/setup?required=${feature}`)
      : undefined;
  const fallbackPath = editionLandingPath();
  const entryPath = desktopRuntime ? "/desktop/setup" : fallbackPath;

  return [
    {
      path: "/",
      // Direct local flight must not initialize account refresh or the
      // engineering shell. Its sibling routes retain their own startup gates.
      HydrateFallback: Loading,
      lazy: async () => {
        const { AppShell } = await import("./AppShell");
        return { Component: AppShell };
      },
      children: [
        {
          index: true,
          element: <Navigate to={entryPath} replace />,
        },
        ...(BUILD_HAS_SIM_WORKSPACE ? [{
          path: "sim",
          element: <Navigate to="/assistant" replace />,
        }] : []),
        {
          path: "assistant",
          ...(BUILD_EDITION === "autonomy"
            ? { element: <Navigate to="/autonomy" replace /> }
            : {
                lazy: async () => {
                  const { ExperimentAssistant } = await import("./pages/ExperimentAssistant");
                  return { Component: ExperimentAssistant };
                },
                loader: requireDesktopReadiness("experiment"),
              }),
        },
        {
          path: "dashboard",
          lazy: async () => {
            const { Dashboard } = await import("./pages/Dashboard");
            return { Component: Dashboard };
          },
        },
        {
          path: "jobs/new",
          lazy: async () => {
            const { NewJobRoute } = await import("./pages/JobRoute");
            return { Component: NewJobRoute };
          },
          loader: requireDesktopReadiness("experiment"),
        },
        {
          path: "jobs/:jobId",
          lazy: async () => {
            const { JobDetail } = await import("./pages/JobDetail");
            return { Component: JobDetail };
          },
          loader: requireDesktopReadiness("job"),
        },
        {
          path: "trials/:trialId",
          lazy: async () => {
            const { TrialDetail } = await import("./pages/TrialDetail");
            return { Component: TrialDetail };
          },
          loader: requireDesktopReadiness("job"),
        },
        {
          path: "history",
          lazy: async () => {
            const { History } = await import("./pages/History");
            return { Component: History };
          },
        },
        {
          path: "scenarios",
          lazy: async () => {
            const { FixedScenarios } = await import("./pages/FixedScenarios");
            return { Component: FixedScenarios };
          },
        },
        {
          path: "autonomy",
          lazy: async () => {
            const { AutonomyPlatform } = await import("./pages/AutonomyPlatform");
            return { Component: AutonomyPlatform };
          },
          children: [
            {
              index: true,
              lazy: async () => {
                const { AutonomyOverview } = await import("./pages/AutonomyPlatform");
                return { Component: AutonomyOverview };
              },
            },
            {
              path: "conversations/:conversationId",
              lazy: async () => {
                const { AutonomyOverview } = await import("./pages/AutonomyPlatform");
                return { Component: AutonomyOverview };
              },
            },
            {
              path: "conversations/:conversationId/live",
              lazy: async () => {
                const { AutonomyLive } = await import("./pages/AutonomyPlatform");
                return { Component: AutonomyLive };
              },
            },
            {
              path: "aircraft",
              lazy: async () => {
                const { AutonomyAircraft } = await import("./pages/AutonomyPlatform");
                return { Component: AutonomyAircraft };
              },
            },
            {
              path: "maps",
              lazy: async () => {
                const { AutonomyMaps } = await import("./pages/AutonomyPlatform");
                return { Component: AutonomyMaps };
              },
            },
            {
              path: "plugins",
              lazy: async () => {
                const { AutonomyPlugins } = await import("./pages/AutonomyPlugins");
                return { Component: AutonomyPlugins };
              },
            },
            {
              path: "plugins/harness",
              lazy: async () => {
                const { AutonomyHarness } = await import("./pages/AutonomyHarness");
                return { Component: AutonomyHarness };
              },
            },
            {
              path: "live",
              lazy: async () => {
                const { AutonomyLive } = await import("./pages/AutonomyPlatform");
                return { Component: AutonomyLive };
              },
            },
          ],
        },
        {
          path: "admin",
          lazy: async () => {
            const { OrganizationAdminPage } = await import("./pages/Organization");
            return { Component: OrganizationAdminPage };
          },
        },
        { path: "batches/*", loader: () => redirect("/dashboard") },
        {
          path: "compare",
          lazy: async () => {
            const { JobCompare } = await import("./pages/JobCompare");
            return { Component: JobCompare };
          },
          loader: requireDesktopReadiness("job"),
        },
        {
          path: "desktop/setup",
          lazy: async () => {
            const { DesktopSetup } = await import("./pages/DesktopSetup");
            return { Component: DesktopSetup };
          },
        },
        ...(BUILD_HAS_LAB_WORKSPACE ? [{
          path: "lab",
          lazy: async () => {
            const { LabSetup } = await import("./lab/LabSetup");
            return { Component: LabSetup };
          },
        }, {
          path: "lab/hardware",
          lazy: async () => {
            const { LabHardwareWorkspace } = await import("./lab/Hardware");
            return { Component: LabHardwareWorkspace };
          },
        }, {
          path: "lab/validation",
          lazy: async () => {
            const { LabValidationWorkspace } = await import("./lab/Validation");
            return { Component: LabValidationWorkspace };
          },
        }] : []),
        ...(BUILD_HAS_FIELD_WORKSPACE ? [{
          path: "field",
          element: <Navigate to="/field/device" replace />,
        }, {
          path: "field/:fieldPage",
          lazy: async () => {
            const { UniversalFieldApp } = await import("./field/UniversalApp");
            return { Component: UniversalFieldApp };
          },
        }] : []),
        { path: "*", loader: () => redirect(entryPath) },
      ],
    },
    {
      path: "/fly",
      HydrateFallback: Loading,
      lazy: async () => {
        const { Flight } = await import("./features/flight/Flight");
        return { Component: Flight };
      },
    },
  ];
}

export function createAppRouter(desktopRuntime = isDesktopRuntime()) {
  if (!desktopRuntime) {
    const restoredPath = restoredHostedConsolePath(
      window.location.pathname,
      window.location.search,
    );
    if (restoredPath) window.history.replaceState(null, "", restoredPath);
  }
  const routes = appRoutes(desktopRuntime);
  // A packaged Tauri app has no HTTP server to resolve a console route after a
  // WebView reload. Hash history keeps every asset request on index.html while
  // the hosted web app retains clean browser URLs and normal deep links.
  if (desktopRuntime) {
    // Select the first local scene before mounting AppShell. Deep links,
    // Runtime repair, sign-in returns and all engineering gates stay intact.
    if (!window.location.search && ["", "#", "#/"].includes(window.location.hash)) {
      try {
        if (!localStorage.getItem("DroneDream.local.flight"))
          window.history.replaceState(window.history.state, "", "#/fly");
      } catch { /* Keep the launcher accessible when storage is disabled. */ }
    }
    return createHashRouter(routes);
  }
  const pathname = window.location.pathname;
  const basename =
    pathname === "/console" || pathname.startsWith("/console/")
      ? "/console"
      : undefined;
  return createBrowserRouter(routes, basename ? { basename } : undefined);
}

export const router = createAppRouter();
