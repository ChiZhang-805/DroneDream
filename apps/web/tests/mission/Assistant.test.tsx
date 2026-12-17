import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import * as cloudModels from "../../src/features/settings/cloudAccess";
import { FieldApp } from "../../src/field/FieldApp";

const MODEL = {
  provider: "openai" as const,
  display_name: "GPT",
  model: "gpt-4.1",
  enabled: true,
  assistant_enabled: true,
  job_enabled: true,
  policy_version: 1,
};

function modelPlan(overrides: Record<string, unknown> = {}) {
  return JSON.stringify({
    summary: "Prepare a four-trial hover stability study with rollback after every candidate.",
    objective: "Reduce hover drift while preserving smooth control effort.",
    test_profile: "hover",
    trial_budget: 4,
    parameters: ["MC_ROLL_P", "MC_PITCH_P"],
    constraints: ["Capture a snapshot before every trial.", "Abort on any safety threshold breach."],
    questions: ["What operating zone will be used?"],
    ...overrides,
  });
}

function mockCatalog() {
  vi.spyOn(cloudModels, "getManagedModelCatalog").mockResolvedValue({
    generated_at: "2026-08-08T00:00:00Z",
    policy_version: 1,
    models: [MODEL],
  });
  vi.spyOn(cloudModels, "issueManagedModelGrant").mockResolvedValue({
    access_mode: "platform",
    grant: `ddg_${"a".repeat(48)}`,
    scope: "assistant",
    expires_at: "2026-08-08T01:00:00Z",
    max_calls: 1,
    gateway_base_url: "https://example.supabase.co/functions/v1/model-gateway",
    managed_model: "GPT",
    usage: {
      plan: { id: "free", name: "Free", monthly_price_cny_fen: 0, included_ai_credits: 1000, capability_set: "core-v1" },
      period: { starts_at: "2026-08-01T00:00:00Z", ends_at: "2026-09-01T00:00:00Z" },
      usage: {
        reserved_ai_credits: 0,
        consumed_ai_credits: 0,
        remaining_ai_credits: 1000,
        request_count: 0,
        input_tokens: 0,
        output_tokens: 0,
        total_tokens: 0,
        estimated_request_count: 0,
        credit_policy_version: 1,
      },
      recent_requests: [],
    },
  });
}

describe("Field Chatting workspace", () => {
  afterEach(() => vi.restoreAllMocks());

  it("starts voice input directly without an application confirmation", async () => {
    mockCatalog();
    const stopTrack = vi.fn();
    const getUserMedia = vi.fn().mockResolvedValue({
      getTracks: () => [{ stop: stopTrack }],
    });
    Object.defineProperty(navigator, "mediaDevices", {
      configurable: true,
      value: { getUserMedia },
    });
    const startRecognition = vi.fn();
    class FakeSpeechRecognition {
      lang = "";
      continuous = false;
      interimResults = false;
      maxAlternatives = 0;
      onresult = null;
      onerror = null;
      onend = null;
      start = startRecognition;
      stop = vi.fn();
      abort = vi.fn();
    }
    Object.defineProperty(window, "SpeechRecognition", {
      configurable: true,
      value: FakeSpeechRecognition,
    });

    render(<FieldApp initialLocale="en" />);
    await waitFor(() => expect(screen.getByRole("combobox", { name: "Model" })).toBeEnabled());
    expect(getUserMedia).not.toHaveBeenCalled();

    fireEvent.click(screen.getByRole("button", { name: "Voice input" }));

    await waitFor(() => {
      expect(getUserMedia).toHaveBeenCalledWith({ audio: true });
      expect(startRecognition).toHaveBeenCalledTimes(1);
    });
    expect(stopTrack).toHaveBeenCalledTimes(1);
    expect(screen.queryByText(/Allow Windows speech input/)).not.toBeInTheDocument();
  });

  it("switches the compact chat and plan panels without changing authority", async () => {
    mockCatalog();
    const { container } = render(<FieldApp initialLocale="en" />);
    await waitFor(() => expect(screen.getByRole("combobox", { name: "Model" })).toBeEnabled());
    const workspace = container.querySelector(".field-assistant-workspace");
    const chatTab = screen.getByRole("tab", { name: "Chat" });
    const planTab = screen.getByRole("tab", { name: "Experiment plan" });

    expect(workspace).toHaveAttribute("data-mobile-panel", "chat");
    expect(workspace).toHaveAttribute("data-authority", "false");
    expect(chatTab).toHaveAttribute("aria-selected", "true");
    expect(planTab).toHaveAttribute("aria-selected", "false");
    expect(chatTab).toHaveAttribute("aria-controls", "field-assistant-chat-panel");
    expect(planTab).toHaveAttribute("aria-controls", "field-assistant-plan-panel");

    fireEvent.click(planTab);

    expect(workspace).toHaveAttribute("data-mobile-panel", "plan");
    expect(chatTab).toHaveAttribute("aria-selected", "false");
    expect(planTab).toHaveAttribute("aria-selected", "true");
    expect(workspace).toHaveAttribute("data-authority", "false");
    expect(screen.getByText("Waiting for your goal")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Start controlled test" })).not.toBeInTheDocument();
  });

  it("uses the managed model to create a proposal-only Field plan", async () => {
    mockCatalog();
    const completion = vi.spyOn(cloudModels, "completeManagedModelChat").mockResolvedValue({
      model: "DroneDream Managed",
      choices: [{ message: { role: "assistant", content: modelPlan() } }],
    });
    const { container } = render(<FieldApp initialLocale="en" />);
    await waitFor(() => expect(screen.getByRole("combobox", { name: "Model" })).toBeEnabled());
    expect(screen.getByRole("heading", { name: "What real-device experiment should we prepare?" })).toBeVisible();
    const quickPrompts = ["Stable hover", "Smoother response", "Wind recovery"];
    expect(screen.getAllByRole("button").filter((button) => (
      quickPrompts.some((prompt) => button.textContent?.startsWith(prompt))
    ))).toHaveLength(3);
    expect(container.querySelector(".field-assistant-plan-card")).toBeNull();

    const composer = screen.getByLabelText(/Example: reduce hover drift/);
    fireEvent.click(screen.getByRole("button", { name: /Stable hover/ }));
    expect(composer).toHaveValue(
      "Reduce hover drift and overshoot without increasing control effort. Use short bounded trials.",
    );
    fireEvent.change(composer, {
      target: { value: "Reduce hover drift with four short trials." },
    });
    fireEvent.keyDown(composer, { key: "Enter", code: "Enter" });

    expect(await screen.findByText(/Prepare a four-trial hover stability study/)).toBeVisible();
    expect(screen.getByText("Reduce hover drift while preserving smooth control effort.")).toBeVisible();
    expect(screen.getByText("MC_ROLL_P")).toBeVisible();
    expect(screen.getByText("MC_PITCH_P")).toBeVisible();
    expect(screen.getByRole("button", { name: "Start controlled test" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Send" })).toBeDisabled();
    expect(container.querySelector("[data-authority='false']")).toBeTruthy();
    expect(container.querySelector(".field-assistant-plan-card")).toBeTruthy();
    expect(cloudModels.issueManagedModelGrant).toHaveBeenCalledWith(
      "assistant",
      expect.stringMatching(/^field-plan:/),
      "openai",
      "gpt-4.1",
    );
    const messages = completion.mock.calls[0]?.[1] ?? [];
    expect(messages[0]?.content).toContain("proposal-only Model");
    expect(messages[0]?.content).toContain("zero validated Vehicle Packs");
    expect(messages.map((message) => message.content).join("\n"))
      .not.toMatch(/gazebo|sitl|hitl|simulator/i);

    fireEvent.click(screen.getByRole("button", { name: "Review tuning controls" }));
    expect(screen.getByRole("heading", { name: "Autonomous tuning" })).toBeInTheDocument();
  });

  it("rejects a model plan outside the Field parameter allowlist", async () => {
    mockCatalog();
    vi.spyOn(cloudModels, "completeManagedModelChat").mockResolvedValue({
      model: "DroneDream Managed",
      choices: [{
        message: {
          role: "assistant",
          content: modelPlan({ parameters: ["UNREGISTERED_PARAMETER"] }),
        },
      }],
    });
    render(<FieldApp initialLocale="en" />);
    await waitFor(() => expect(screen.getByRole("combobox", { name: "Model" })).toBeEnabled());

    fireEvent.change(screen.getByLabelText(/Example: reduce hover drift/), {
      target: { value: "Tune everything." },
    });
    fireEvent.click(screen.getByRole("button", { name: "Send" }));

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Managed model returned a plan outside the Field contract.",
    );
    expect(screen.queryByText("Waiting for your goal")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Start controlled test" })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Send" })).toBeDisabled();
  });

  it("rejects duplicate parameters and unexpected model fields", async () => {
    mockCatalog();
    vi.spyOn(cloudModels, "completeManagedModelChat").mockResolvedValue({
      model: "DroneDream Managed",
      choices: [{
        message: {
          role: "assistant",
          content: modelPlan({
            parameters: ["MC_ROLL_P", "MC_ROLL_P"],
            unsafe_override: true,
          }),
        },
      }],
    });
    render(<FieldApp initialLocale="en" />);
    await waitFor(() => expect(screen.getByRole("combobox", { name: "Model" })).toBeEnabled());

    fireEvent.change(screen.getByLabelText(/Example: reduce hover drift/), {
      target: { value: "Prepare a plan with strict evidence gates." },
    });
    fireEvent.click(screen.getByRole("button", { name: "Send" }));

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Managed model returned a plan outside the Field contract.",
    );
    expect(screen.queryByRole("button", { name: "Start controlled test" })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Send" })).toBeDisabled();
  });
});
