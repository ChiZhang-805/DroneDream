import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { I18nProvider } from "../../src/i18n/I18nProvider";
import { SiteApp } from "../../src/site/SiteApp";
import {
  consumeDesktopProviderReturn,
  markDesktopProviderRedirect,
  rememberDesktopProviderPreference,
  takeDesktopProviderPreference,
} from "../../src/site/desktopHandoff";

// Observe the authorization request without contacting the account service or redirecting.
const requestAuthorization = vi.hoisted(() => vi.fn(() => new Promise<never>(() => {})));
vi.mock("../../src/features/auth/supabaseClient", async (importOriginal) => ({
  ...await importOriginal<typeof import("../../src/features/auth/supabaseClient")>(),
  supabaseClient: { auth: { oauth: { getAuthorizationDetails: requestAuthorization } } },
}));

const authMock = vi.hoisted(() => ({
  state: {
    account: null as {
      id: string;
      email: string;
      displayName: string;
      avatarUrl: string | null;
    } | null,
    googleEnabled: false,
    githubEnabled: false,
    slackEnabled: false,
  },
  signInWithPassword: vi.fn(async (): Promise<void> => undefined),
  sendRegistrationCode: vi.fn(async (): Promise<void> => undefined),
  verifyRegistrationCode: vi.fn(async (): Promise<void> => undefined),
  sendRecoveryCode: vi.fn(async (): Promise<void> => undefined),
  verifyRecoveryCode: vi.fn(async (): Promise<void> => undefined),
  requestPasswordReset: vi.fn(async (): Promise<void> => undefined),
  updatePassword: vi.fn(async (): Promise<void> => undefined),
  signInWithProvider: vi.fn(async (): Promise<void> => undefined),
  signOut: vi.fn(async (): Promise<void> => undefined),
}));

const accountApiMock = vi.hoisted(() => ({
  getManagedModelUsage: vi.fn(),
}));

const accountSelfServiceMock = vi.hoisted(() => ({
  deleteCurrentAccount: vi.fn(async (): Promise<void> => undefined),
}));

vi.mock("../../src/features/auth/AuthContext", () => ({
  useAuthOrLocal: () => ({
    configured: true,
    loading: false,
    passwordRecovery: false,
    account: authMock.state.account,
    googleEnabled: authMock.state.googleEnabled,
    githubEnabled: authMock.state.githubEnabled,
    slackEnabled: authMock.state.slackEnabled,
    appleEnabled: false,
    signInWithPassword: authMock.signInWithPassword,
    sendRegistrationCode: authMock.sendRegistrationCode,
    verifyRegistrationCode: authMock.verifyRegistrationCode,
    sendRecoveryCode: authMock.sendRecoveryCode,
    verifyRecoveryCode: authMock.verifyRecoveryCode,
    requestPasswordReset: authMock.requestPasswordReset,
    updatePassword: authMock.updatePassword,
    signInWithProvider: authMock.signInWithProvider,
    updateDisplayName: vi.fn(async () => undefined),
    updateAvatar: vi.fn(async () => undefined),
    signOut: authMock.signOut,
  }),
}));

vi.mock("../../src/features/settings/cloudAccess", () => ({
  getManagedModelUsage: accountApiMock.getManagedModelUsage,
}));

vi.mock("../../src/features/auth/accountService", () => ({
  deleteCurrentAccount: accountSelfServiceMock.deleteCurrentAccount,
}));

function renderOAuthPage(locale: "en" | "zh-CN" = "en") {
  window.localStorage.setItem("drone-dream:locale", locale);
  window.history.replaceState(
    null,
    "",
    "/oauth/consent?authorization_id=authorization-1",
  );
  return render(
    <I18nProvider>
      <SiteApp />
    </I18nProvider>,
  );
}

function renderHomePage() {
  window.history.replaceState(null, "", "/");
  return render(
    <I18nProvider>
      <SiteApp />
    </I18nProvider>,
  );
}

describe("public website account authentication", () => {
  beforeEach(() => {
    requestAuthorization.mockClear();
    window.localStorage.clear();
    window.sessionStorage.clear();
    authMock.state.account = null;
    authMock.state.googleEnabled = false;
    authMock.state.githubEnabled = false;
    authMock.state.slackEnabled = false;
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new Error("offline test")));
    accountApiMock.getManagedModelUsage.mockReset();
    accountSelfServiceMock.deleteCurrentAccount.mockClear();
    accountApiMock.getManagedModelUsage.mockResolvedValue({
      plan: { name: "Pro" },
      account: { billing_scope: "individual" },
    });
    [
      authMock.signInWithPassword,
      authMock.sendRegistrationCode,
      authMock.verifyRegistrationCode,
      authMock.sendRecoveryCode,
      authMock.verifyRecoveryCode,
      authMock.requestPasswordReset,
      authMock.updatePassword,
      authMock.signInWithProvider,
      authMock.signOut,
    ].forEach((mock) => mock.mockClear());
  });

  it("opens floating CoCo consultation and shared account help", async () => {
    window.history.replaceState(null, "", "/coco/");
    render(<I18nProvider><SiteApp /></I18nProvider>);
    const panel = screen.getByRole("dialog", { name: "CoCo" });
    expect(screen.queryByRole("heading", { name: /A little companion/ })).not.toBeInTheDocument();
    fireEvent.click(within(panel).getByRole("button", { name: "Privacy & data" }));
    expect(screen.getByRole("link", { name: "Full privacy policy" })).toHaveAttribute("href", "/privacy/");
    fireEvent.click(screen.getByRole("button", { name: "Back to CoCo" }));
    fireEvent.click(screen.getByRole("button", { name: "Your account" }));
    const signIn = await screen.findByRole("dialog", { name: "Sign in" });
    expect(within(signIn).getByLabelText("Email address")).toBeInTheDocument();
    fireEvent.click(within(signIn).getByRole("button", { name: "Close account dialog" }));
    fireEvent.click(screen.getByRole("button", { name: "Ask CoCo", exact: true }));
    fireEvent.click(screen.getByRole("button", { name: "Sign-in help", exact: true }));
    expect(await screen.findByRole("dialog", { name: "Recover account" })).toBeInTheDocument();
  });

  it("opens App help links directly in shared recovery", async () => {
    window.history.replaceState(null, "", "/coco/#account");
    render(<I18nProvider><SiteApp /></I18nProvider>);
    expect(await screen.findByRole("dialog", { name: "Recover account" })).toBeInTheDocument();
    expect(screen.queryByRole("dialog", { name: "CoCo" })).not.toBeInTheDocument();
  });

  it("follows CoCo help links without requiring a page reload", async () => {
    window.history.replaceState(null, "", "/coco/");
    render(<I18nProvider><SiteApp /></I18nProvider>);
    expect(screen.getByRole("dialog", { name: "CoCo" })).toBeInTheDocument();
    act(() => {
      window.history.replaceState(null, "", "/coco/#account");
      window.dispatchEvent(new HashChangeEvent("hashchange"));
    });
    expect(await screen.findByRole("dialog", { name: "Recover account" })).toBeInTheDocument();
    act(() => {
      window.history.replaceState(null, "", "/coco/#privacy");
      window.dispatchEvent(new HashChangeEvent("hashchange"));
    });
    expect(await screen.findByRole("dialog", { name: "Privacy & data" })).toBeInTheDocument();
    expect(screen.queryByRole("dialog", { name: "Recover account" })).not.toBeInTheDocument();
  });

  it("starts Google, GitHub, and Slack sign-in from circular provider buttons", async () => {
    authMock.state.googleEnabled = true;
    authMock.state.githubEnabled = true;
    authMock.state.slackEnabled = true;
    renderHomePage();

    fireEvent.click(screen.getByRole("button", { name: "Sign in" }));
    const dialog = await screen.findByRole("dialog", { name: "Sign in" });
    fireEvent.click(within(dialog).getByRole("button", { name: "Continue with GitHub" }));

    await waitFor(() => {
      expect(authMock.signInWithProvider).toHaveBeenCalledWith("github");
    });

    fireEvent.click(within(dialog).getByRole("button", { name: "Continue with Slack" }));

    await waitFor(() => {
      expect(authMock.signInWithProvider).toHaveBeenCalledWith("slack_oidc");
    });

    fireEvent.click(within(dialog).getByRole("button", { name: "Continue with Google" }));

    await waitFor(() => {
      expect(authMock.signInWithProvider).toHaveBeenCalledWith("google");
    });
  });

  afterEach(() => {
    vi.unstubAllGlobals();
    vi.unstubAllEnvs();
  });

  it("uses the uploaded avatar and limits signed-in summaries to name and plan", async () => {
    authMock.state.account = {
      id: "account-1",
      email: "pilot@example.com",
      displayName: "Pilot Rivera",
      avatarUrl: "data:image/png;base64,iVBORw0KGgo=",
    };

    const { container } = renderHomePage();
    const accountButton = screen.getByRole("button", { name: "Pilot Rivera" });
    expect(accountButton).toBeVisible();
    expect(container.querySelector(".site-account-avatar img")).toHaveAttribute(
      "src",
      authMock.state.account.avatarUrl,
    );

    fireEvent.click(accountButton);
    const menu = screen.getByRole("menu", { name: "Account" });
    expect(await within(menu).findByText("Plan: Pro")).toBeVisible();
    expect(within(menu).queryByText("pilot@example.com")).not.toBeInTheDocument();
    expect(within(menu).getByRole("menuitem", { name: "Account" })).toBeVisible();
    expect(within(menu).getByRole("menuitem", { name: "Console" })).toBeVisible();

    fireEvent.click(within(menu).getByRole("menuitem", { name: "Account" }));
    const dialog = screen.getByRole("dialog", { name: "Account" });
    expect(within(dialog).queryByRole("heading", { name: "Account" }))
      .not.toBeInTheDocument();
    expect(within(dialog).getByText("Pilot Rivera")).toBeVisible();
    expect(within(dialog).getByText("Plan: Pro")).toBeVisible();
    expect(within(dialog).queryByText("pilot@example.com")).not.toBeInTheDocument();
    expect(dialog.querySelector(".site-auth-account-avatar img")).toHaveAttribute(
      "src",
      authMock.state.account.avatarUrl,
    );

    fireEvent.click(within(dialog).getByRole("button", { name: "Sign Out" }));
    expect(authMock.signOut).toHaveBeenCalledOnce();
  });

  it("requires a separate confirmation before permanently deleting the account", async () => {
    authMock.state.account = {
      id: "account-1",
      email: "pilot@example.com",
      displayName: "Pilot Rivera",
      avatarUrl: null,
    };

    renderHomePage();
    fireEvent.click(screen.getByRole("button", { name: "Pilot Rivera" }));
    fireEvent.click(within(screen.getByRole("menu", { name: "Account" }))
      .getByRole("menuitem", { name: "Account" }));

    const dialog = screen.getByRole("dialog", { name: "Account" });
    expect(within(dialog).queryByText("Console")).not.toBeInTheDocument();
    expect(within(dialog).queryByText("Administration")).not.toBeInTheDocument();
    fireEvent.click(within(dialog).getByRole("button", { name: "Delete Account" }));
    expect(accountSelfServiceMock.deleteCurrentAccount).not.toHaveBeenCalled();

    fireEvent.click(within(dialog).getByRole("button", { name: "Permanently Delete" }));
    await waitFor(() => {
      expect(accountSelfServiceMock.deleteCurrentAccount).toHaveBeenCalledOnce();
      expect(authMock.signOut).toHaveBeenCalledOnce();
    });
  });

  it("shows the neutral person fallback only when no uploaded avatar exists", () => {
    authMock.state.account = {
      id: "account-1",
      email: "pilot@example.com",
      displayName: "Pilot Rivera",
      avatarUrl: null,
    };

    const { container } = renderHomePage();
    expect(container.querySelector(".site-account-avatar img")).not.toBeInTheDocument();
    expect(container.querySelector(".site-account-avatar svg")).toBeVisible();
  });

  it("switches between modern and classic experiences from the account menu", () => {
    authMock.state.account = {
      id: "account-1",
      email: "pilot@example.com",
      displayName: "Pilot Rivera",
      avatarUrl: null,
    };

    const modern = renderHomePage();
    fireEvent.click(screen.getByRole("button", { name: "Pilot Rivera" }));
    expect(screen.getByRole("menuitem", { name: "Classic" }))
      .toHaveAttribute("href", "/classic/");
    modern.unmount();

    window.history.replaceState(null, "", "/classic/product/");
    render(
      <I18nProvider>
        <SiteApp />
      </I18nProvider>,
    );
    fireEvent.click(screen.getByRole("button", { name: "Pilot Rivera" }));
    expect(screen.getByRole("menuitem", { name: "Modern" }))
      .toHaveAttribute("href", "/");
  });

  it("combines privacy and code-signing content in one Policies dialog", async () => {
    authMock.state.account = {
      id: "account-1",
      email: "pilot@example.com",
      displayName: "Pilot Rivera",
      avatarUrl: null,
    };

    renderHomePage();
    const accountButton = screen.getByRole("button", { name: "Pilot Rivera" });
    fireEvent.click(accountButton);

    const menu = screen.getByRole("menu", { name: "Account" });
    expect(within(menu).getAllByRole("menuitem", { name: "Policy" })).toHaveLength(1);
    expect(within(menu).queryByText("Privacy policy")).not.toBeInTheDocument();
    expect(within(menu).queryByText("Code signing policy")).not.toBeInTheDocument();
    fireEvent.click(within(menu).getByRole("menuitem", { name: "Policy" }));

    const dialog = await screen.findByRole(
      "dialog",
      { name: "Policies" },
      { timeout: 5_000 },
    );
    expect(within(dialog).getByRole("tab", { name: "Privacy" })).toHaveAttribute(
      "aria-selected",
      "true",
    );
    expect(within(dialog).getByText("Effective date: October 20, 2026")).toBeVisible();

    fireEvent.click(within(dialog).getByRole("tab", { name: "Terms" }));
    expect(within(dialog).getByText(/These Terms of Service govern/)).toBeVisible();

    fireEvent.click(within(dialog).getByRole("tab", { name: "Code signing" }));
    expect(within(dialog).getByText("Check the exact build you downloaded.")).toBeVisible();
    expect(within(dialog).getByText("Unknown publisher")).toBeVisible();
    expect(within(dialog).queryByText("Effective date: October 20, 2026")).not.toBeInTheDocument();
    expect(within(dialog).getByRole("link", { name: "Privacy policy" })).toHaveAttribute(
      "href",
      "https://github.com/ChiZhang-805/DroneDream/blob/main/SECURITY.md#dronedream-privacy-policy",
    );
    fireEvent.click(within(dialog).getByRole("button", { name: "Close policies" }));

    await waitFor(() => {
      expect(screen.queryByRole("dialog", { name: "Policies" })).not.toBeInTheDocument();
      expect(accountButton).toHaveFocus();
    });
  });

  it("opens a branded non-closable sign-in page directly for desktop OAuth", async () => {
    const { container } = renderOAuthPage();

    const dialog = await screen.findByRole("dialog", { name: "Sign in" });
    expect(
      container.querySelector('.site-auth-brand [data-brand-edition="universal"]'),
    ).toBeVisible();
    expect(within(dialog).getByLabelText("Email address")).toBeVisible();
    expect(within(dialog).getByLabelText("Password")).toBeVisible();
    expect(within(dialog).getByRole("button", { name: "Register" })).toBeVisible();
    expect(within(dialog).getByRole("button", { name: "Forgot password" })).toBeVisible();
    expect(within(dialog).queryByRole("button", { name: "Close account dialog" }))
      .not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Sign in and continue" }))
      .not.toBeInTheDocument();

    fireEvent.keyDown(window, { key: "Escape" });
    expect(screen.getByRole("dialog", { name: "Sign in" })).toBeVisible();
    fireEvent.mouseDown(container.querySelector(".site-auth-backdrop") as HTMLElement);
    expect(screen.getByRole("dialog", { name: "Sign in" })).toBeVisible();
  });

  it.each([
    ["google", "googleEnabled"],
    ["github", "githubEnabled"],
    ["slack_oidc", "slackEnabled"],
  ] as const)("continues a desktop %s preference through the configured website provider", async (provider, enabledFlag) => {
    authMock.state[enabledFlag] = true;
    rememberDesktopProviderPreference(provider);
    renderOAuthPage();

    await waitFor(() => expect(authMock.signInWithProvider).toHaveBeenCalledExactlyOnceWith(provider));
    expect(takeDesktopProviderPreference()).toBeNull();
    expect(consumeDesktopProviderReturn("authorization-other")).toBe(false);
    expect(consumeDesktopProviderReturn("authorization-1")).toBe(true);
    expect(authMock.signOut).not.toHaveBeenCalled();
    expect(screen.queryByRole("dialog", { name: "Sign in" })).not.toBeInTheDocument();
  });

  it("waits for the prior browser account to sign out before launching the selected provider", async () => {
    authMock.state.account = {
      id: "old-account", email: "old@example.com", displayName: "Old account", avatarUrl: null,
    };
    authMock.state.googleEnabled = true;
    rememberDesktopProviderPreference("google");
    let finishSignOut!: () => void;
    authMock.signOut.mockImplementationOnce(() => new Promise<void>((resolve) => { finishSignOut = resolve; }));
    renderOAuthPage();

    await waitFor(() => expect(authMock.signOut).toHaveBeenCalledOnce());
    expect(authMock.signInWithProvider).not.toHaveBeenCalled();
    expect(consumeDesktopProviderReturn("authorization-1")).toBe(false);
    await act(async () => {
      authMock.state.account = null;
      finishSignOut();
    });
    await waitFor(() => expect(authMock.signInWithProvider).toHaveBeenCalledExactlyOnceWith("google"));
  });

  it("accepts the matching authenticated provider return without signing out the new account again", async () => {
    authMock.state.account = {
      id: "returned-account", email: "pilot@example.com", displayName: "Pilot", avatarUrl: null,
    };
    markDesktopProviderRedirect("authorization-1", "google");
    const { container } = renderOAuthPage();

    await waitFor(() => expect(requestAuthorization).toHaveBeenCalledWith("authorization-1"));
    expect(container.querySelector(".site-oauth-auth-stage")).toBeInTheDocument();
    expect(screen.queryByRole("dialog", { name: "Sign in" })).not.toBeInTheDocument();
    expect(authMock.signOut).not.toHaveBeenCalled();
    expect(authMock.signInWithProvider).not.toHaveBeenCalled();
    expect(consumeDesktopProviderReturn("authorization-1")).toBe(false);
  });

  it("waits for the authenticated account before consuming a matching provider return", async () => {
    markDesktopProviderRedirect("authorization-1", "google");
    const page = renderOAuthPage();
    expect(screen.queryByRole("dialog", { name: "Sign in" })).not.toBeInTheDocument();
    expect(requestAuthorization).not.toHaveBeenCalled();
    authMock.state.account = {
      id: "returned-account", email: "pilot@example.com", displayName: "Pilot", avatarUrl: null,
    };
    page.rerender(<I18nProvider><SiteApp /></I18nProvider>);

    await waitFor(() => expect(screen.queryByRole("dialog", { name: "Sign in" })).not.toBeInTheDocument());
    await waitFor(() => expect(requestAuthorization).toHaveBeenCalledWith("authorization-1"));
    expect(page.container.querySelector(".site-oauth-auth-stage")).toBeInTheDocument();
    expect(authMock.signOut).not.toHaveBeenCalled();
    expect(consumeDesktopProviderReturn("authorization-1")).toBe(false);
  });

  it("requires fresh authentication when a provider return belongs to another request", async () => {
    authMock.state.account = {
      id: "old-account", email: "old@example.com", displayName: "Old account", avatarUrl: null,
    };
    markDesktopProviderRedirect("authorization-other", "google");
    authMock.signOut.mockImplementationOnce(async () => { authMock.state.account = null; });
    const { container } = renderOAuthPage();

    expect(await screen.findByRole("dialog", { name: "Sign in" })).toBeVisible();
    expect(authMock.signOut).toHaveBeenCalledOnce();
    expect(container.querySelector(".site-oauth-consent")).not.toBeInTheDocument();
    expect(consumeDesktopProviderReturn("authorization-other")).toBe(true);
  });

  it("does not authorize or launch a disabled preferred provider", async () => {
    rememberDesktopProviderPreference("google");
    renderOAuthPage();

    const dialog = await screen.findByRole("dialog", { name: "Sign in" });
    expect(await within(dialog).findByRole("alert"))
      .toHaveTextContent("The account request could not be completed. Please try again.");
    expect(authMock.signInWithProvider).not.toHaveBeenCalled();
    expect(consumeDesktopProviderReturn("authorization-1")).toBe(false);
  });

  it("clears a failed social continuation and binds a manual retry to the same desktop request", async () => {
    authMock.state.googleEnabled = true;
    rememberDesktopProviderPreference("google");
    authMock.signInWithProvider.mockRejectedValueOnce(new Error("private provider diagnostics"));
    renderOAuthPage();

    const dialog = await screen.findByRole("dialog", { name: "Sign in" });
    expect(await within(dialog).findByRole("alert"))
      .toHaveTextContent("The account request could not be completed. Please try again.");
    expect(dialog).not.toHaveTextContent("private provider diagnostics");
    expect(consumeDesktopProviderReturn("authorization-1")).toBe(false);
    fireEvent.click(within(dialog).getByRole("button", { name: "Continue with Google" }));
    await waitFor(() => expect(authMock.signInWithProvider).toHaveBeenCalledTimes(2));
    expect(consumeDesktopProviderReturn("authorization-1")).toBe(true);
  });

  it.each([
    "/oauth/consent",
    "/oauth/consent?authorization_id=bad%20id",
  ])(
    "shows the invalid-request state instead of locking signed-out users behind authentication at %s",
    async (url) => {
      window.history.replaceState(null, "", url);
      const { container } = render(
        <I18nProvider>
          <SiteApp />
        </I18nProvider>,
      );

      expect(await screen.findByRole("alert")).toHaveTextContent(
        "This desktop sign-in request is missing or invalid. Return to the app and try again.",
      );
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
      expect(container.querySelector(".site-auth-backdrop")).not.toBeInTheDocument();
      expect(container.querySelector(".site-oauth-consent")).toBeVisible();
    },
  );

  it("registers with email, password confirmation, and a verification code", async () => {
    renderOAuthPage();
    const signInDialog = await screen.findByRole("dialog", { name: "Sign in" });
    fireEvent.click(within(signInDialog).getByRole("button", { name: "Register" }));

    const dialog = screen.getByRole("dialog", { name: "Create account" });
    fireEvent.change(within(dialog).getByLabelText("Email address"), {
      target: { value: "new@example.com" },
    });
    fireEvent.change(within(dialog).getByLabelText("Password"), {
      target: { value: "new-password" },
    });
    fireEvent.change(within(dialog).getByLabelText("Confirm password"), {
      target: { value: "new-password" },
    });
    fireEvent.click(within(dialog).getByRole("button", { name: "Send code" }));

    await waitFor(() => {
      expect(authMock.sendRegistrationCode).toHaveBeenCalledWith("new@example.com");
    });
    fireEvent.change(within(dialog).getByLabelText("Verification code"), {
      target: { value: "123456" },
    });
    fireEvent.click(within(dialog).getByRole("button", { name: "Create account" }));

    await waitFor(() => {
      expect(authMock.verifyRegistrationCode).toHaveBeenCalledWith(
        "new@example.com",
        "123456",
        "new-password",
      );
    });
  });

  it("signs in with an emailed verification code", async () => {
    renderOAuthPage();
    const signInDialog = await screen.findByRole("dialog", { name: "Sign in" });
    fireEvent.click(within(signInDialog).getByRole("button", { name: "Forgot password" }));

    const choiceDialog = screen.getByRole("dialog", { name: "Recover account" });
    fireEvent.click(within(choiceDialog).getByRole("button", {
      name: "Sign in with an email code",
    }));

    const dialog = screen.getByRole("dialog", { name: "Email code sign-in" });
    fireEvent.change(within(dialog).getByLabelText("Email address"), {
      target: { value: "pilot@example.com" },
    });
    fireEvent.click(within(dialog).getByRole("button", { name: "Send code" }));
    await waitFor(() => {
      expect(authMock.sendRecoveryCode).toHaveBeenCalledWith("pilot@example.com");
    });
    fireEvent.change(within(dialog).getByLabelText("Verification code"), {
      target: { value: "654321" },
    });
    fireEvent.click(within(dialog).getByRole("button", { name: "Sign in" }));

    await waitFor(() => {
      expect(authMock.verifyRecoveryCode).toHaveBeenCalledWith(
        "pilot@example.com",
        "654321",
      );
    });
  });

  it("resets the password with an emailed code and signs in", async () => {
    renderOAuthPage();
    const signInDialog = await screen.findByRole("dialog", { name: "Sign in" });
    fireEvent.click(within(signInDialog).getByRole("button", { name: "Forgot password" }));
    fireEvent.click(screen.getByRole("button", {
      name: "Reset password with an email code",
    }));

    const dialog = screen.getByRole("dialog", { name: "Reset password" });
    fireEvent.change(within(dialog).getByLabelText("Email address"), {
      target: { value: "pilot@example.com" },
    });
    fireEvent.change(within(dialog).getByLabelText("Password"), {
      target: { value: "replacement-password" },
    });
    fireEvent.change(within(dialog).getByLabelText("Confirm password"), {
      target: { value: "replacement-password" },
    });
    fireEvent.click(within(dialog).getByRole("button", { name: "Send code" }));
    await waitFor(() => {
      expect(authMock.sendRecoveryCode).toHaveBeenCalledWith("pilot@example.com");
    });
    fireEvent.change(within(dialog).getByLabelText("Verification code"), {
      target: { value: "654321" },
    });
    fireEvent.click(within(dialog).getByRole("button", {
      name: "Reset password and sign in",
    }));

    await waitFor(() => {
      expect(authMock.verifyRecoveryCode).toHaveBeenCalledWith(
        "pilot@example.com",
        "654321",
        "replacement-password",
      );
    });
  });

  it("keeps the public authentication page in English when an old Chinese preference exists", async () => {
    renderOAuthPage("zh-CN");

    const dialog = await screen.findByRole("dialog", { name: "Sign in" });
    expect(within(dialog).getByLabelText("Email address")).toBeVisible();
    expect(within(dialog).getByLabelText("Password")).toBeVisible();
    expect(within(dialog).getByRole("button", { name: "Register" })).toBeVisible();
    expect(within(dialog).getByRole("button", { name: "Forgot password" })).toBeVisible();
    expect(within(dialog).queryByText("邮箱地址")).not.toBeInTheDocument();
    expect(within(dialog).queryByText("忘记密码")).not.toBeInTheDocument();
  });

  it("keeps every public registration and recovery mode in English", async () => {
    renderOAuthPage("zh-CN");

    let dialog = await screen.findByRole("dialog", { name: "Sign in" });
    fireEvent.click(within(dialog).getByRole("button", { name: "Register" }));

    dialog = screen.getByRole("dialog", { name: "Create account" });
    expect(within(dialog).getByLabelText("Email address")).toBeVisible();
    expect(within(dialog).getByLabelText("Password")).toBeVisible();
    expect(within(dialog).getByLabelText("Confirm password")).toBeVisible();
    expect(within(dialog).getByLabelText("Verification code")).toBeVisible();
    expect(within(dialog).getByRole("button", { name: "Send code" })).toBeVisible();
    expect(within(dialog).getByRole("button", { name: "Back to sign in" })).toBeVisible();

    fireEvent.click(within(dialog).getByRole("button", { name: "Back to sign in" }));
    dialog = screen.getByRole("dialog", { name: "Sign in" });
    fireEvent.click(within(dialog).getByRole("button", { name: "Forgot password" }));

    dialog = screen.getByRole("dialog", { name: "Recover account" });
    expect(within(dialog).getByRole("button", { name: "Sign in with an email code" }))
      .toBeVisible();
    expect(within(dialog).getByRole("button", { name: "Reset password with an email code" }))
      .toBeVisible();
    fireEvent.click(within(dialog).getByRole("button", { name: "Sign in with an email code" }));

    dialog = screen.getByRole("dialog", { name: "Email code sign-in" });
    expect(within(dialog).getByLabelText("Email address")).toBeVisible();
    expect(within(dialog).getByLabelText("Verification code")).toBeVisible();
    expect(within(dialog).getByRole("button", { name: "Sign in" })).toBeVisible();
    fireEvent.click(within(dialog).getByRole("button", { name: "Back to sign in" }));
    fireEvent.click(screen.getByRole("button", { name: "Forgot password" }));
    fireEvent.click(screen.getByRole("button", { name: "Reset password with an email code" }));

    dialog = screen.getByRole("dialog", { name: "Reset password" });
    expect(within(dialog).getByLabelText("Email address")).toBeVisible();
    expect(within(dialog).getByLabelText("Password")).toBeVisible();
    expect(within(dialog).getByLabelText("Confirm password")).toBeVisible();
    expect(within(dialog).getByLabelText("Verification code")).toBeVisible();
    expect(within(dialog).getByRole("button", { name: "Reset password and sign in" })).toBeVisible();
    expect(dialog).not.toHaveTextContent(
      /创建账号|邮箱地址|确认密码|邮箱验证码|忘记密码|修改密码/u,
    );
  });

  it("replaces provider failures with the public English account error", async () => {
    authMock.signInWithPassword.mockRejectedValueOnce(
      new Error("Invalid login credentials"),
    );
    renderOAuthPage("zh-CN");

    const dialog = await screen.findByRole("dialog", { name: "Sign in" });
    fireEvent.change(within(dialog).getByLabelText("Email address"), {
      target: { value: "pilot@example.com" },
    });
    fireEvent.change(within(dialog).getByLabelText("Password"), {
      target: { value: "wrong-password" },
    });
    fireEvent.click(within(dialog).getByRole("button", { name: "Sign in" }));

    expect(await within(dialog).findByRole("alert"))
      .toHaveTextContent("The account request could not be completed. Please try again.");
    expect(dialog).not.toHaveTextContent("Invalid login credentials");
  });

  it("keeps the OAuth auth page locked while a temporary session is still pending", async () => {
    let finishVerification: (() => void) | null = null;
    authMock.verifyRecoveryCode.mockImplementationOnce(() => new Promise<void>((resolve) => {
      finishVerification = resolve;
    }));
    const page = renderOAuthPage();

    let dialog = await screen.findByRole("dialog", { name: "Sign in" });
    fireEvent.click(within(dialog).getByRole("button", { name: "Forgot password" }));
    fireEvent.click(screen.getByRole("button", {
      name: "Reset password with an email code",
    }));
    dialog = screen.getByRole("dialog", { name: "Reset password" });
    fireEvent.change(within(dialog).getByLabelText("Email address"), {
      target: { value: "pilot@example.com" },
    });
    fireEvent.change(within(dialog).getByLabelText("Password"), {
      target: { value: "replacement-password" },
    });
    fireEvent.change(within(dialog).getByLabelText("Confirm password"), {
      target: { value: "replacement-password" },
    });
    fireEvent.click(within(dialog).getByRole("button", { name: "Send code" }));
    await waitFor(() => expect(authMock.sendRecoveryCode).toHaveBeenCalledOnce());
    fireEvent.change(within(dialog).getByLabelText("Verification code"), {
      target: { value: "654321" },
    });
    fireEvent.click(within(dialog).getByRole("button", {
      name: "Reset password and sign in",
    }));
    await waitFor(() => expect(authMock.verifyRecoveryCode).toHaveBeenCalledOnce());

    authMock.state.account = {
      id: "account-1",
      email: "pilot@example.com",
      displayName: "Pilot",
      avatarUrl: null,
    };
    page.rerender(
      <I18nProvider>
        <SiteApp />
      </I18nProvider>,
    );

    expect(screen.getByRole("dialog", { name: "Reset password" })).toBeVisible();
    expect(screen.queryByRole("button", { name: "Close account dialog" }))
      .not.toBeInTheDocument();
    expect(page.container.querySelector(".site-oauth-consent")).not.toBeInTheDocument();

    authMock.state.account = null;
    await act(async () => {
      finishVerification?.();
    });
  });
});
