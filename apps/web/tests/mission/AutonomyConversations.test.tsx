import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { Link, Outlet, RouterProvider, createMemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { AutonomyConversationSidebar } from "../../src/components/MissionSidebar";
import { acquireAutonomyPlanning } from "../../src/features/autonomy/conversationActivity";
import type { AgentCoreLiveTelemetry } from "../../src/features/autonomy/agentCore";
import { PilotBar } from "../../src/features/autonomy/FlightView";
import { saveAutonomyAssetLibrary } from "../../src/features/autonomy/assetLibrary";
import { autonomyConversationPath, deleteAutonomyConversation, listAutonomyConversations, loadAutonomyConversation, newAutonomyConversation, preserveLegacyAutonomyConversation, saveAutonomyConversation, setAutonomyConversationPinned } from "../../src/features/autonomy/conversationStore";
import { defaultAutonomyWorkspace, saveAutonomyWorkspace } from "../../src/features/autonomy/workspaceStore";
import { storeAutonomyHandoff } from "../../src/features/experiment/assistantRouter";
import { registerExperimentWorkspace, updateExperimentWorkspace } from "../../src/features/experiment/workspaceRegistry";
import { I18nProvider } from "../../src/i18n/I18nProvider";
import { AgentCoreLiveMission, AutonomyLive, AutonomyMaps, AutonomyOverview, AutonomyPlatform } from "../../src/pages/AutonomyPlatform";

const mocks = vi.hoisted(() => ({ plan: vi.fn(), reconcile: vi.fn(), bindCatalog: vi.fn(), boundThread: vi.fn(), runtime: vi.fn(), evidence: vi.fn(), setup: vi.fn(), execute: vi.fn(), sources: vi.fn(), frame: vi.fn(), telemetry: vi.fn(), voiceStart: vi.fn(), voiceStop: vi.fn(), owner: null as null | { id: string } }));
const observer = vi.hoisted(() => ({ setPose: vi.fn(), setView: vi.fn(), act: vi.fn(), dispose: vi.fn() }));
vi.mock("../../src/features/autonomy/observer", () => ({
  createObserver: vi.fn(() => observer),
}));
const bootstrap = vi.hoisted(() => vi.fn());
const changeFlight = vi.hoisted(() => vi.fn());
vi.mock("../../src/features/auth/AuthContext", () => ({ useOptionalAuth: () => ({ account: mocks.owner }) }));
vi.mock("../../src/theme/ThemeProvider", () => ({ useEditionTheme: () => ({ id: "autonomy" }) }));
vi.mock("../../src/features/settings/AccessContext", async (original) => ({
  ...await original<typeof import("../../src/features/settings/AccessContext")>(),
  useModelAccess: () => ({
  settings: { accessMode: "platform", managedProvider: "kimi", managedModel: "kimi-test" },
  profiles: [], selectAccessMode: vi.fn(), selectManagedModel: vi.fn(), selectProfile: vi.fn(),
}) }));
vi.mock("../../src/components/ModelPicker", () => ({ AssistantModelPicker: () => <span>Test model picker</span> }));
vi.mock("../../src/features/experiment/useVoice", () => ({ useVoiceInput: () => ({ state: "idle", supported: true, start: mocks.voiceStart, stop: mocks.voiceStop, cancel: vi.fn() }) }));
vi.mock("../../src/features/settings/cloudAccess", async (original) => ({
  ...await original<typeof import("../../src/features/settings/cloudAccess")>(),
  DEFAULT_MANAGED_MODEL_CATALOG: [{ provider: "kimi", model: "kimi-test", available: true }],
  completeManagedModelCatalog: () => [{ provider: "kimi", model: "kimi-test", available: true }],
  managedModelAvailableForAssistant: () => true,
  getManagedModelCatalog: async () => ({ models: [] }),
}));
const pilot = vi.hoisted(() => ({ request: vi.fn(), claim: vi.fn(), steer: vi.fn() }));
vi.mock("../../src/features/autonomy/agentCore", async (original) => ({
  ...await original<typeof import("../../src/features/autonomy/agentCore")>(),
  submitAgentCoreRuntimeMessage: pilot.request,
  claimPilot: pilot.claim,
  steerPilot: pilot.steer,
  getAgentCoreStatus: async () => ({ available: true }),
  getAgentCoreBootstrap: bootstrap,
  listAgentCoreAssetSourceAdapters: async () => [],
  listAgentCoreAssetImportJobs: async () => [],
  getAgentCoreRuntimeStatus: mocks.runtime,
  getAgentCoreExecutionEvidence: mocks.evidence,
  startAgentCoreRuntimeSetup: mocks.setup,
  getAgentCoreLiveSources: mocks.sources,
  getAgentCoreLiveFrame: mocks.frame,
  getAgentCoreLiveTelemetry: mocks.telemetry,
  listAgentCoreMapResources: async () => ({ resources: [] }),
  getPreferredAirspace: async (request: { map_asset_id: string; map_content_sha256: string; vehicle_asset_id: string; vehicle_content_sha256: string }) => ({
    schema_version: "dronedream.preferred-airspace.v1",
    coordinate_frame: "ENU",
    authority: "preference-only",
    airspace_sha256: "c".repeat(64),
    snapshot_sha256: "d".repeat(64),
    binding: { sources: request, radius_m: 0.2, height_m: 0.4 },
    volumes: [[0, 0, 1, 1, 1, 1, 0, 3]],
    obstacles: [[-1, -1, 0, 1, 1, 0.2]],
  }),
}));
vi.mock("../../src/features/autonomy/corePlanning", async (original) => ({
  ...await original<typeof import("../../src/features/autonomy/corePlanning")>(),
  getBoundAgentCoreThread: mocks.boundThread,
  executeBoundAgentCoreMission: mocks.execute,
  submitRuntimeMessageToBoundAgentCore: changeFlight,
}));
vi.mock("../../src/features/autonomy/pairBinding", async (original) => ({
  ...await original<typeof import("../../src/features/autonomy/pairBinding")>(),
  bindCatalogAssetPair: mocks.bindCatalog,
  reconcileAgentCoreWorkspace: mocks.reconcile,
}));
vi.mock("../../src/features/autonomy/autonomyPlanning", async (original) => ({
  ...await original<typeof import("../../src/features/autonomy/autonomyPlanning")>(),
  planAutonomyMission: mocks.plan,
}));

// 功能：
//   构造不调用模型、不取得飞行权限的会话存储测试样本。
// 输入：
//   id：会话标识；content：用户消息。
// 输出：
//   workspace：测试会话。
function conversation(id: string, content = "拿下快递") {
  const workspace = defaultAutonomyWorkspace();
  workspace.mission = { ...workspace.mission, conversationId: id, intent: content, messages: [{ id: `message-${id}`, role: "user", content, createdAt: new Date().toISOString(), planContractId: null }] };
  return workspace;
}

// 功能：
//   构造可持久化的展示计划，以真实页面检查执行入口，不授予真实飞行权限。
// 输入：
//   id：会话标识。
// 输出：
//   workspace：含最小有效图和关联回复的测试会话。
function preparedConversation(id: string) {
  const workspace = conversation(id, "帮我取餐");
  workspace.mission.planningRunId = `revision-${id}`;
  workspace.mission.compiledPlan = { source: "agent-core", contractId: "contract-test", readiness: "simulation_ready", canExecute: true, feasible: true, routePositionsM: [{ x: -41, y: -83, z: 1.5 }, { x: 0, y: -5, z: 35 }, { x: 43, y: 55, z: 2 }, { x: 0, y: -5, z: 35 }, { x: -41, y: -83, z: 1.5 }], routeMapSha256: "a".repeat(64), routeVehicleSha256: "b".repeat(64), steps: [], issues: [], metrics: { routeLengthM: 10 }, taskGraph: { nodes: [{ task_id: "takeoff", label: "起飞", status: "pending", executor: "px4_bridge", risk: "high", fallback: "land", inserted_by: "compiler", depends_on: [] }] } } as unknown as NonNullable<typeof workspace.mission.compiledPlan>;
  workspace.mission.messages.push({ id: "plan-message", role: "assistant", content: "计划已生成", createdAt: new Date().toISOString(), planContractId: "contract-test" });
  return workspace;
}

// 功能：
//   装配实际自主任务页面与侧边栏，使用替身规划器验证导航及异步边界。
// 输入：
//   initial：初始页面地址。
// 输出：
//   router：可观测导航状态的测试路由。
function renderWorkspace(initial = "/autonomy") {
  const router = createMemoryRouter([{
    element: <><Link to="/autonomy">Chatbot</Link><AutonomyConversationSidebar ownerId="local" edition="autonomy" locale="en" /><Outlet /></>,
    children: [{ path: "/autonomy", element: <AutonomyPlatform />, children: [
      { index: true, element: <AutonomyOverview /> },
      { path: "conversations/:conversationId", element: <AutonomyOverview /> },
      { path: "conversations/:conversationId/live", element: <AutonomyLive /> },
      { path: "maps", element: <AutonomyMaps /> },
      { path: "live", element: <AutonomyLive /> },
    ] }],
  }], { initialEntries: [initial] });
  render(<I18nProvider><RouterProvider router={router} /></I18nProvider>);
  return router;
}

beforeEach(() => {
  localStorage.clear();
  sessionStorage.clear();
  mocks.owner = null;
  bootstrap.mockReset().mockResolvedValue({ plugins: [], asset_versions: [], asset_qualification_jobs: [] });
  mocks.plan.mockReset().mockResolvedValue({ compiledPlan: null, planningBrief: "你指的是哪个取件处？", planningRunId: "test-plan" });
  mocks.reconcile.mockReset().mockImplementation(async (workspace) => workspace);
  mocks.bindCatalog.mockReset().mockImplementation(async (workspace) => workspace);
  mocks.boundThread.mockReset().mockResolvedValue({ thread_id: "core-test", state: "awaiting_confirmation", messages: [] });
  mocks.runtime.mockReset().mockResolvedValue({ runtime_available: true, resources_ready: true, provisioned: true, issue: null });
  mocks.evidence.mockReset().mockImplementation(async (threadId: string) => ({ thread_id: threadId, result: null }));
  mocks.setup.mockReset().mockResolvedValue({ schema_version: "dronedream.autonomy.runtime-setup.v1", operation_id: "setup-test", phase: "queued", progress: 0, active: true, error: null, failed_phase: null, started_at: "now", updated_at: "now" });
  mocks.execute.mockReset().mockResolvedValue({ state: "executing", execution_id: "execution-test" });
  changeFlight.mockReset().mockResolvedValue({ accepted: true, message_id: "runtime-msg-test" });
  mocks.sources.mockReset().mockResolvedValue({ sources: [] });
  mocks.frame.mockReset().mockResolvedValue(new Blob(["test frame"], { type: "image/png" }));
  mocks.telemetry.mockReset().mockResolvedValue({ schema_version: "dronedream.live-telemetry.v1", mode: "simulation", coordinate_frame: "gazebo-enu", east_m: 2, north_m: 3, up_m: 4, updated_at_unix_ms: 1 });
  mocks.voiceStart.mockReset();
  mocks.voiceStop.mockReset();
});

describe("engineering flight controls", () => {
  it("waits for the matching hold and executor acknowledgement before switching modes", async () => {
    const pose: AgentCoreLiveTelemetry = {
      schema_version: "dronedream.live-telemetry.v1", mode: "simulation", coordinate_frame: "gazebo-enu",
      execution_id: "flight", plan_revision_id: "plan", phase: "TRACK", updated_at_unix_ms: 1,
      pilot: { mode: "auto", message_id: null, sequence: 0, outcome: "ready" },
    };
    pilot.request.mockResolvedValue({ message_id: "handoff" });
    pilot.claim.mockResolvedValue({ grant_token: "local" });
    pilot.steer.mockResolvedValueOnce({ sequence: 1 }).mockResolvedValueOnce({ sequence: 2 })
      .mockResolvedValueOnce({ sequence: 3 });
    const panel = (state: AgentCoreLiveTelemetry["pilot"], stale = false) =>
      <PilotBar threadId="thread" pose={{ ...pose, pilot: state }} stale={stale} chinese />;
    vi.useFakeTimers();
    const screen = render(panel(pose.pilot));
    const button = (name: string) => screen.getByRole("button", { name });
    const tick = () => act(async () => { await vi.advanceTimersByTimeAsync(270); });
    try {
      fireEvent.click(button("手动"));
      await tick();
      expect(pilot.request).toHaveBeenCalledWith("thread", "/pilot takeover", "flight", "plan");
      pose.phase = "HOLDING";
      const hold = { mode: "hold", message_id: "handoff", sequence: 0, outcome: "claimable" } as const;
      screen.rerender(panel({ ...hold, message_id: "different" }));
      await tick();
      expect(pilot.claim).not.toHaveBeenCalled();
      screen.rerender(panel(hold));
      await tick();
      expect(pilot.claim).toHaveBeenCalledExactlyOnceWith("thread", "handoff");
      expect(pilot.steer).toHaveBeenCalledTimes(1);
      expect(button("手动")).toHaveAttribute("aria-pressed", "false");
      const manual = { ...hold, mode: "manual", sequence: 1, outcome: "limited" } as const;
      screen.rerender(panel(manual));
      await tick();
      expect(button("手动")).toHaveAttribute("aria-pressed", "true");
      expect(screen.getByRole("status")).toHaveTextContent("已限制位移");
      fireEvent.keyDown(screen.getByRole("group"), { code: "KeyD" });
      screen.rerender(panel(manual, true));
      await tick();
      expect(pilot.steer).toHaveBeenCalledTimes(1);
      screen.rerender(panel(manual));
      const cockpit = screen.getByRole("group");
      act(() => cockpit.focus());
      fireEvent.keyDown(cockpit, { code: "KeyR" });
      await tick();
      expect(pilot.steer).toHaveBeenCalledTimes(1);
      fireEvent.keyDown(cockpit, { code: "KeyE" });
      fireEvent.keyDown(cockpit, { code: "KeyC" });
      await tick();
      expect(pilot.steer).toHaveBeenLastCalledWith("thread", "handoff", "local", "manual", [0, 0, -.5, 18]);
      fireEvent.keyUp(cockpit, { code: "KeyE" });
      fireEvent.keyUp(cockpit, { code: "KeyC" });
      screen.rerender(panel({ ...manual, sequence: 2 }));
      fireEvent.click(button("自主"));
      await tick();
      expect(pilot.steer).toHaveBeenLastCalledWith("thread", "handoff", "local", "resume", [0, 0, 0, 0]);
    } finally {
      screen.unmount();
      vi.useRealTimers();
    }
  });
});

describe("autonomy conversation persistence", () => {
  it.each([true, false])("keeps goal confirmation separate from execution success (Chinese=%s)", async (chinese) => {
    const workspace = defaultAutonomyWorkspace();
    workspace.mission.conversationId = "outcome-test";
    mocks.boundThread.mockResolvedValue({ thread_id: "core-test", state: "failed", messages: [{
      message_id: "outcome-message", role: "assistant", kind: "error",
      content: chinese ? "English source message" : "中文来源消息",
      metadata: { issue: "TASK_GOAL_UNCONFIRMED" }, created_at: new Date().toISOString(),
    }] });
    mocks.evidence.mockResolvedValue({ thread_id: "core-test", result: {
      status: "failed", contract_id: "mission-test", workflow_evidence_chain_head: "a".repeat(64),
      workflow_result_sha256: "b".repeat(64),
      mission_outcome: { execution_requirements_met: true, goal_status: "unconfirmed", model_review: "rejected" },
      observation_input_summary: { capture_action_count: 1, supplied_capture_count: 1, image_count: 1,
        issue_codes: ["INFLIGHT_OBSERVATION_UNCONFIRMED"] },
      completion_assessment: { accepted: false, issue_codes: ["OBSERVATION_GOAL_UNCONFIRMED"], observations: [{
        step_id: "observe-hall", record_sha256: "c".repeat(64), image_sha256: "d".repeat(64),
        status: "uncertain", findings: "A building facade is visible.",
        limitations: "The entrance sign is obscured.",
      }] },
      gates: { landing_confirmed: true }, measurements: {
        pose_sample_count: 12, ros_observation_rows: 12, minimum_goal_distance_m: 0.1, landing_state: "ON_GROUND",
      }, runtime_interruption_count: 0, plugin_hook_receipt_count: 0,
    } });
    const router = createMemoryRouter([{ path: "/", element: <AgentCoreLiveMission
      chinese={chinese} workspace={workspace} planningModel={workspace.mission.planningModel} accountId={null}
    /> }]);
    render(<I18nProvider><RouterProvider router={router} /></I18nProvider>);
    expect(await screen.findByRole("heading", { name: chinese ? "目标未确认" : "Goal unconfirmed" })).toBeVisible();
    expect(screen.getByText(chinese ? "画面审阅" : "Image review")).toBeVisible();
    expect(screen.getByText(chinese ? "飞行中的观察未能确认目标；已保留画面和判断记录。"
      : "The in-flight observation could not confirm the target. Images and review records were retained.")).toBeVisible();
    expect(screen.getByText(chinese ? "仍不确定" : "Uncertain")).toBeVisible();
    expect(screen.getByText("A building facade is visible.")).toBeVisible();
    expect(screen.getByText("The entrance sign is obscured.", { exact: false })).toBeVisible();
    expect(screen.getByText(chinese
      ? "飞行执行已通过核验，但任务目标尚未确认。请查看任务记录中的评审结果。"
      : "Flight execution passed verification, but the task goal remains unconfirmed. Review the assessment in the task record.")).toBeVisible();
  });

  it.each([true, false])("explains unavailable image review without inventing findings (Chinese=%s)", async (chinese) => {
    const workspace = defaultAutonomyWorkspace();
    workspace.mission.conversationId = "visual-unavailable";
    mocks.boundThread.mockResolvedValue({ thread_id: "visual-unavailable", state: "failed", messages: [] });
    mocks.evidence.mockResolvedValue({ thread_id: "visual-unavailable", result: {
      status: "failed", contract_id: "mission-test", workflow_evidence_chain_head: "a".repeat(64),
      workflow_result_sha256: "b".repeat(64),
      completion_assessment: { accepted: false, issue_codes: [], observations: [] },
      mission_outcome: { execution_requirements_met: true, goal_status: "unconfirmed", model_review: "unavailable" },
      observation_input_summary: { capture_action_count: 1, supplied_capture_count: 0, image_count: 0,
        issue_codes: ["COMPLETION_MODEL_IMAGE_INPUT_UNAVAILABLE"] },
      gates: { landing_confirmed: true }, measurements: {
        pose_sample_count: 12, ros_observation_rows: 12, minimum_goal_distance_m: null, landing_state: "ON_GROUND",
      }, runtime_interruption_count: 0, plugin_hook_receipt_count: 0,
    } });
    const router = createMemoryRouter([{ path: "/", element: <AgentCoreLiveMission
      chinese={chinese} workspace={workspace} planningModel={workspace.mission.planningModel} accountId={null}
    /> }]);
    render(<I18nProvider><RouterProvider router={router} /></I18nProvider>);
    expect(await screen.findByText(chinese
      ? "当前模型未声明图像输入能力，拍摄画面尚未完成审阅。"
      : "The selected model does not declare image input support. Captured images have not been reviewed.")).toBeVisible();
    expect(screen.queryByText("A building facade is visible.")).not.toBeInTheDocument();
  });

  it("restores the Chatbot prompt without submitting or replacing the mission assets", async () => {
    storeAutonomyHandoff("Bring me a coffee.");
    renderWorkspace("/autonomy?from=tuning-chat");
    await waitFor(() => expect(screen.getByRole("textbox")).toHaveValue("Bring me a coffee."));
    expect(mocks.plan).not.toHaveBeenCalled();
    expect(mocks.bindCatalog).not.toHaveBeenCalled();
  });

  it("adds a newly created parameter optimization to Conversations immediately", async () => {
    renderWorkspace();
    act(() => {
      registerExperimentWorkspace({
        id: "parameter-workspace-event",
        ownerId: "local",
        edition: "autonomy",
        name: "Optimize position control",
        source: "manual",
        activeStep: 0,
        completedSteps: [],
      });
      updateExperimentWorkspace(
        "local",
        "parameter-workspace-event",
        { status: "created" },
        "autonomy",
      );
    });

    expect(await screen.findByRole("link", { name: "Optimize position control" }))
      .toBeVisible();
  });

  it("shows Kumpula and Import map and opens an uncluttered interactive map detail", async () => {
    const workspace = defaultAutonomyWorkspace();
    workspace.mapPack.agentCoreContentSha256 = "a".repeat(64);
    workspace.aircraft.agentCoreContentSha256 = "b".repeat(64);
    saveAutonomyWorkspace("local", "autonomy", workspace);
    renderWorkspace("/autonomy/maps");

    expect(await screen.findByRole("button", { name: /Kumpula Campus/u })).toBeVisible();
    expect(screen.queryByText("Map and aircraft pair qualification")).not.toBeInTheDocument();
    expect(screen.queryByRole("region", { name: "3D UAV Corridor" })).not.toBeInTheDocument();

    const mapCard = screen.getByRole("button", { name: /Kumpula Campus/u });
    expect(screen.getByRole("region", { name: "Map repository" }).querySelectorAll("article")).toHaveLength(6);
    fireEvent.click(mapCard);
    expect(screen.queryByRole("region", { name: "3D UAV Corridor" })).not.toBeInTheDocument();

    fireEvent.doubleClick(mapCard);
    const dialog = await screen.findByRole("dialog", { name: "Kumpula Campus" });
    const corridor = await within(dialog).findByRole("img", { name: "Interactive 3D view of Kumpula Campus" });
    expect(corridor).toBeVisible();
    expect(screen.getByRole("region", { name: "Map repository" })).not.toContainElement(corridor);
  });

  it("paginates built-in, bound and imported maps together in groups of six", async () => {
    const customMap = { ...defaultAutonomyWorkspace().mapPack, id: "custom-campus", name: "Custom Campus", agentCoreAssetId: "custom-campus", compilerSceneId: null };
    saveAutonomyAssetLibrary("local", "autonomy", {
      schemaVersion: 2, aircraft: [], maps: [customMap],
      externalAssets: [1, 2, 3].map(i => ({
        schemaVersion: 1, kind: "map", id: `test-campus-${i}`, name: `Test Campus ${i}`,
        sourceApplication: "Gazebo", sourceFormat: "ddpkg", version: "0.1.0",
        maturity: "visual_only", contentSha256: "a".repeat(64), qualificationId: null,
        importedAt: "2026-11-14T00:00:00Z",
      })),
    });
    renderWorkspace("/autonomy/maps");
    const cards = within(await screen.findByRole("region", { name: "Map repository" }));
    expect(cards.getAllByRole("article")).toHaveLength(6);
    fireEvent.click(screen.getByRole("button", { name: "Next page" }));
    expect(cards.getAllByRole("article")).toHaveLength(4);
    expect(cards.getByText("Custom Campus")).toBeVisible();
    expect(cards.getAllByRole("article")[3]).toHaveTextContent("Test Campus 3");
    fireEvent.doubleClick(cards.getByRole("button", { name: "Test Campus 3" }));
    const details = within(await screen.findByRole("dialog", { name: "Test Campus 3" }));
    expect(details.getByText("Visualization only")).toBeVisible();
    fireEvent.click(details.getByRole("button", { name: "Close" }));
    expect(screen.getByRole("button", { name: "Next page" })).toBeDisabled();
    fireEvent.click(screen.getByRole("button", { name: "Previous page" }));
    expect(cards.getByText("Kumpula Campus")).toBeVisible();
  });

  it("shows the latest imported lighting revision once after loading the map repository", async () => {
    const versions = ["Daylight campus", "Original campus"].map((name, i) => ({
      asset_id: "test-campus", content_sha256: (i ? "a" : "b").repeat(64),
      kind: "map", maturity: "visual_only", asset_ir: { name },
      imported_at: i ? "2026-11-14T00:00:00Z" : "2026-11-15T00:00:00Z",
    }));
    bootstrap.mockResolvedValue({ plugins: [], asset_versions: versions, asset_qualification_jobs: [] });
    renderWorkspace("/autonomy/maps");
    fireEvent.click(await screen.findByRole("button", { name: "Next page" }));
    const cards = within(screen.getByRole("region", { name: "Map repository" }));
    expect(cards.getAllByRole("article")).toHaveLength(1);
    expect(cards.getByRole("button", { name: "Daylight campus" })).toBeVisible();
    expect(cards.queryByText("Original campus")).toBeNull();
  });

  it("uses the interface language for the built-in map repository name", async () => {
    localStorage.setItem("drone-dream:locale", "zh-CN");
    renderWorkspace("/autonomy/maps");
    expect(await screen.findByRole("button", { name: /赫尔辛基大学昆普拉校区/u })).toBeVisible();
    expect(screen.queryByRole("button", { name: /Kumpula Campus/u })).toBeNull();
  });

  it("always opens the Chatbot root as a blank new task even when an older conversation exists", async () => {
    const existing = conversation("saved", "这条旧消息不能出现在新任务页");
    saveAutonomyConversation("local", "autonomy", existing);
    saveAutonomyWorkspace("local", "autonomy", existing);
    renderWorkspace("/autonomy");
    expect(await screen.findByText("What should your drone do?")).toBeVisible();
    expect(screen.getByRole("textbox")).toHaveValue("");
    expect(screen.queryByText("这条旧消息不能出现在新任务页")).not.toBeInTheDocument();
  });

  it("isolates accounts and editions and does not create a conversation for an empty composer", () => {
    expect(listAutonomyConversations("local", "autonomy")).toEqual([]);
    saveAutonomyConversation("owner-a", "autonomy", conversation("one"));
    expect(listAutonomyConversations("owner-b", "autonomy")).toEqual([]);
    expect(listAutonomyConversations("owner-a", "universal")).toEqual([]);
    expect(loadAutonomyConversation("owner-a", "autonomy", "one")?.mission.messages).toHaveLength(1);
    expect(() => saveAutonomyConversation("owner-a", "autonomy", newAutonomyConversation(conversation("one")))).toThrow("EMPTY");
  });

  it("preserves the old singleton message once, without replacing a newer conversation", () => {
    saveAutonomyWorkspace("local", "autonomy", conversation("one", "原消息"));
    preserveLegacyAutonomyConversation("local", "autonomy");
    saveAutonomyConversation("local", "autonomy", conversation("one", "新消息"));
    preserveLegacyAutonomyConversation("local", "autonomy");
    expect(listAutonomyConversations("local", "autonomy")).toHaveLength(1);
    expect(loadAutonomyConversation("local", "autonomy", "one")?.mission.intent).toBe("新消息");
  });

  it("reports storage failure rather than claiming a conversation was saved", () => {
    const storage = { length: 0, key: () => null, getItem: () => null, setItem: () => { throw new Error("quota"); } };
    expect(() => saveAutonomyConversation("local", "autonomy", conversation("one"), storage)).toThrow("quota");
  });

  it("pins conversations ahead of recent items and deletes their saved state", () => {
    const older = conversation("older", "旧会话");
    older.mission.updatedAt = "2026-10-19T08:00:00.000Z";
    const newer = conversation("newer", "新会话");
    newer.mission.updatedAt = "2026-10-20T08:00:00.000Z";
    saveAutonomyConversation("local", "autonomy", older);
    saveAutonomyConversation("local", "autonomy", newer);
    setAutonomyConversationPinned("local", "autonomy", "older", true);
    expect(listAutonomyConversations("local", "autonomy").map(({ id, pinned }) => ({ id, pinned })))
      .toEqual([{ id: "older", pinned: true }, { id: "newer", pinned: false }]);
    deleteAutonomyConversation("local", "autonomy", "older");
    expect(loadAutonomyConversation("local", "autonomy", "older")).toBeNull();
    expect(listAutonomyConversations("local", "autonomy").map(({ id }) => id)).toEqual(["newer"]);
  });

  it("holds one planning request across route changes and releases it idempotently", () => {
    const release = acquireAutonomyPlanning("local", "autonomy", "lease-test");
    expect(acquireAutonomyPlanning("local", "autonomy", "lease-test")).toBeNull();
    release?.();
    const newer = acquireAutonomyPlanning("local", "autonomy", "lease-test");
    release?.();
    expect(acquireAutonomyPlanning("local", "autonomy", "lease-test")).toBeNull();
    newer?.();
  });
});

describe("Chatbot to independent conversation", () => {
  it("renders ordered clarification choices, supports Other, and submits a clicked answer", async () => {
    mocks.plan.mockResolvedValueOnce({
      compiledPlan: null,
      planningBrief: "请确认取餐点。",
      planningRunId: null,
      clarification: { questions: [{
        questionId: "pickup.location",
        prompt: "你希望去哪个取餐点？",
        options: [
          { optionId: "A", label: "食品储藏室", response: "去食品储藏室取餐。" },
          { optionId: "B", label: "补给站", response: "去补给站取餐。" },
        ],
        allowOther: true,
        otherLabel: "其他",
      }] },
    }).mockResolvedValueOnce({ compiledPlan: null, planningBrief: "已收到选择。", planningRunId: null });
    renderWorkspace();
    fireEvent.change(await screen.findByRole("textbox"), { target: { value: "帮我取一下外卖" } });
    fireEvent.click(screen.getByRole("button", { name: "Build mission contract" }));

    expect(await screen.findByRole("button", { name: "A食品储藏室" })).toBeVisible();
    fireEvent.click(screen.getByRole("button", { name: "C其他" }));
    expect(screen.getByRole("textbox", { name: "其他" })).toBeVisible();
    fireEvent.click(screen.getByRole("button", { name: "A食品储藏室" }));

    await waitFor(() => expect(mocks.plan).toHaveBeenCalledTimes(2));
    expect(mocks.plan.mock.calls[1][0]).toEqual(expect.objectContaining({
      instruction: "去食品储藏室取餐。",
    }));
  });

  it("uses one-line cascading mission context menus without duplicate asset links", async () => {
    renderWorkspace();
    expect(screen.queryByRole("button", { name: "Office pickup" })).toBeNull();
    fireEvent.click(await screen.findByRole("button", { name: "Mission context" }));
    const menu = screen.getByRole("menu", { name: "Mission context" });
    expect(within(menu).getByRole("menuitem", { name: "Attach mission files" })).toBeVisible();
    expect(within(menu).queryByText("Up to 8 files, 25 MB each.")).toBeNull();
    const aircraft = within(menu).getByRole("menuitem", { name: "Select aircraft" });
    expect(within(menu).getAllByText("Select aircraft")).toHaveLength(1);
    fireEvent.pointerEnter(aircraft.parentElement!);
    const aircraftMenu = screen.getByRole("menu", { name: "Select aircraft" });
    expect(within(aircraftMenu).getByRole("menuitemradio", { name: "X500 Depth" })).toBeVisible();
    expect(within(aircraftMenu).queryByText(/compatible pair/u)).toBeNull();
    fireEvent.click(within(aircraftMenu).getByRole("menuitemradio", { name: "X500 Depth" }));
    expect(within(menu).getByRole("menuitem", { name: "X500 Depth" })).toBeVisible();

    const map = within(menu).getByRole("menuitem", { name: "Select map" });
    fireEvent.pointerEnter(map.parentElement!);
    const mapMenu = screen.getByRole("menu", { name: "Select map" });
    fireEvent.click(within(mapMenu).getByRole("menuitemradio", { name: "Kumpula Campus" }));
    expect(within(menu).getByRole("menuitem", { name: "Kumpula Campus" })).toBeVisible();
    expect(within(menu).queryByRole("link", { name: "Select aircraft" })).toBeNull();
    expect(within(menu).queryByRole("link", { name: "Select map" })).toBeNull();

    fireEvent.click(screen.getByRole("button", { name: "Plan on Kumpula Campus" }));
    expect((screen.getByRole("textbox") as HTMLTextAreaElement).value)
      .toContain("X500 Depth on Kumpula Campus");
  });

  it("starts voice input directly without an application confirmation", async () => {
    renderWorkspace();
    fireEvent.click(await screen.findByRole("button", { name: "Use voice input" }));
    expect(mocks.voiceStart).toHaveBeenCalledOnce();
    expect(screen.queryByText("Allow and start")).toBeNull();
  });

  it.each(["failed", "completed"])("terminal %s state overrides an accepted start receipt", async (state) => {
    saveAutonomyConversation("local", "autonomy", preparedConversation("terminal"));
    renderWorkspace("/autonomy/conversations/terminal");
    const start = await screen.findByRole("button", { name: "开始仿真" });
    await waitFor(() => expect(start).toBeEnabled());
    mocks.boundThread.mockResolvedValue({ thread_id: "core-test", state,
      messages: state === "failed" ? [{ kind: "error", content: "运行插件加载失败" }] : [] });
    fireEvent.click(start);
    expect(await screen.findByRole("button", { name: state === "failed" ? "运行失败" : "飞行已结束" }, { timeout: 3500 })).toBeDisabled();
    expect(screen.queryByRole("button", { name: "正在运行" })).toBeNull();
    if (state === "failed") expect(screen.getByRole("alert")).toHaveTextContent("运行插件加载失败");
  });
  it("starts from the plan card, records acceptance only after the receipt, and embeds the inactive simulation viewer", async () => {
    const requested = preparedConversation("requested");
    saveAutonomyConversation("local", "autonomy", requested);
    saveAutonomyWorkspace("local", "autonomy", conversation("other", "检查另一处"));
    renderWorkspace("/autonomy/conversations/requested");
    const start = await screen.findByRole("button", { name: "开始仿真" });
    await waitFor(() => expect(start).toBeEnabled());
    expect(mocks.execute).not.toHaveBeenCalled();
    expect(mocks.boundThread).toHaveBeenCalledWith(expect.objectContaining({ conversationId: "requested" }));
    expect(screen.queryByText(/仿真正在运行/)).toBeNull();
    fireEvent.click(start);
    await waitFor(() => expect(mocks.execute).toHaveBeenCalledOnce());
    expect(mocks.execute).toHaveBeenCalledWith(expect.objectContaining({ conversationId: "requested", planRevisionId: "revision-requested" }));
    expect(await screen.findByText("已收到你的开始指令，仿真正在运行。")).toBeVisible();
    expect(screen.getByRole("button", { name: "Live 画面尚未就绪" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "打开运行画面" })).toBeVisible();
    expect(screen.getByRole("button", { name: "正在运行" })).toBeDisabled();
    expect(screen.queryByText("真实仿真执行中")).toBeNull();
  });

  it.each(["executing", "holding"])("uses the current flight for changes while %s without replacing its plan", async state => {
    const workspace = preparedConversation("amend");
    saveAutonomyConversation("local", "autonomy", workspace);
    mocks.boundThread.mockResolvedValue({ thread_id: "core-test", state, messages: [
      { role: "assistant", kind: "plan", metadata: { plan_revision_id: "revision-amend" } },
    ] });
    renderWorkspace("/autonomy/conversations/amend");
    const input = await screen.findByRole("textbox", { name: /向当前飞行发送更改|Send a change to this flight/ });
    expect(await screen.findByRole("button", { name: "打开运行画面" })).toBeVisible();
    fireEvent.change(input, { target: { value: "换个角度看看" } });
    fireEvent.submit(input.closest("form")!);
    fireEvent.submit(input.closest("form")!);
    expect(await screen.findByText("已收到更改，等待飞行系统确认。")).toBeVisible();
    expect(changeFlight).toHaveBeenCalledOnce();
    expect(changeFlight).toHaveBeenCalledWith(expect.objectContaining({
      conversationId: "amend", planRevisionId: "revision-amend", threadId: "core-test", text: "换个角度看看",
    }));
    const saved = loadAutonomyConversation("local", "autonomy", "amend")!;
    expect(saved.mission.compiledPlan?.contractId).toBe("contract-test");
    expect(saved.mission.planningRunId).toBe("revision-amend");
    expect(input).toHaveValue("");
    expect(mocks.plan).not.toHaveBeenCalled();
    expect(mocks.execute).not.toHaveBeenCalled();
  });

  it("retains the active plan, viewer and most recent instructions in a long conversation", () => {
    const workspace = preparedConversation("long");
    const receipt = "execution-accepted:revision-long";
    workspace.mission.messages.push({ id: receipt, role: "assistant", content: "已受理", createdAt: new Date().toISOString(), planContractId: null });
    for (let i = 0; i < 110; i++) {
      workspace.mission.messages.push({ ...workspace.mission.messages[0], id: `change-${i}` });
    }
    saveAutonomyConversation("local", "autonomy", workspace);
    const messages = loadAutonomyConversation("local", "autonomy", "long")!.mission.messages;
    expect(messages).toHaveLength(100);
    expect(messages.slice(0, 3).map(item => item.id)).toEqual(["plan-message", receipt, "change-12"]);
    expect(messages.at(-1)?.id).toBe("change-109");
  });

  it("keeps a rejected in-flight change in the composer and never falls back to planning", async () => {
    saveAutonomyConversation("local", "autonomy", preparedConversation("declined"));
    mocks.boundThread.mockResolvedValue({ thread_id: "core-test", state: "executing", messages: [] });
    changeFlight.mockRejectedValue(new Error("RUNTIME_MESSAGE_TOO_LATE:LANDING"));
    renderWorkspace("/autonomy/conversations/declined");
    const input = await screen.findByRole("textbox", { name: /向当前飞行发送更改|Send a change to this flight/ });
    fireEvent.change(input, { target: { value: "x".repeat(1001) } });
    fireEvent.submit(input.closest("form")!);
    expect(await screen.findByRole("alert")).toHaveTextContent("1000");
    expect(changeFlight).not.toHaveBeenCalled();
    fireEvent.change(input, { target: { value: "回来" } });
    fireEvent.submit(input.closest("form")!);
    expect(await screen.findByRole("alert")).toHaveTextContent("降落");
    expect(input).toHaveValue("回来");
    expect(loadAutonomyConversation("local", "autonomy", "declined")!.mission.planningRunId).toBe("revision-declined");
    expect(mocks.plan).not.toHaveBeenCalled();
  });

  it.each(["failed", "completed"])("keeps the goal unconfirmed when the run reports %s", async (state) => {
    saveAutonomyConversation("local", "autonomy", preparedConversation("review"));
    mocks.boundThread.mockResolvedValue({ thread_id: "core-test", state, messages: [] });
    mocks.evidence.mockResolvedValue({ thread_id: "core-test", result: {
      gates: {}, status: "failed", contract_id: "contract-test",
      mission_outcome: { execution_requirements_met: true, goal_status: "unconfirmed" },
      completion_assessment: { observations: [{ record_sha256: "r", findings: "只看到侧墙", limitations: "入口被树挡住" }] },
    } });
    renderWorkspace("/autonomy/conversations/review");
    expect(await screen.findByRole("button", { name: "目标未确认" })).toBeDisabled();
    expect(screen.getByRole("alert")).toHaveTextContent("飞行执行已通过核验");
    fireEvent.click(screen.getByText("查看观察结果"));
    expect(screen.getByText("入口被树挡住")).toBeVisible();
  });

  it("never presents an earlier plan's observations as the current result", async () => {
    saveAutonomyConversation("local", "autonomy", preparedConversation("review"));
    mocks.boundThread.mockResolvedValue({ thread_id: "core-test", state: "completed", messages: [] });
    mocks.evidence.mockResolvedValue({ thread_id: "core-test", result: {
      gates: {}, status: "completed", contract_id: "previous-plan",
      completion_assessment: { observations: [{ record_sha256: "r", findings: "之前的画面" }] },
    } });
    renderWorkspace("/autonomy/conversations/review");
    expect(await screen.findByText("暂时无法核对本次执行记录。")).toBeVisible();
    expect(screen.queryByText("之前的画面")).toBeNull();
  });

  it("clears a temporary connection error after polling recovers", async () => {
    saveAutonomyConversation("local", "autonomy", preparedConversation("reconnect"));
    mocks.boundThread.mockRejectedValueOnce(new Error("unavailable"));
    renderWorkspace("/autonomy/conversations/reconnect");
    expect(await screen.findByRole("button", { name: "正在重连" })).toBeDisabled();
    await waitFor(() => expect(screen.getByRole("button", { name: "开始仿真" })).toBeEnabled(), { timeout: 3500 });
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("shows the confirmation but prevents starting until the runtime is ready", async () => {
    const workspace = preparedConversation("not-ready");
    saveAutonomyConversation("local", "autonomy", workspace);
    mocks.runtime.mockResolvedValue({ runtime_available: false, resources_ready: false, provisioned: true, issue: "RUNTIME_NOT_READY" });
    renderWorkspace("/autonomy/conversations/not-ready");
    const start = await screen.findByRole("button", { name: "开始仿真" });
    expect(start).toBeDisabled();
    fireEvent.click(start);
    expect(mocks.execute).not.toHaveBeenCalled();
  });

  it("automatically provisions a signed runtime update and enables simulation when ready", async () => {
    const workspace = preparedConversation("auto-provision");
    saveAutonomyConversation("local", "autonomy", workspace);
    mocks.setup.mockImplementation(() => new Promise(() => {}));
    mocks.runtime
      .mockResolvedValueOnce({ runtime_available: true, resources_ready: true, provisioned: false, issue: "RUNTIME_PROVISION_REQUIRED" })
      .mockResolvedValue({ runtime_available: true, resources_ready: true, provisioned: true, issue: null });
    renderWorkspace("/autonomy/conversations/auto-provision");
    const start = await screen.findByRole("button", { name: "开始仿真" });
    expect(start).toBeDisabled();
    await waitFor(() => expect(mocks.setup).toHaveBeenCalledOnce());
    await waitFor(() => expect(start).toBeEnabled(), { timeout: 3500 });
  });

  it("does not announce acceptance after execution rejection", async () => {
    saveAutonomyConversation("local", "autonomy", preparedConversation("reject"));
    mocks.execute.mockRejectedValue(new Error("AGENT_CORE_PLAN_CHANGED_REVIEW_AGAIN"));
    renderWorkspace("/autonomy/conversations/reject");
    const start = await screen.findByRole("button", { name: "开始仿真" });
    await waitFor(() => expect(start).toBeEnabled());
    fireEvent.click(start);
    expect(await screen.findByRole("alert")).toBeVisible();
    expect(screen.queryByText(/仿真正在运行/)).toBeNull();
  });

  it("enables viewing only after a simulation camera frame decodes, not just a source flag", async () => {
    const workspace = preparedConversation("view");
    workspace.mission.messages.push({ id: "execution-accepted:revision-view", role: "assistant", content: "执行请求已受理", createdAt: new Date().toISOString(), planContractId: null });
    saveAutonomyConversation("local", "autonomy", workspace);
    mocks.boundThread.mockResolvedValue({ thread_id: "core-view", state: "executing", messages: [] });
    mocks.sources.mockResolvedValue({ sources: [{ id: "front", ready: true, mode: "simulation", transport: "agent-core-frame" }] });
    let decode: (bitmap: unknown) => void = () => {};
    vi.stubGlobal("createImageBitmap", vi.fn(() => new Promise((resolve) => { decode = resolve; })));
    renderWorkspace("/autonomy/conversations/view");
    await waitFor(() => expect(mocks.frame).toHaveBeenCalled());
    expect(screen.getByRole("button", { name: "Live 画面尚未就绪" })).toBeDisabled();
    await act(async () => decode({ width: 640, height: 480, close: vi.fn() }));
    expect(await screen.findByRole("link", { name: "在 Live 中查看" })).toHaveAttribute("href", "/autonomy/conversations/view/live?source=front&autoplay=1");
    vi.unstubAllGlobals();
  });

  it("opens the observer for real simulation positions and keeps viewing separate from flight", async () => {
    const workspace = preparedConversation("follow");
    workspace.mapPack.agentCoreAssetId = "dronedream.haining";
    workspace.mapPack.agentCoreContentSha256 = "a".repeat(64);
    mocks.telemetry.mockResolvedValue({
      schema_version: "dronedream.live-telemetry.v1", mode: "simulation", coordinate_frame: "gazebo-enu",
      east_m: 2, north_m: 3, up_m: 4, updated_at_unix_ms: 1,
      map_id: "dronedream.haining", map_content_sha256: "a".repeat(64),
      map_source_content_sha256: "d".repeat(64),
    });
    workspace.mission.messages.push({ id: "execution-accepted:revision-follow", role: "assistant", content: "执行请求已受理", createdAt: new Date().toISOString(), planContractId: null });
    saveAutonomyConversation("local", "autonomy", workspace);
    mocks.boundThread.mockResolvedValue({ thread_id: "core-follow", state: "executing", messages: [] });
    mocks.sources.mockResolvedValue({ mode: "simulation", sources: [
      { id: "gazebo-position", mode: "simulation", ready: true, kind: "gps", transport: "agent-core-telemetry" },
      { id: "gazebo-onboard", mode: "simulation", ready: true, kind: "simulation", transport: "agent-core-frame" },
    ] });
    renderWorkspace("/autonomy/conversations/follow");
    expect(await screen.findByRole("button", { name: "跟随" })).toHaveAttribute("aria-pressed", "true");
    await waitFor(() => expect(observer.setPose).toHaveBeenCalledWith(expect.objectContaining({ east_m: 2, north_m: 3 })));
    expect(screen.getByRole("link", { name: "在 Live 中查看" })).toHaveAttribute("href", "/autonomy/conversations/follow/live?source=observer&autoplay=1");
    const { createObserver } = await import("../../src/features/autonomy/observer");
    expect(createObserver).toHaveBeenCalledWith(expect.anything(),
      expect.objectContaining({ map: "haining", mapDigest: "d".repeat(64) }));
    fireEvent.click(screen.getByRole("button", { name: "自由" }));
    expect(observer.setView).toHaveBeenLastCalledWith("free");
    fireEvent.click(screen.getByRole("button", { name: "左转" }));
    expect(observer.act).toHaveBeenCalledWith("left");
    fireEvent.click(screen.getByRole("button", { name: "俯视" }));
    expect(observer.setView).toHaveBeenLastCalledWith("overhead");
    fireEvent.click(screen.getByRole("button", { name: "机载" }));
    await waitFor(() => expect(mocks.frame).toHaveBeenCalledWith("core-follow", "gazebo-onboard"));
    expect(observer.dispose).toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "关闭运行画面" }));
    expect(screen.queryByRole("button", { name: "跟随" })).toBeNull();
    expect(mocks.execute).not.toHaveBeenCalled();
  });

  it("autoplays an observer link in Live without starting a hardware source", async () => {
    const workspace = preparedConversation("observer");
    saveAutonomyConversation("local", "autonomy", workspace);
    mocks.boundThread.mockResolvedValue({ thread_id: "core-observer", state: "executing", messages: [] });
    mocks.sources.mockResolvedValue({ mode: "simulation", sources: [
      { id: "device", label: "Camera", mode: "hardware", ready: true, kind: "camera", transport: "video", url: "https://invalid.test/" },
      { id: "gazebo-position", label: "Position", mode: "simulation", ready: true, kind: "gps", transport: "agent-core-telemetry" },
    ] });
    renderWorkspace("/autonomy/conversations/observer/live?source=observer&autoplay=1");
    expect(await screen.findByRole("button", { name: /跟随|Follow/ })).toHaveAttribute("aria-pressed", "true");
    expect(document.querySelector("video")).toBeNull();
    expect(mocks.execute).not.toHaveBeenCalled();
  });

  it("opens on the projected 2D route and switches to the available simulation camera", async () => {
    const workspace = preparedConversation("map-view");
    workspace.mission.messages.push({ id: "execution-accepted:revision-map-view", role: "assistant", content: "执行请求已受理", createdAt: new Date().toISOString(), planContractId: null });
    saveAutonomyConversation("local", "autonomy", workspace);
    mocks.boundThread.mockResolvedValue({ thread_id: "core-map-view", state: "executing", messages: [] });
    mocks.sources.mockResolvedValue({ sources: [{ id: "gazebo-render", kind: "simulation", label: "Gazebo", ready: true, mode: "simulation", transport: "agent-core-frame" }] });
    vi.stubGlobal("createImageBitmap", vi.fn(async () => ({ width: 640, height: 360, close: vi.fn() })));
    const canvasContext = vi.spyOn(HTMLCanvasElement.prototype, "getContext")
      .mockImplementation((() => ({ drawImage: vi.fn() })) as unknown as HTMLCanvasElement["getContext"]);

    renderWorkspace("/autonomy/conversations/map-view");
    fireEvent.click(await screen.findByRole("button", { name: "打开运行画面" }));
    const map = await screen.findByRole("img", { name: "二维任务地图" });
    expect(map).toBeVisible();
    expect(within(map).getByText("起点 / 返航")).toBeVisible();
    expect(await within(map).findByText("无人机")).toBeVisible();
    await waitFor(() => expect(mocks.telemetry).toHaveBeenCalledWith("core-map-view"));

    const simulation = await screen.findByRole("button", { name: "仿真" });
    mocks.frame.mockClear();
    fireEvent.click(simulation);
    await waitFor(() => expect(mocks.frame).toHaveBeenCalledWith("core-map-view", "gazebo-render"));
    expect(document.querySelector('canvas[aria-label="仿真"]')).toBeVisible();
    canvasContext.mockRestore();
    vi.unstubAllGlobals();
  });

  it.each(["failed", "completed"])("does not keep waiting for a camera after the run is %s", async (state) => {
    const workspace = preparedConversation("ended");
    workspace.mission.messages.push({ id: "execution-accepted:revision-ended", role: "assistant", content: "执行请求已受理", createdAt: new Date().toISOString(), planContractId: null });
    saveAutonomyConversation("local", "autonomy", workspace);
    mocks.boundThread.mockResolvedValue({ thread_id: "core-ended", state, messages: [] });
    renderWorkspace("/autonomy/conversations/ended");
    expect(await screen.findByRole("button", { name: "Live 画面尚未就绪" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "打开运行画面" })).toBeVisible();
    expect(screen.queryByRole("button", { name: "运行已结束（无实时画面）" })).toBeNull();
    expect(mocks.frame).not.toHaveBeenCalled();
    expect(mocks.sources).not.toHaveBeenCalled();
  });

  it("refuses a deleted mission live link without silently selecting another mission", async () => {
    saveAutonomyWorkspace("local", "autonomy", conversation("other"));
    renderWorkspace("/autonomy/conversations/missing/live");
    expect(await screen.findByRole("alert")).toHaveTextContent("could not be read");
    expect(screen.queryByRole("button", { name: "确认并开始仿真" })).toBeNull();
    expect(mocks.execute).not.toHaveBeenCalled();
  });

  it("does not restore a deleted conversation when the pending model reply arrives", async () => {
    let complete: (result: unknown) => void = () => {};
    mocks.plan.mockReturnValue(new Promise((resolve) => { complete = resolve; }));
    const router = renderWorkspace();
    fireEvent.change(await screen.findByRole("textbox"), { target: { value: "去外卖点取餐" } });
    fireEvent.click(screen.getByRole("button", { name: "Build mission contract" }));
    await waitFor(() => expect(mocks.plan).toHaveBeenCalledOnce());
    vi.spyOn(window, "confirm").mockReturnValue(true);
    fireEvent.click(screen.getByRole("button", { name: "Delete conversation" }));
    await screen.findByText("What should your drone do?");
    await act(async () => { complete({ compiledPlan: null, planningBrief: "迟到的规划回复", planningRunId: "test" }); });
    expect(router.state.location.pathname).toBe("/autonomy");
    expect(listAutonomyConversations("local", "autonomy")).toEqual([]);
    expect(screen.queryByText("迟到的规划回复")).not.toBeInTheDocument();
  });

  it("stores the model title independently from the full first user message", async () => {
    mocks.plan.mockImplementation(async (input) => {
      input.onConversationTitle("去外卖点取餐");
      return { compiledPlan: null, planningBrief: "请确认取餐点", planningRunId: "title-test" };
    });
    renderWorkspace();
    fireEvent.change(await screen.findByRole("textbox"), { target: { value: "请从办公室出发帮我拿外卖然后返回" } });
    fireEvent.click(screen.getByRole("button", { name: "Build mission contract" }));
    expect(await screen.findByRole("link", { name: "去外卖点取餐" })).toBeVisible();
    expect(await screen.findByText("请确认取餐点")).toBeVisible();
    expect(screen.getByText("请从办公室出发帮我拿外卖然后返回")).toBeVisible();
    expect(mocks.plan.mock.calls[0][0].chinese).toBe(true);
  });

  it("keeps an English conversation in English while the interface is Chinese", async () => {
    localStorage.setItem("drone-dream:locale", "zh-CN");
    mocks.plan.mockResolvedValue({ compiledPlan: null, planningBrief: "Which pickup point do you mean?", planningRunId: "english-turn" });
    renderWorkspace();
    const composer = await screen.findByRole("textbox");
    fireEvent.change(composer, { target: { value: "Please collect the lab sample and return." } });
    fireEvent.submit(composer.closest("form")!);
    expect(await screen.findByText("Which pickup point do you mean?")).toBeVisible();
    expect(mocks.plan.mock.calls[0][0].chinese).toBe(false);
  });

  it("exposes the desktop pin and delete controls for every conversation", async () => {
    saveAutonomyConversation("local", "autonomy", conversation("saved", "巡检屋顶"));
    const router = renderWorkspace(autonomyConversationPath("saved"));
    fireEvent.click(await screen.findByRole("button", { name: "Pin conversation" }));
    expect(listAutonomyConversations("local", "autonomy")[0]).toMatchObject({ id: "saved", pinned: true });
    vi.spyOn(window, "confirm").mockReturnValue(true);
    fireEvent.click(screen.getByRole("button", { name: "Delete conversation" }));
    await waitFor(() => expect(router.state.location.pathname).toBe("/autonomy"));
    await waitFor(() => expect(screen.queryByRole("link", { name: "巡检屋顶" })).not.toBeInTheDocument());
  });

  it("creates and lists the first message before asset checks, even if those checks fail", async () => {
    let rejectAssets: (reason: Error) => void = () => {};
    mocks.reconcile.mockReturnValue(new Promise((_, reject) => { rejectAssets = reject; }));
    const router = renderWorkspace();
    const composer = await screen.findByRole("textbox");
    fireEvent.change(composer, { target: { value: "拿下快递" } });
    fireEvent.click(screen.getByRole("button", { name: "Build mission contract" }));
    await waitFor(() => expect(router.state.location.pathname).toMatch(/^\/autonomy\/conversations\//u));
    expect(within(screen.getByRole("region", { name: "Conversations" })).getByRole("link", { name: "领取快递" })).toBeVisible();
    expect(screen.getByLabelText("正在生成任务计划")).toBeVisible();
    await act(async () => { rejectAssets(new Error("ASSET_NOT_READY")); });
    expect(await screen.findByRole("alert")).toHaveTextContent("请检查规划模型、任务资产与运行环境后重试。（ASSET_NOT_READY）");
    expect(mocks.plan).not.toHaveBeenCalled();
    const id = listAutonomyConversations("local", "autonomy")[0].id;
    const stored = loadAutonomyConversation("local", "autonomy", id);
    expect(stored?.mission.planningError).toBeNull();
    expect(stored?.mission.messages.at(-1)).toEqual(expect.objectContaining({
      role: "assistant", kind: "error", content: "请检查规划模型、任务资产与运行环境后重试。（ASSET_NOT_READY）",
    }));
  });

  it("opens a blank Chatbot while a reply is pending and keeps that reply in its original conversation", async () => {
    let complete: (result: unknown) => void = () => {};
    mocks.plan.mockReturnValue(new Promise((resolve) => { complete = resolve; }));
    const router = renderWorkspace();
    fireEvent.change(await screen.findByRole("textbox"), { target: { value: "去取件处" } });
    fireEvent.click(screen.getByRole("button", { name: "Build mission contract" }));
    await waitFor(() => expect(mocks.plan).toHaveBeenCalledOnce());
    const firstPath = router.state.location.pathname;
    fireEvent.click(screen.getByRole("link", { name: "Chatbot" }));
    await screen.findByText("What should your drone do?");
    await act(async () => { complete({ compiledPlan: null, planningBrief: "请确认取件处", planningRunId: "test" }); });
    expect(router.state.location.pathname).toBe("/autonomy");
    expect(screen.queryByText("请确认取件处")).not.toBeInTheDocument();
    fireEvent.change(screen.getByRole("textbox"), { target: { value: "检查操场" } });
    mocks.plan.mockResolvedValue({ compiledPlan: null, planningBrief: "请确认检查范围", planningRunId: "test-2" });
    fireEvent.click(screen.getByRole("button", { name: "Build mission contract" }));
    await screen.findByText("请确认检查范围");
    expect(router.state.location.pathname).not.toBe(firstPath);
    expect(listAutonomyConversations("local", "autonomy")).toHaveLength(2);
    fireEvent.click(screen.getByRole("link", { name: "领取快递" }));
    expect(await screen.findByText("请确认取件处")).toBeVisible();
    expect(screen.queryByText("请确认检查范围")).not.toBeInTheDocument();
  });

  it("reopens a saved conversation on reload and refuses a missing id instead of loading another conversation", async () => {
    saveAutonomyConversation("local", "autonomy", conversation("saved", "恢复会话"));
    const router = renderWorkspace(autonomyConversationPath("saved"));
    expect(await screen.findByText("恢复会话", { selector: ".autonomy-conversation-message *" })).toBeVisible();
    await act(async () => { await router.navigate(autonomyConversationPath("missing")); });
    expect(await screen.findByRole("alert")).toHaveTextContent("could not be read");
    expect(screen.queryByRole("textbox")).not.toBeInTheDocument();
  });
});
