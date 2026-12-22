import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import type { ReactNode } from "react";
import { RouterProvider, createMemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const launcherAuthState = vi.hoisted(() => ({
  current: {
    configured: false,
    loading: false,
    account: null as null | {
      id: string;
      email: string | null;
      displayName: string;
      avatarUrl: string | null;
    },
  },
}));

vi.mock("../../src/features/auth/AuthContext", async (importOriginal) => {
  const original =
    await importOriginal<typeof import("../../src/features/auth/AuthContext")>();
  const unavailable = async () => undefined;
  return {
    ...original,
    AuthProvider: ({ children }: { children: ReactNode }) => children,
    useAuth: () => ({
      ...launcherAuthState.current,
      googleEnabled: false,
      githubEnabled: false,
      slackEnabled: false,
      appleEnabled: false,
      signInWithPassword: unavailable,
      sendRegistrationCode: unavailable,
      verifyRegistrationCode: unavailable,
      signInWithProvider: unavailable,
      updateDisplayName: unavailable,
      updateAvatar: unavailable,
      signOut: unavailable,
    }),
  };
});

import { AppShell } from "../../src/AppShell";
import { apiClient } from "../../src/api/client";
import { I18nProvider } from "../../src/i18n/I18nProvider";
import { resetDesktopReadinessSession } from "../../src/desktop/readiness";
import { openAppSettings } from "../../src/appSettings";

const requiredComponentIds = [
  "wsl-runtime",
  "host-ownership",
  "runtime-manifest",
  "local-backend",
  "px4",
  "gazebo",
] as const;

function installDesktopBridge() {
  window.__TAURI__ = {
    core: {
      invoke: vi.fn(async (command: string) => {
        if (command === "configure_caption_menu" || command === "set_edition_caption") return null;
        if (command === "probe_system_prerequisites") {
          return {
            platform: "windows",
            supported: true,
            windows: {
              caption: "Windows 11 Pro",
              version: "10.0.26100",
              buildNumber: "26100",
              architecture: "64-bit",
            },
            wsl: { executableAvailable: true, distributions: [] },
            memory: { totalBytes: 16 * 1024 ** 3, availableBytes: 8 * 1024 ** 3 },
            disks: [],
            gpus: [],
            probeErrors: [],
          };
        }
        if (command === "probe_runtime_status" || command === "start_runtime") {
          return {
            runtimeName: "DroneDreamRuntime",
            installed: true,
            running: true,
            ready: true,
            version: "2026.07",
            dataRoot: "E:\\DroneDream",
            components: requiredComponentIds.map((id) => ({
              id,
              label: id,
              status: "ready",
              required: true,
              version: null,
              detail: null,
            })),
            diagnostics: [],
          };
        }
        throw new Error(`Unexpected command: ${command}`);
      }),
    },
  };
}

function renderLauncher() {
  const router = createMemoryRouter([
    {
      path: "/",
      element: <AppShell />,
      children: [{ path: "desktop/setup", element: <div>Launcher content</div> }],
    },
  ], { initialEntries: ["/desktop/setup"] });
  const page = render(
    <I18nProvider>
      <RouterProvider router={router} />
    </I18nProvider>,
  );
  return { ...page, router };
}

async function openSettingsWorkspace() {
  openAppSettings("general");
  return screen.findByRole("region", { name: /Settings|设置/ });
}

beforeEach(() => {
  vi.spyOn(apiClient, "getUserExperiencePreferences").mockResolvedValue({
    schema_version: "1.0",
    saved: false,
    memory_enabled: false,
    locale: null,
    default_template_key: null,
    default_track_type: null,
    default_altitude_m: null,
    retention_days: 90,
    stored_content:
      "allowlisted_preferences_and_verified_structured_job_outcomes_only",
    updated_at: null,
  });
});

afterEach(() => {
  vi.restoreAllMocks();
  resetDesktopReadinessSession();
  delete window.__TAURI__;
  window.localStorage.clear();
  window.sessionStorage.clear();
  launcherAuthState.current = {
    configured: false,
    loading: false,
    account: null,
  };
});

describe("desktop launcher chrome", () => {
  it("keeps the Universal launcher theme independent of the remembered workspace", () => {
    window.localStorage.setItem("dronedream:universal-workspace:v2", "field");
    installDesktopBridge();
    const { router } = renderLauncher();

    expect(document.documentElement).toHaveAttribute("data-brand-edition", "universal");
    expect(document.documentElement).toHaveAttribute("data-product-mode", "universal");
    expect(document.documentElement).toHaveAttribute(
      "data-theme-grants-hardware-authority",
      "false",
    );

    router.dispose();
  });

  it("does not expose a header sign-in control on the startup launcher", () => {
    launcherAuthState.current = {
      configured: true,
      loading: false,
      account: null,
    };
    installDesktopBridge();
    const { router } = renderLauncher();

    expect(screen.queryByRole("button", { name: "Account" }))
      .not.toBeInTheDocument();
    expect(document.querySelector(".launcher-account-button"))
      .not.toBeInTheDocument();
    expect(screen.queryByRole("dialog", { name: "Sign in to DroneDream" }))
      .not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Settings" })).toBeInTheDocument();
    const launcherActions = document.querySelector(".launcher-chrome-actions");
    expect(launcherActions?.querySelector(".launcher-runtime-indicator"))
      .not.toBeInTheDocument();
    expect(launcherActions?.querySelectorAll("button")).toHaveLength(1);

    router.dispose();
  });

  it("keeps pre-login defaults local and never crosses the account API boundary", async () => {
    window.localStorage.setItem("drone-dream:locale", "en");
    installDesktopBridge();
    const update = vi.spyOn(apiClient, "updateUserExperiencePreferences").mockResolvedValue({
      schema_version: "1.0",
      saved: true,
      memory_enabled: true,
      locale: "en",
      default_template_key: "hover-basics@1",
      default_track_type: "hover",
      default_altitude_m: 4,
      retention_days: 90,
      stored_content:
        "allowlisted_preferences_and_verified_structured_job_outcomes_only",
      updated_at: "2026-07-29T12:00:00Z",
      deleted_memory_count: 0,
    });
    const { router } = renderLauncher();

    expect(screen.queryByText("Checked")).not.toBeInTheDocument();
    const workspace = await openSettingsWorkspace();
    fireEvent.click(within(workspace).getByRole("tab", { name: "Memory" }));
    const memory = await within(workspace).findByLabelText(/Cross-session memory/);
    expect(apiClient.getUserExperiencePreferences).not.toHaveBeenCalled();
    expect(memory).not.toBeChecked();
    fireEvent.click(memory);
    fireEvent.change(within(workspace).getByLabelText("Default starter template"), {
      target: { value: "hover-basics@1" },
    });
    fireEvent.change(within(workspace).getByLabelText("Default track"), {
      target: { value: "hover" },
    });
    fireEvent.change(within(workspace).getByLabelText("Default altitude (m)"), {
      target: { value: "4" },
    });
    fireEvent.click(within(workspace).getByRole("button", { name: "Save personal defaults" }));

    await waitFor(() => {
      expect(within(workspace).getByText("Personal defaults saved.")).toBeVisible();
    });
    expect(update).not.toHaveBeenCalled();
    expect(within(workspace).getByText("Personal defaults saved.")).toBeVisible();
    expect(within(workspace).getByRole("button", { name: "Save memory settings" }))
      .toBeVisible();
    expect(within(workspace).getByRole("button", { name: "Save read and write access" }))
      .toBeVisible();
    expect(within(workspace).queryByRole("button", { name: "Delete defaults & memory" }))
      .not.toBeInTheDocument();

    router.dispose();
  });

  it("keeps launcher quick settings concise while the app settings event still opens the workspace", async () => {
    launcherAuthState.current = {
      configured: true,
      loading: false,
      account: {
        id: "pilot-1",
        email: "pilot@example.com",
        displayName: "DroneDream Pilot",
        avatarUrl: null,
      },
    };
    window.localStorage.setItem("drone-dream:locale", "en");
    vi.mocked(apiClient.getUserExperiencePreferences).mockResolvedValue({
      schema_version: "1.0",
      saved: true,
      memory_enabled: false,
      locale: "zh-CN",
      default_template_key: null,
      default_track_type: null,
      default_altitude_m: null,
      retention_days: 90,
      stored_content:
        "allowlisted_preferences_and_verified_structured_job_outcomes_only",
      updated_at: "2026-07-29T12:00:00Z",
    });
    installDesktopBridge();
    const { router } = renderLauncher();

    expect(screen.queryByText("Checked")).not.toBeInTheDocument();
    expect(document.querySelector(".launcher-runtime-indicator")).not.toBeInTheDocument();
    expect(screen.queryByRole("combobox", { name: "Language" })).not.toBeInTheDocument();
    const settings = screen.getByRole("button", { name: "Settings" });
    expect(settings).toHaveAttribute("aria-expanded", "false");

    fireEvent.click(settings);
    expect(settings).toHaveAttribute("aria-expanded", "true");
    const quickSettings = await screen.findByRole("dialog", { name: "Settings" });
    expect(within(quickSettings).queryByRole("group", { name: "Appearance" })).not.toBeInTheDocument();
    expect(within(quickSettings).queryByRole("button", { name: "All settings" }))
      .not.toBeInTheDocument();
    expect(quickSettings.querySelector(".quick-settings-leading-label > svg"))
      .toBeInTheDocument();
    expect(within(quickSettings).queryByRole("button", { name: /Runtime/ }))
      .not.toBeInTheDocument();
    openAppSettings("general");
    const workspace = await screen.findByRole("region", { name: "Settings" });
    expect(within(workspace).queryByRole("button", { name: "Dark" })).not.toBeInTheDocument();
    expect(screen.queryByRole("dialog", { name: "Settings" })).not.toBeInTheDocument();
    expect(within(workspace).getByRole("button", { name: "English" })).toHaveAttribute(
      "aria-pressed",
      "true",
    );
    expect(within(workspace).getByRole("button", { name: "English" }).querySelector("svg"))
      .toBeInTheDocument();
    expect(within(workspace).getByRole("button", { name: "简体中文" }).querySelector("svg"))
      .toBeInTheDocument();
    fireEvent.click(within(workspace).getByRole("button", { name: "简体中文" }));
    await waitFor(() => {
      expect(window.localStorage.getItem("drone-dream:locale")).toBe("zh-CN");
    });
    const chineseWorkspace = await screen.findByRole("region", { name: "设置" });
    expect(within(chineseWorkspace).getByRole("tablist", { name: "设置" }))
      .toHaveAttribute("aria-orientation", "vertical");
    fireEvent.click(within(chineseWorkspace).getByRole("tab", { name: "模型" }));
    expect(within(chineseWorkspace).getByRole("button", { name: /默认模型/ }))
      .toHaveAttribute("aria-pressed", "true");
    expect(within(chineseWorkspace).getByRole("link", { name: "管理订阅" }))
      .toHaveAttribute("href", "https://getdronedream.com/pricing/");
    fireEvent.click(within(chineseWorkspace).getByRole("tab", { name: "Runtime" }));
    expect(within(chineseWorkspace).getByRole("button", { name: "检查运行环境" }))
      .toBeInTheDocument();
    expect(within(chineseWorkspace).getByText("运行环境正常")).toBeInTheDocument();
    expect(within(chineseWorkspace).queryByText("界面语言")).not.toBeInTheDocument();
    expect(within(chineseWorkspace).queryByText("Simplified Chinese")).not.toBeInTheDocument();
    expect(within(chineseWorkspace).queryByText(
      "全面检查 Windows、WSL、本地后端、PX4 与 Gazebo。检查结果会在本次软件运行期间复用，除非你手动重检或真实运行发现异常。",
    )).not.toBeInTheDocument();
    fireEvent.click(within(chineseWorkspace).getByRole("button", { name: "返回应用" }));
    expect(screen.queryByRole("region", { name: "设置" })).not.toBeInTheDocument();
    await waitFor(() => expect(screen.getByRole("button", { name: "设置" })).toHaveFocus());

    router.dispose();
  });

  it("keeps Models visible but disabled before desktop sign-in", async () => {
    installDesktopBridge();
    const { router } = renderLauncher();

    const workspace = await openSettingsWorkspace();
    const modelTab = within(workspace).getByRole("tab", { name: "Models" });
    expect(modelTab).toBeVisible();
    expect(modelTab).toBeDisabled();
    expect(modelTab).toHaveAttribute("aria-disabled", "true");
    expect(within(workspace).getByRole("tab", { name: "General" })).toBeEnabled();
    expect(within(workspace).getByRole("tab", { name: "Memory" })).toBeEnabled();
    expect(within(workspace).getByRole("tab", { name: "ECE498BH" })).toBeEnabled();

    router.dispose();
  });

  it("closes quick settings with Escape and restores focus", async () => {
    window.localStorage.setItem("drone-dream:locale", "en");
    installDesktopBridge();
    const { router } = renderLauncher();
    const settings = screen.getByRole("button", { name: "Settings" });

    fireEvent.click(settings);
    fireEvent.keyDown(document, { key: "Escape" });
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    await waitFor(() => expect(settings).toHaveFocus());

    router.dispose();
  });

  it("moves keyboard focus into the complete settings workspace", async () => {
    window.localStorage.setItem("drone-dream:locale", "en");
    installDesktopBridge();
    const { router } = renderLauncher();

    fireEvent.click(screen.getByRole("button", { name: "Settings" }));
    const quickSettings = await screen.findByRole("dialog", { name: "Settings" });
    expect(within(quickSettings).queryByRole("button", { name: "All settings" }))
      .not.toBeInTheDocument();
    openAppSettings("general");
    const workspace = await screen.findByRole("region", { name: "Settings" });
    const selectedTab = within(workspace).getByRole("tab", { name: "General" });
    await waitFor(() => expect(selectedTab).toHaveFocus());
    expect(workspace).toContainElement(document.activeElement as HTMLElement);

    router.dispose();
  });

  it("shows warning details and updates to a red result after a manual full check", async () => {
    window.localStorage.setItem("drone-dream:locale", "en");
    let runtimeProbeCount = 0;
    const readyRuntime = {
      runtimeName: "DroneDreamRuntime",
      installed: true,
      running: true,
      ready: true,
      version: "2026.07",
      dataRoot: "E:\\DroneDream",
      components: requiredComponentIds.map((id) => ({
        id,
        label: id,
        status: "ready",
        required: true,
        version: null,
        detail: null,
      })),
      diagnostics: ["Optional GPU telemetry is unavailable."],
    };
    const missingRuntime = {
      ...readyRuntime,
      installed: false,
      running: false,
      ready: false,
      dataRoot: null,
      components: readyRuntime.components.map((component) => ({
        ...component,
        status: "missing",
      })),
      diagnostics: ["Runtime installation was not found."],
    };
    window.__TAURI__ = {
      core: {
        invoke: vi.fn(async (command: string) => {
          if (command === "configure_caption_menu" || command === "set_edition_caption") return null;
          if (command === "probe_system_prerequisites") {
            return {
              platform: "windows",
              supported: true,
              windows: {
                caption: "Windows 11 Pro",
                version: "10.0.26100",
                buildNumber: "26100",
                architecture: "64-bit",
              },
              wsl: { executableAvailable: true, distributions: [] },
              memory: { totalBytes: 16 * 1024 ** 3, availableBytes: 8 * 1024 ** 3 },
              disks: [],
              gpus: [],
              probeErrors: [],
            };
          }
          if (command === "probe_runtime_status") {
            runtimeProbeCount += 1;
            return runtimeProbeCount === 1 ? readyRuntime : missingRuntime;
          }
          throw new Error(`Unexpected command: ${command}`);
        }),
      },
    };
    const { router } = renderLauncher();

    const workspace = await openSettingsWorkspace();
    fireEvent.click(within(workspace).getByRole("tab", { name: /Runtime/ }));
    expect(await within(workspace).findByText("Ready with warnings")).toBeInTheDocument();
    expect(within(workspace).getByRole("list", { name: "View details" }))
      .toBeVisible();
    expect(within(workspace).getByText("Optional GPU telemetry is unavailable.")).toBeInTheDocument();
    expect(within(workspace).getByText("Optional GPU telemetry is unavailable.").closest(
      ".settings-runtime-diagnostics",
    )).toBeInTheDocument();

    fireEvent.click(within(workspace).getByRole("button", { name: "Check environment" }));
    await waitFor(() => {
      expect(within(workspace).getByText("Environment unavailable"))
        .toBeInTheDocument();
    }, { timeout: 7_000 });
    expect(within(workspace).getByText("DroneDreamRuntime is not installed.")).toBeInTheDocument();
    expect(runtimeProbeCount).toBe(2);

    router.dispose();
  }, 12_000);
});
