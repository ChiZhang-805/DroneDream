import {
  Airplay,
  ArrowUp,
  Blocks,
  Cable,
  Camera,
  ChevronLeft,
  ChevronRight,
  CircleUserRound,
  Cpu,
  GitBranch,
  Globe2,
  Layers3,
  MapPin,
  Mic,
  Paperclip,
  Orbit,
  Plus,
  Power,
  Route,
  ShieldCheck,
  Trash2,
  Upload,
  Play,
  Square,
  VideoOff,
  Video,
  X,
} from "lucide-react";
import {
  useCallback,
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
  type Dispatch,
  type FormEvent,
  type SetStateAction,
  type SVGProps,
} from "react";
import {
  Link,
  NavLink,
  Outlet,
  useLocation,
  useNavigate,
  useOutletContext,
} from "react-router-dom";

import type { BrandEditionId } from "../brand/tokens";
import { apiClient } from "../api/client";
import { openAppSettings } from "../appSettings";
import { MapImportDialog } from "../features/autonomy/MapImport";
import { AircraftImportDialog } from "../features/autonomy/AircraftImport";
import { AssetInterpretButton } from "../features/autonomy/AssetInterpret";
import { AUTONOMY_CONVERSATIONS_CHANGED, autonomyConversationId, autonomyConversationPath, loadAutonomyConversation, newAutonomyConversation, preserveLegacyAutonomyConversation, saveAutonomyConversation, isAutonomyConversationDeleted, listAutonomyConversations, updateAutonomyConversation } from "../features/autonomy/conversationStore";
import { acquireAutonomyPlanning, useAutonomyPlanning, useAutonomyProgress, publishAutonomyProgress } from "../features/autonomy/conversationActivity";
import { PreparationProgress } from "../features/autonomy/PreparationProgress";
import { FlightView } from "../features/autonomy/FlightView";
import { hasObserver, useCameraFrame } from "../features/autonomy/live";
import { MissionPlanCard } from "../features/autonomy/PlanCard";
import { conversationUsesChinese, taskUsesChinese } from "../features/autonomy/missionPresentation";
import {
  clarificationBrief,
  clarificationOptionAnswer,
  clarificationOptionDisplayAnswer,
  clarificationOtherAnswer,
  presentAutonomyClarification,
} from "../features/autonomy/clarificationPresentation";
import { RepositoryAsset3DView, type CatalogBuildingSelection, type CatalogMapMetadata, type CatalogVehicleMetadata } from "../features/autonomy/AssetPreview";
import {
  catalogAssetDefinitions,
  catalogAssetKey,
  catalogAssetPresentation,
  unrepresentedExternalAssets,
  type CatalogAssetKind,
} from "../features/autonomy/assetPresentation";
import { bindCatalogAssetPair, bindVerifiedAssetPair, externalAssetReferenceFromVersion, reconcileAgentCoreWorkspace } from "../features/autonomy/pairBinding";
import { AssistantModelPicker } from "../components/ModelPicker";
import {
  defaultAutonomyWorkspace,
  isAutonomyAircraftAssetQualified,
  loadAutonomyWorkspace,
  normalizeAutonomyWorkspace,
  saveAutonomyWorkspace,
  type AutonomyConversationMessage,
  type AutonomyMapPack,
  type AutonomyWorkspaceState,
} from "../features/autonomy/workspaceStore";
import {
  loadAutonomyAssetLibrary,
  saveAutonomyAssetLibrary,
  withCurrentAutonomyAssets,
  withExternalAutonomyAsset,
  type AutonomyAssetLibrary,
  type AutonomyExternalAssetReference,
} from "../features/autonomy/assetLibrary";
import {
  autonomyMapPackQualified,
  planAutonomyMission,
} from "../features/autonomy/autonomyPlanning";
import {
  AgentCoreRequestError,
  AgentCoreUnavailableError,
  cancelAgentCoreAssetQualificationJob,
  createAgentCoreAssetQualificationJob,
  createAgentCoreRemoteAssetImportJob,
  getAgentCoreAssetImportJobIssues,
  getAgentCoreAssetQualificationEvidence,
  getAgentCoreBootstrap,
  getAgentCoreAssetPairCatalog,
  getAgentCoreStatus,
  getAgentCoreAssetQualificationJob,
  getAgentCoreAssetQualificationJobIssues,
  getAgentCoreExecutionEvidence,
  getAgentCoreLiveFrame,
  getAgentCoreLiveSources,
  getAgentCoreLiveTelemetry,
  getAgentCoreRuntimeStatus,
  startAgentCoreRuntimeSetup,
  listAgentCoreAssetImportJobs,
  listAgentCoreMapResources,
  listAgentCoreVehicleResources,
  listAgentCoreAssetSourceAdapters,
  pauseAgentCoreAssetQualificationJob,
  pickAndCreateAgentCoreAssetImportJob,
  pickAndSubmitAgentCoreCompanionResult,
  processAgentCoreAssetImportJob,
  restartAgentCore,
  startAgentCoreAssetQualificationJob,
  type AgentCoreAssetImportJob,
  type AgentCoreAssetIssue,
  type AgentCoreAssetPairCatalog,
  type AgentCoreAssetPairRuntimeContracts,
  type AgentCoreAssetQualificationEvidence,
  type AgentCoreAssetQualificationJob,
  type AgentCoreAssetSourceAdapter,
  type AgentCoreAssetVersion,
  type AgentCoreExecutionEvidence,
  type AgentCoreLiveSource,
  type AgentCoreLiveTelemetry,
  type AgentCoreMapResource,
  type AgentCoreVehicleResource,
  type AgentCorePluginEntry,
} from "../features/autonomy/agentCore";
import {
  compatibleAircraftChoices,
  compatibleMapChoices,
  FALLBACK_ASSET_PAIR_CATALOG,
  isMissionReadyPair,
  reconcilePairSelection,
  selectedPair,
  type PairCatalogChoice,
} from "../features/autonomy/pairSelection";
import {
  executeBoundAgentCoreMission,
  getBoundAgentCoreThread,
  submitRuntimeMessageToBoundAgentCore,
} from "../features/autonomy/corePlanning";
import { useOptionalAuth } from "../features/auth/AuthContext";
import { publicDemoConsole } from "../features/demo/publicDemo";
import { consumeAutonomyHandoff, loadAutonomyHandoff } from "../features/experiment/assistantRouter";
import { useVoiceInput } from "../features/experiment/useVoice";
import { createExperimentWorkspaceId } from "../features/experiment/workspaceRegistry";
import {
  completeManagedModelCatalog,
  DEFAULT_MANAGED_MODEL_CATALOG,
  getManagedModelCatalog,
  managedModelAvailableForAssistant,
} from "../features/settings/cloudAccess";
import { useModelAccess } from "../features/settings/AccessContext";
import { localeSafeError, useI18n } from "../i18n/I18nProvider";
import { useEditionTheme } from "../theme/ThemeProvider";
import type { AutonomyAssetConnector } from "../types/api";

type WorkspaceContext = {
  edition: BrandEditionId;
  chinese: boolean;
  workspace: AutonomyWorkspaceState;
  assetLibrary: AutonomyAssetLibrary;
  persist: (next: AutonomyWorkspaceState) => void;
  selectAircraft: (aircraftId: string) => void;
  selectMap: (mapId: string) => void;
  selectCatalogMap: (resourceId: string) => Promise<boolean>;
  selectCatalogAircraft: (resourceId: string) => Promise<boolean>;
  registerExternalAsset: (
    version: AgentCoreAssetVersion,
    qualificationId?: string | null,
    restore?: boolean,
  ) => AutonomyExternalAssetReference | null;
  bindQualifiedAssetPair: (
    job: AgentCoreAssetQualificationJob,
    mapVersion: AgentCoreAssetVersion,
    vehicleVersion: AgentCoreAssetVersion,
    runtimeContracts: AgentCoreAssetPairRuntimeContracts,
  ) => boolean;
  agentCorePlugins: AgentCorePluginEntry[];
  missionComposerDraft: string;
  setMissionComposerDraft: Dispatch<SetStateAction<string>>;
  removeAsset: (kind: "aircraft" | "map" | "external", id: string, contentSha256?: string | null) => void;
};

const IGNORE_EXTERNAL_ASSET: WorkspaceContext["registerExternalAsset"] = () => null;

function QuadcopterIcon(props: SVGProps<SVGSVGElement>) {
  return <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" {...props}>
    <circle cx="12" cy="12" r="2.4" />
    <path d="M10.3 10.3 7.4 7.4M13.7 10.3l2.9-2.9M10.3 13.7l-2.9 2.9M13.7 13.7l2.9 2.9" />
    <ellipse cx="5.5" cy="5.5" rx="3" ry="1.6" />
    <ellipse cx="18.5" cy="5.5" rx="3" ry="1.6" />
    <ellipse cx="5.5" cy="18.5" rx="3" ry="1.6" />
    <ellipse cx="18.5" cy="18.5" rx="3" ry="1.6" />
  </svg>;
}

type AutonomyPromptSuggestion = Readonly<{ title: string; body: string }>;

function autonomyPromptSuggestions(
  chinese: boolean,
  aircraftName: string | null,
  mapName: string | null,
): readonly [AutonomyPromptSuggestion, AutonomyPromptSuggestion, AutonomyPromptSuggestion] {
  if (aircraftName && mapName) {
    return chinese ? [
      {
        title: `在${mapName}规划航线`,
        body: `使用${aircraftName}在${mapName}执行任务。如果缺少起点或目的地，请先简短询问；信息齐全后规划满足净空的三维航线，飞行中持续监测，必要时重新规划，最后安全返航或降落。`,
      },
      {
        title: "取物并返航",
        body: `使用${aircraftName}在${mapName}完成一次取物并返航任务。优先利用当前地图语义；取物地点或物品不明确时再询问我，并在计划中检查载荷、电量、净空、取物确认和安全返程。`,
      },
      {
        title: "航线变更与恢复",
        body: `使用${aircraftName}在${mapName}执行任务，并在我中途更改目的地时先进入安全等待，保留已发生的任务事实，验证新航线后继续执行；新航线不可行时保持等待或安全返航。`,
      },
    ] : [
      {
        title: `Plan on ${mapName}`,
        body: `Use ${aircraftName} on ${mapName}. If the start or destination is missing, ask me briefly; once the mission is clear, plan a clearance-valid 3D route, monitor the flight, replan when needed, and finish with a safe return or landing.`,
      },
      {
        title: "Pickup and Return",
        body: `Use ${aircraftName} on ${mapName} for a pickup-and-return mission. Reuse the current map context, ask only when the pickup place or item is still missing, and check payload, battery, clearance, pickup confirmation, and the safe return route in the plan.`,
      },
      {
        title: "Route Change Recovery",
        body: `Use ${aircraftName} on ${mapName}. If I change the destination during the mission, enter a safe hold, preserve completed task facts, validate a replacement route, and continue only after it is feasible; otherwise remain in hold or return safely.`,
      },
    ];
  }
  return chinese ? [
    {
      title: "选择已验收的资产",
      body: "根据我的任务，只从已完成仿真配对验收的地图和无人机中选择。先利用当前上下文，只询问仍然缺少的目的地或工作内容，然后生成可审阅的三维任务计划。",
    },
    {
      title: "取物并返航",
      body: "帮我完成一次取物并返航任务。只选择已验收的地图与无人机配对；先利用地图语义，取物地点或物品仍不明确时再简短询问我。",
    },
    {
      title: "区域巡检并返航",
      body: "对我指定的区域进行巡检并返航。只使用已验收的地图、无人机和当前可用的传感器；区域或巡检目标不明确时先询问我，不要虚构地点或能力。",
    },
  ] : [
    {
      title: "Choose Qualified Assets",
      body: "Choose only an aircraft-map pair that has completed simulation qualification for my task. Reuse the current context, ask only for a still-missing destination or job, and then produce a reviewable 3D mission plan.",
    },
    {
      title: "Pickup and Return",
      body: "Help me complete a pickup-and-return mission. Use only a qualified aircraft-map pair, reuse map semantics first, and ask me briefly if the pickup place or item is still missing.",
    },
    {
      title: "Inspect and Return",
      body: "Inspect an area I name and return safely. Use only qualified assets and currently available sensors; ask me if the area or inspection target is missing, and do not invent locations or capabilities.",
    },
  ];
}

type AutonomySectionId = "overview" | "aircraft" | "maps" | "plugins" | "live";

const SECTION_ICONS = {
  overview: Orbit,
  aircraft: QuadcopterIcon,
  maps: Layers3,
  plugins: Blocks,
  live: Airplay,
} as const;

const SECTION_COPY = {
  en: {
    overview: "Overview",
    aircraft: "Aircraft",
    maps: "Maps",
    plugins: "Plugins",
    live: "Live",
    title: "Autonomy",
  },
  zh: {
    overview: "总览",
    aircraft: "无人机",
    maps: "地图",
    plugins: "插件",
    live: "实时运行",
    title: "自主任务",
  },
} as const;

function useAutonomyWorkspace(): WorkspaceContext {
  return useOutletContext<WorkspaceContext>();
}

function updatedWorkspace(
  workspace: AutonomyWorkspaceState,
  patch: Partial<AutonomyWorkspaceState>,
): AutonomyWorkspaceState {
  return { ...workspace, ...patch };
}

const ASSET_QUALIFICATION_REQUIRED_INPUTS = new Set([
  "qualification_evidence",
  "qualification_environment_versions",
  "local_qualification_run",
]);

function companionResultRequired(job: AgentCoreAssetImportJob): boolean {
  return job.state === "needs_input" && job.required_inputs.some(
    (value) => !ASSET_QUALIFICATION_REQUIRED_INPUTS.has(value),
  );
}

function adapterPluginRequired(job: AgentCoreAssetImportJob): boolean {
  return job.state === "needs_input" && job.required_inputs.some(
    (value) => value.startsWith("plugin_adapter:"),
  );
}

function qualificationIdForAssetVersion(
  version: AgentCoreAssetVersion,
  jobs: AgentCoreAssetQualificationJob[],
): string | null {
  const match = jobs
    .filter((job) => job.state === "qualified" && Boolean(job.qualification_id))
    .filter((job) => version.kind === "vehicle"
      ? job.vehicle_asset_id === version.asset_id
        && job.result_vehicle_content_sha256 === version.content_sha256
      : job.map_asset_id === version.asset_id
        && job.result_map_content_sha256 === version.content_sha256)
    .sort((left, right) => right.updated_at.localeCompare(left.updated_at))[0];
  return match?.qualification_id ?? null;
}


function normalizedAutonomyPath(pathname: string): string {
  const withoutBasename = pathname === "/console"
    ? "/"
    : pathname.startsWith("/console/")
      ? pathname.slice("/console".length)
      : pathname;
  return withoutBasename.replace(/\/+$/u, "") || "/";
}

const AUTONOMY_ISSUE_COPY: Readonly<Record<string, { zh: string; en: string }>> = {
  "asset.aircraft.not-qualified": {
    zh: "所选无人机尚未通过当前任务的飞行包络检查。",
    en: "The selected aircraft has not passed the flight-envelope checks for this mission.",
  },
  "asset.map.not-qualified": {
    zh: "所选地图尚未完成标定并绑定到合格的三维场景。",
    en: "The selected map is not calibrated and bound to a qualified three-dimensional scene.",
  },
};

const STRUCTURED_TERM_COPY: Readonly<Record<string, { zh: string; en: string }>> = {
  language_model: { zh: "语言模型", en: "Language model" },
  mission_executive: { zh: "任务执行器", en: "Mission executive" },
  perception: { zh: "感知系统", en: "Perception" },
  global_planner: { zh: "全局规划器", en: "Global planner" },
  local_planner: { zh: "局部规划器", en: "Local planner" },
  payload_controller: { zh: "载荷控制器", en: "Payload controller" },
  px4_bridge: { zh: "PX4 桥接器", en: "PX4 bridge" },
  operator: { zh: "操作员", en: "Operator" },
  continue: { zh: "继续", en: "Continue" },
  hold: { zh: "悬停", en: "Hold" },
  land: { zh: "降落", en: "Land" },
  abort: { zh: "中止", en: "Abort" },
  landed: { zh: "已着陆", en: "Landed" },
  disarmed: { zh: "已解除武装", en: "Disarmed" },
};

function localizedAutonomyError(
  value: unknown,
  chinese: boolean,
  fallback: { zh: string; en: string },
): string {
  const raw = value instanceof Error ? value.message : String(value ?? "");
  const code = raw.split(":", 1)[0];
  if (["TASK_NOT_EXECUTING", "RUNTIME_MESSAGE_TOO_LATE", "RUNTIME_CONTROL_SESSION_CLOSED"].includes(code)) {
    return chinese ? "本次飞行已结束或正在降落，未发送更改。" : "The flight has ended or is landing. No change was sent.";
  }
  if (code === "RUNTIME_MESSAGE_BINDING_CHANGED") {
    return chinese ? "执行任务已变化，未发送更改。请核对当前任务。" : "The active run changed. Check the current mission before sending a change.";
  }
  if (code === "RUNTIME_MESSAGE_SESSION_INVALID" || code === "RUNTIME_CONTROL_SESSION_NOT_FOUND") {
    return chinese ? "运行中指令通道尚未就绪，指令已保留。" : "Flight instructions are not available yet. Your draft is saved in the input box.";
  }
  if (code === "TASK_ALREADY_EXECUTING") {
    return chinese ? "任务正在执行，请在原对话中发送更改。" : "A mission is running. Send changes in its conversation.";
  }
  if (code === "TASK_GOAL_UNCONFIRMED") {
    return chinese
      ? "飞行执行已通过核验，但任务目标尚未确认。请查看任务记录中的评审结果。"
      : "Flight execution passed verification, but the task goal remains unconfirmed. Review the assessment in the task record.";
  }
  if (
    code === "MODEL_REQUEST_TOO_LARGE"
    || code === "MODEL_CONSENSUS_INSUFFICIENT_RESPONSES"
    || code === "MODEL_INVOCATION_FAILED"
    || /APIStatusError:status=413/u.test(raw)
  ) {
    return chinese
      ? "规划模型暂时无法处理当前上下文。软件会保留对话，请重试本轮指令。"
      : "The planning model could not process the current context. Your conversation is preserved; retry this turn.";
  }
  if (["HARNESS_CONFIGURATION_UPGRADE_REQUIRED", "AGENT_CORE_INTERNAL_ERROR"].includes(code)) {
    const id = value instanceof Error ? value.message.split(":")[1] : "";
    const suffix = id && /^[a-f0-9]{32}$/u.test(id) ? ` (${id})` : "";
    const message = code === "HARNESS_CONFIGURATION_UPGRADE_REQUIRED"
      ? (chinese ? "任务流程配置需要升级，原会话已保留。" : "The mission workflow configuration needs an upgrade. Your conversation is preserved.")
      : (chinese ? "任务处理出现内部错误，诊断记录已保存。" : "Mission processing encountered an internal error. Diagnostic evidence was saved.");
    return message + suffix;
  }
  if (code === "ROUTE_ALTERNATIVE_NO_FEASIBLE_CANDIDATE" || raw.includes("ROUTE_ALTERNATIVE_NO_FEASIBLE_CANDIDATE")) {
    return chinese
      ? "当前地点暂时没有满足机体净空的可执行路线。任务已保留，请选择另一个地点或更换地图与无人机后重新规划。"
      : "No route to this place currently satisfies the aircraft clearance. The task is preserved; choose another place or change the map and aircraft, then replan.";
  }
  if (code === "INTENT_REVIEW_EXHAUSTED" || raw.includes("INTENT_REVIEW_EXHAUSTED")) {
    return chinese
      ? "任务意图复核未能完成。对话和已选资源均已保留，请重试本轮指令。"
      : "Mission intent review could not be completed. The conversation and selected resources were preserved; retry this turn.";
  }
  if (code === "REQUIRED_TOOL_FAILED" || code === "TOOL_EXECUTION_FAILED") {
    return chinese
      ? "路线工具未能完成本轮计算。任务与选择均已保留，请重新规划；若当前地点不可达，系统会改为给出可选地点，而不会显示内部错误。"
      : "A route tool could not finish this calculation. The task and selections were preserved; replan to receive reachable alternatives instead of an internal error.";
  }
  if (["AGENT_CORE_ASSET_PAIR_BINDING_REQUIRED", "AGENT_CORE_ASSET_PAIR_QUALIFICATION_ID_MISMATCH",
    "AGENT_CORE_ASSET_PAIR_QUALIFICATION_JOB_NOT_FOUND"].includes(code)) {
    return chinese ? "软件尚未完成所选地图与无人机的自动适配检查。请重新选择组合；系统会在解析地图时自动判断可用机型。"
      : "The app has not completed automatic compatibility analysis for the selected map and aircraft. Select the pair again; compatible aircraft are determined while the map is parsed.";
  }
  return localeSafeError(value, chinese ? "zh-CN" : "en", fallback);
}

function localizedPlanIssue(
  issue: { code: string; message: string },
  chinese: boolean,
): string {
  const authored = AUTONOMY_ISSUE_COPY[issue.code];
  if (authored) return chinese ? authored.zh : authored.en;
  return localizedAutonomyError(issue.message, chinese, {
    zh: `任务计划存在需要处理的问题（${issue.code}）。`,
    en: `The mission plan has an issue that requires attention (${issue.code}).`,
  });
}

function localizedStructuredTerm(value: string, chinese: boolean): string {
  const authored = STRUCTURED_TERM_COPY[value];
  return authored ? (chinese ? authored.zh : authored.en) : value.replaceAll("_", " ");
}

function AgentCoreAssetIssueDetails({
  jobId,
  kind,
  chinese,
  enabled,
}: {
  jobId: string;
  kind: "import" | "qualification";
  chinese: boolean;
  enabled: boolean;
}) {
  const [issues, setIssues] = useState<AgentCoreAssetIssue[]>([]);
  useEffect(() => {
    let active = true;
    if (!enabled) {
      setIssues([]);
      return () => { active = false; };
    }
    const request = kind === "import"
      ? getAgentCoreAssetImportJobIssues(jobId)
      : getAgentCoreAssetQualificationJobIssues(jobId);
    void request.then((report) => {
      if (active) setIssues(report.issues);
    }).catch(() => {
      if (active) setIssues([]);
    });
    return () => { active = false; };
  }, [enabled, jobId, kind]);
  if (!issues.length) return null;
  const locale = chinese ? "zh-CN" : "en-US";
  return (
    <details className="autonomy-asset-issue-details">
      <summary>{chinese ? "查看问题与修复建议" : "View issue and repair guidance"}</summary>
      {issues.map((issue) => (
        <article key={`${issue.code}:${issue.location}`} data-severity={issue.severity}>
          <header><strong>{issue.title[locale]}</strong><code>{issue.code}</code></header>
          <small>{issue.location}</small>
          <p>{issue.detail[locale]}</p>
          <span>{issue.actions.map((action) => action[locale]).join(" · ")}</span>
        </article>
      ))}
    </details>
  );
}

function AgentCoreQualificationEvidenceDetails({
  job,
  chinese,
}: {
  job: AgentCoreAssetQualificationJob;
  chinese: boolean;
}) {
  const [evidence, setEvidence] = useState<AgentCoreAssetQualificationEvidence | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState(false);
  if (job.state !== "qualified") return null;
  const load = async () => {
    setLoading(true);
    setError(false);
    try {
      setEvidence(await getAgentCoreAssetQualificationEvidence(job.job_id));
    } catch {
      setError(true);
    } finally {
      setLoading(false);
    }
  };
  const gates = Object.entries(evidence?.receipt.runtime_evidence?.gates ?? {});
  const pluginChecks = evidence?.receipt.plugin_checks ?? [];
  return (
    <details
      className="autonomy-qualification-evidence"
      onToggle={(event) => {
        if (event.currentTarget.open && !evidence && !loading) void load();
      }}
    >
      <summary>{loading
        ? chinese ? "正在校验证据" : "Verifying evidence"
        : chinese ? "查看认证证据" : "View qualification evidence"}</summary>
      {error ? <p>{chinese ? "证据校验失败，请重新运行认证。" : "Evidence verification failed. Run qualification again."}</p> : null}
      {evidence ? <>
        <dl>
          <div><dt>{chinese ? "认证 ID" : "Qualification ID"}</dt><dd>{evidence.qualification_id}</dd></div>
          <div><dt>{chinese ? "地图哈希" : "Map hash"}</dt><dd>{evidence.map_content_sha256.slice(0, 16)}</dd></div>
          <div><dt>{chinese ? "无人机哈希" : "Aircraft hash"}</dt><dd>{evidence.vehicle_content_sha256.slice(0, 16)}</dd></div>
          <div><dt>{chinese ? "核心门禁" : "Core gates"}</dt><dd>{gates.filter(([, passed]) => passed).length}/{gates.length}</dd></div>
          <div><dt>{chinese ? "插件检查" : "Plugin checks"}</dt><dd>{pluginChecks.filter((item) => item.accepted).length}/{pluginChecks.length}</dd></div>
          {evidence.receipt.plugin_snapshot_sha256 ? <div><dt>{chinese ? "插件快照" : "Plugin snapshot"}</dt><dd>{evidence.receipt.plugin_snapshot_sha256.slice(0, 16)}</dd></div> : null}
        </dl>
        {pluginChecks.length ? <ul className="autonomy-qualification-plugin-checks">{pluginChecks.map((check) => <li key={`${check.plugin_id}:${check.check_id}`}><span>{check.check_id}</span><strong>{check.accepted ? chinese ? "通过" : "Passed" : chinese ? "拒绝" : "Rejected"}</strong></li>)}</ul> : null}
      </> : null}
    </details>
  );
}

export function AutonomyAssetConnectorPanel({
  kind,
  chinese,
  compact = false,
}: {
  kind: "map" | "vehicle";
  chinese: boolean;
  compact?: boolean;
}) {
  const outletWorkspace = useOutletContext<WorkspaceContext | null>();
  const assetLibrary = outletWorkspace?.assetLibrary ?? { externalAssets: [] };
  const registerExternalAsset = outletWorkspace?.registerExternalAsset ?? IGNORE_EXTERNAL_ASSET;
  const [connectors, setConnectors] = useState<AutonomyAssetConnector[]>([]);
  const [coreAdapters, setCoreAdapters] = useState<AgentCoreAssetSourceAdapter[]>([]);
  const [jobs, setJobs] = useState<AgentCoreAssetImportJob[]>([]);
  const [catalogState, setCatalogState] = useState<"loading" | "ready" | "unavailable">("loading");
  const [importing, setImporting] = useState(false);
  const [importError, setImportError] = useState<string | null>(null);
  const [mapImportOpen, setMapImportOpen] = useState(false);
  const [aircraftImportOpen, setAircraftImportOpen] = useState(false);
  const [remoteOpen, setRemoteOpen] = useState(false);
  const [remoteType, setRemoteType] = useState<"direct_url" | "git">("direct_url");
  const [remoteLocation, setRemoteLocation] = useState("");
  const [remoteRef, setRemoteRef] = useState("");
  const [remoteSubpath, setRemoteSubpath] = useState("");
  const [remoteSha256, setRemoteSha256] = useState("");
  useEffect(() => {
    let active = true;
    void Promise.all([
      listAgentCoreAssetSourceAdapters(),
      listAgentCoreAssetImportJobs(),
      getAgentCoreBootstrap(),
    ]).then(([adapters, entries, bootstrap]) => {
      if (!active) return;
      setCoreAdapters(adapters.filter((adapter) => adapter.asset_kinds.includes(kind)));
      setJobs(entries.filter((job) => job.asset_kind === kind || job.asset_kind === null).slice(0, 4));
      bootstrap.asset_versions
        .filter((version) => (
          (version.kind === kind || (kind === "map" && version.kind === "world"))
          && (kind === "map" || ["simulation_ready", "flight_ready", "qualified"].includes(version.maturity))
        ))
        // Core returns newest first. Registration prepends and replaces the same asset ID.
        .reverse()
        .forEach((version) => registerExternalAsset(
          version,
          qualificationIdForAssetVersion(version, bootstrap.asset_qualification_jobs),
        ));
      setCatalogState("ready");
    }).catch(async (error) => {
      if (!active) return;
      if (!(error instanceof AgentCoreUnavailableError)) {
        setCatalogState("unavailable");
        return;
      }
      try {
        const catalog = await apiClient.listAutonomyAssetConnectors();
        if (!active) return;
        setConnectors(catalog.items.filter((connector) => connector.asset_kinds.includes(kind)));
        setCatalogState("unavailable");
      } catch {
        if (active) setCatalogState("unavailable");
      }
    });
    return () => { active = false; };
  }, [kind, registerExternalAsset]);
  const importAsset = async (sourceKind: "file" | "directory") => {
    setImporting(true);
    setImportError(null);
    try {
      const created = await pickAndCreateAgentCoreAssetImportJob(
        kind,
        sourceKind,
        chinese ? "zh-CN" : "en-US",
        coreAdapters,
      );
      if (!created) return;
      const processed = await processAgentCoreAssetImportJob(created.job_id);
      setJobs((current) => [processed, ...current.filter((job) => job.job_id !== processed.job_id)].slice(0, 4));
      if (
        processed.state === "qualified"
        && processed.asset_id
        && processed.qualified_content_sha256
      ) {
        const bootstrap = await getAgentCoreBootstrap();
        const version = bootstrap.asset_versions.find((candidate) => (
          candidate.asset_id === processed.asset_id
          && candidate.content_sha256 === processed.qualified_content_sha256
        ));
        if (version) registerExternalAsset(
          version,
          qualificationIdForAssetVersion(version, bootstrap.asset_qualification_jobs),
        );
      }
    } catch (error) {
      setImportError(localizedAutonomyError(error, chinese, {
        zh: "资产导入失败。",
        en: "Asset import failed.",
      }));
    } finally {
      setImporting(false);
    }
  };
  if (kind === "map") return <>
    <div className="autonomy-repository-import">
      <button type="button" className="btn btn-primary" onClick={() => setMapImportOpen(true)}><Upload aria-hidden="true" />{chinese ? "导入地图" : "Import map"}</button>
    </div>
    <MapImportDialog open={mapImportOpen} chinese={chinese} edition={outletWorkspace?.edition ?? "universal"}
      onClose={() => setMapImportOpen(false)} onImported={version => registerExternalAsset(version, null, true)} />
  </>;
  if (compact) {
    return (
      <div className="autonomy-repository-import">
        <button
          type="button"
          className="btn btn-primary"
          onClick={() => setAircraftImportOpen(true)}
          disabled={importing || catalogState !== "ready"}
        >
          <Upload aria-hidden="true" />
          {importing
            ? (chinese ? "正在导入" : "Importing")
            : kind === "vehicle"
              ? (chinese ? "导入无人机" : "Import aircraft")
              : (chinese ? "导入地图" : "Import map")}
        </button>
        {importError ? <span role="alert">{importError}</span> : null}
        <AircraftImportDialog open={aircraftImportOpen} chinese={chinese} adapters={coreAdapters}
          onClose={() => setAircraftImportOpen(false)} onImported={version => registerExternalAsset(version)} />
      </div>
    );
  }
  const submitCompanionResult = async (job: AgentCoreAssetImportJob) => {
    setImporting(true);
    setImportError(null);
    try {
      const processed = await pickAndSubmitAgentCoreCompanionResult(job, chinese ? "zh-CN" : "en-US");
      if (!processed) return;
      setJobs((current) => [processed, ...current.filter((entry) => entry.job_id !== processed.job_id)].slice(0, 4));
      if (
        processed.state === "qualified"
        && processed.asset_id
        && processed.qualified_content_sha256
      ) {
        const bootstrap = await getAgentCoreBootstrap();
        const version = bootstrap.asset_versions.find((candidate) => (
          candidate.asset_id === processed.asset_id
          && candidate.content_sha256 === processed.qualified_content_sha256
        ));
        if (version) registerExternalAsset(
          version,
          qualificationIdForAssetVersion(version, bootstrap.asset_qualification_jobs),
        );
      }
    } catch (error) {
      setImportError(localizedAutonomyError(error, chinese, {
        zh: "转换结果导入失败。",
        en: "Converted result import failed.",
      }));
    } finally {
      setImporting(false);
    }
  };
  const importRemoteAsset = async () => {
    setImporting(true);
    setImportError(null);
    try {
      const created = await createAgentCoreRemoteAssetImportJob({
        source_type: remoteType,
        location: remoteLocation.trim(),
        expected_kind: kind,
        ...(remoteType === "git" && remoteRef.trim() ? { git_ref: remoteRef.trim() } : {}),
        ...(remoteType === "git" && remoteSubpath.trim() ? { subpath: remoteSubpath.trim() } : {}),
        ...(remoteSha256.trim() ? { expected_sha256: remoteSha256.trim().toLowerCase() } : {}),
      });
      const processed = await processAgentCoreAssetImportJob(created.job_id);
      setJobs((current) => [processed, ...current.filter((job) => job.job_id !== processed.job_id)].slice(0, 4));
      setRemoteOpen(false);
    } catch (error) {
      setImportError(localizedAutonomyError(error, chinese, {
        zh: "远程资产导入失败。",
        en: "Remote asset import failed.",
      }));
    } finally {
      setImporting(false);
    }
  };
  const adapters = coreAdapters.length ? coreAdapters.map((adapter) => ({
    id: adapter.adapter_id,
    name: adapter.name,
    formats: adapter.source_formats,
    enabled: adapter.enabled,
    availability: adapter.availability,
  })) : connectors.map((connector) => ({
    id: connector.connector_id,
    name: connector.name,
    formats: connector.source_formats,
    enabled: connector.enabled,
    availability: connector.availability,
  }));
  const pluginsHref = window.location.hash.startsWith("#/")
    ? "#/autonomy/plugins"
    : `${window.location.pathname === "/console" || window.location.pathname.startsWith("/console/") ? "/console" : ""}/autonomy/plugins`;
  return (
    <section className="autonomy-config-card autonomy-connector-panel">
      <header>
        <Cable aria-hidden="true" />
        <h2>{chinese ? "外部资产导入" : "External asset import"}</h2>
        <span className="autonomy-connector-import-actions">
          <button type="button" className="btn" onClick={() => void importAsset("file")} disabled={importing || catalogState !== "ready"}>
            <Upload aria-hidden="true" />{importing ? (chinese ? "正在导入" : "Importing") : (chinese ? "导入文件" : "Import file")}
          </button>
          <button type="button" className="btn" onClick={() => void importAsset("directory")} disabled={importing || catalogState !== "ready"}>
            {chinese ? "导入文件夹" : "Import folder"}
          </button>
          <button type="button" className="btn" onClick={() => setRemoteOpen((current) => !current)} disabled={importing || catalogState !== "ready"}>
            <Globe2 aria-hidden="true" />{chinese ? "远程来源" : "Remote source"}
          </button>
        </span>
      </header>
      {remoteOpen ? <div className="autonomy-remote-import">
        <div className="autonomy-remote-import-tabs">
          <button type="button" data-active={remoteType === "direct_url"} onClick={() => setRemoteType("direct_url")}><Globe2 aria-hidden="true" />{chinese ? "文件网址" : "File URL"}</button>
          <button type="button" data-active={remoteType === "git"} onClick={() => setRemoteType("git")}><GitBranch aria-hidden="true" />Git</button>
        </div>
        <label><span>{remoteType === "git" ? (chinese ? "Git 仓库 HTTPS 地址" : "Git repository HTTPS URL") : (chinese ? "文件 HTTPS 地址" : "File HTTPS URL")}</span><input type="url" value={remoteLocation} onChange={(event) => setRemoteLocation(event.target.value)} placeholder="https://" /></label>
        {remoteType === "git" ? <div className="autonomy-remote-git-fields"><label><span>{chinese ? "分支或标签" : "Branch or tag"}</span><input value={remoteRef} onChange={(event) => setRemoteRef(event.target.value)} /></label><label><span>{chinese ? "资产子目录" : "Asset subdirectory"}</span><input value={remoteSubpath} onChange={(event) => setRemoteSubpath(event.target.value)} /></label></div> : null}
        <label><span>{chinese ? "预期 SHA-256（可选）" : "Expected SHA-256 (optional)"}</span><input value={remoteSha256} maxLength={64} onChange={(event) => setRemoteSha256(event.target.value)} /></label>
        <footer><button type="button" className="btn btn-primary" disabled={importing || !remoteLocation.trim() || Boolean(remoteSha256 && !/^[0-9a-fA-F]{64}$/u.test(remoteSha256))} onClick={() => void importRemoteAsset()}>{importing ? (chinese ? "正在导入" : "Importing") : (chinese ? "导入" : "Import")}</button></footer>
      </div> : null}
      {catalogState === "loading" ? <span className="autonomy-connector-state">{chinese ? "正在读取连接器" : "Loading connectors"}</span> : null}
      {catalogState === "unavailable" ? <span className="autonomy-connector-state is-unavailable">{chinese ? "需要桌面端导入" : "Desktop import required"}</span> : null}
      {importError ? <span className="autonomy-connector-state is-unavailable">{importError}</span> : null}
      {adapters.length ? <div className="autonomy-connector-grid">{adapters.map((adapter) => (
        <article key={adapter.id} data-enabled={adapter.enabled}>
          <span><strong>{adapter.name}</strong><small>{adapter.formats.join(" · ")}</small></span>
          <em>{adapter.enabled
            ? adapter.availability === "builtin"
              ? (chinese ? "内置可用" : "Built in")
              : (chinese ? "可用" : "Available")
            : adapter.availability === "companion_required"
              ? (chinese ? "需要本机配套程序" : "Companion required")
              : (chinese ? "需要插件" : "Plugin required")}</em>
        </article>
      ))}</div> : null}
      {jobs.length ? <div className="autonomy-import-jobs">{jobs.map((job) => {
        const states: Record<AgentCoreAssetImportJob["state"], [string, string]> = {
          created: ["已创建", "Created"],
          quarantining: ["隔离检查", "Quarantining"],
          parsing: ["正在解析", "Parsing"],
          needs_input: ["需要补充", "Input required"],
          normalizing: ["正在归一化", "Normalizing"],
          building: ["正在构建", "Building"],
          validating: ["正在验证", "Validating"],
          qualified: ["已认证", "Qualified"],
          failed: ["失败", "Failed"],
          cancelled: ["已取消", "Cancelled"],
        };
        return <article key={job.job_id}>
          <span><strong>{job.source_name}</strong><small>{job.detected_source_format ?? job.source_format} · {job.progress_percent}%</small></span>
          {companionResultRequired(job) ? (
            <span className="autonomy-connector-import-actions">
              {adapterPluginRequired(job) ? (
                <a className="btn" href={pluginsHref}>
                  {chinese ? "打开插件" : "Open plugins"}
                </a>
              ) : null}
              <button type="button" className="btn" onClick={() => void submitCompanionResult(job)} disabled={importing}>
                {chinese ? "提交转换结果" : "Submit converted package"}
              </button>
            </span>
          ) : <em data-state={job.state}>{states[job.state][chinese ? 0 : 1]}</em>}
          <AgentCoreAssetIssueDetails
            jobId={job.job_id}
            kind="import"
            chinese={chinese}
            enabled={Boolean(job.issue_codes.length || job.required_inputs.length)}
          />
        </article>;
      })}</div> : null}
      {assetLibrary.externalAssets.some((asset) => asset.kind === kind) ? (
        <div className="autonomy-import-jobs autonomy-imported-sources">
          {assetLibrary.externalAssets
            .filter((asset) => asset.kind === kind)
            .slice(0, 6)
            .map((asset) => (
              <article key={`${asset.id}:${asset.contentSha256}`}>
                <span><strong>{asset.name}</strong><small>{asset.sourceApplication} · {asset.maturity.replaceAll("_", " ")}</small></span>
                <em data-state={asset.maturity === "qualified" && asset.qualificationId ? "qualified" : "created"}>
                  {asset.maturity === "qualified" && asset.qualificationId
                    ? chinese ? "可成对绑定" : "Ready for pair binding"
                    : chinese ? "等待成对认证" : "Pair qualification required"}
                </em>
              </article>
            ))}
        </div>
      ) : null}
    </section>
  );
}

const QUALIFICATION_INPUT_MATURITY = new Set<AgentCoreAssetVersion["maturity"]>([
  "simulation_ready",
  "flight_ready",
  "qualified",
]);

function qualificationAssetLabel(version: AgentCoreAssetVersion): string {
  const name = typeof version.asset_ir.name === "string" && version.asset_ir.name.trim()
    ? version.asset_ir.name.trim()
    : version.asset_id;
  return `${name} · ${version.maturity.replaceAll("_", " ")} · ${version.content_sha256.slice(0, 10)}`;
}

export function AutonomyAssetQualificationPanel({ chinese }: { chinese: boolean }) {
  const { registerExternalAsset, bindQualifiedAssetPair } = useAutonomyWorkspace();
  const [versions, setVersions] = useState<AgentCoreAssetVersion[]>([]);
  const [jobs, setJobs] = useState<AgentCoreAssetQualificationJob[]>([]);
  const [mapHash, setMapHash] = useState("");
  const [vehicleHash, setVehicleHash] = useState("");
  const [activeJobId, setActiveJobId] = useState<string | null>(null);
  const [working, setWorking] = useState(false);
  const [state, setState] = useState<"loading" | "ready" | "unavailable">("loading");
  const [error, setError] = useState<string | null>(null);

  const refresh = useCallback(async () => {
    const bootstrap = await getAgentCoreBootstrap();
    const nextVersions = bootstrap.asset_versions.filter((version) => (
      QUALIFICATION_INPUT_MATURITY.has(version.maturity)
    ));
    setVersions(nextVersions);
    setJobs(bootstrap.asset_qualification_jobs);
    setMapHash((current) => current || nextVersions.find((version) => (
      version.kind === "map" || version.kind === "world"
    ))?.content_sha256 || "");
    setVehicleHash((current) => current || nextVersions.find((version) => (
      version.kind === "vehicle"
    ))?.content_sha256 || "");
    setActiveJobId((current) => current || bootstrap.asset_qualification_jobs.find((job) => (
      !["qualified", "failed", "cancelled"].includes(job.state)
    ))?.job_id || bootstrap.asset_qualification_jobs[0]?.job_id || null);
    bootstrap.asset_versions
      .filter((version) => version.maturity === "qualified")
      .reverse()
      .forEach((version) => registerExternalAsset(
        version,
        qualificationIdForAssetVersion(version, bootstrap.asset_qualification_jobs),
      ));
    setState("ready");
  }, [registerExternalAsset]);

  useEffect(() => {
    let active = true;
    void refresh().catch(() => {
      if (active) setState("unavailable");
    });
    return () => { active = false; };
  }, [refresh]);

  const activeJob = jobs.find((job) => job.job_id === activeJobId) ?? null;
  const selectableQualifiedJobs = jobs.filter((job) => (
    job.state === "qualified"
    && Boolean(job.qualification_id)
    && Boolean(job.result_map_content_sha256)
    && Boolean(job.result_vehicle_content_sha256)
  ));
  useEffect(() => {
    if (!activeJob || activeJob.state !== "qualified") return;
    if (activeJob.result_map_content_sha256) setMapHash(activeJob.result_map_content_sha256);
    if (activeJob.result_vehicle_content_sha256) setVehicleHash(activeJob.result_vehicle_content_sha256);
  }, [activeJob]);
  useEffect(() => {
    if (!activeJob || !["preparing", "running", "validating"].includes(activeJob.state)) return undefined;
    let active = true;
    const timer = window.setInterval(() => {
      void getAgentCoreAssetQualificationJob(activeJob.job_id).then((next) => {
        if (!active) return;
        setJobs((current) => [next, ...current.filter((job) => job.job_id !== next.job_id)]);
        if (next.state === "qualified") void refresh();
      }).catch(() => {
        if (active) setError(chinese ? "无法读取认证进度。" : "Qualification progress is unavailable.");
      });
    }, 1_500);
    return () => {
      active = false;
      window.clearInterval(timer);
    };
  }, [activeJob, chinese, refresh]);

  const mapVersions = versions.filter((version) => version.kind === "map" || version.kind === "world");
  const vehicleVersions = versions.filter((version) => version.kind === "vehicle");
  const selectedMap = mapVersions.find((version) => version.content_sha256 === mapHash) ?? null;
  const selectedVehicle = vehicleVersions.find((version) => version.content_sha256 === vehicleHash) ?? null;
  const qualifiedMap = activeJob?.state === "qualified"
    ? mapVersions.find((version) => (
      version.asset_id === activeJob.map_asset_id
      && version.content_sha256 === activeJob.result_map_content_sha256
    )) ?? null
    : null;
  const qualifiedVehicle = activeJob?.state === "qualified"
    ? vehicleVersions.find((version) => (
      version.asset_id === activeJob.vehicle_asset_id
      && version.content_sha256 === activeJob.result_vehicle_content_sha256
    )) ?? null
    : null;
  const qualifiedPairBindable = Boolean(
    activeJob?.qualification_id
    && qualifiedMap?.maturity === "qualified"
    && qualifiedVehicle?.maturity === "qualified",
  );

  const updateJob = (next: AgentCoreAssetQualificationJob) => {
    setJobs((current) => [next, ...current.filter((job) => job.job_id !== next.job_id)]);
    setActiveJobId(next.job_id);
  };
  const createAndStart = async () => {
    if (!selectedMap || !selectedVehicle) return;
    setWorking(true);
    setError(null);
    try {
      const created = await createAgentCoreAssetQualificationJob({
        map_asset_id: selectedMap.asset_id,
        map_content_sha256: selectedMap.content_sha256,
        vehicle_asset_id: selectedVehicle.asset_id,
        vehicle_content_sha256: selectedVehicle.content_sha256,
      });
      updateJob(await startAgentCoreAssetQualificationJob(created.job_id));
    } catch (reason) {
      setError(localizedAutonomyError(reason, chinese, {
        zh: "无法启动成对认证。",
        en: "Pair qualification could not start.",
      }));
    } finally {
      setWorking(false);
    }
  };
  const bindActiveQualifiedPair = async () => {
    if (!activeJob || !qualifiedMap || !qualifiedVehicle) return;
    setWorking(true);
    setError(null);
    try {
      const evidence = await getAgentCoreAssetQualificationEvidence(activeJob.job_id);
      const evidenceMatches = evidence.job_id === activeJob.job_id
        && evidence.qualification_id === activeJob.qualification_id
        && evidence.map_asset_id === qualifiedMap.asset_id
        && evidence.map_content_sha256 === qualifiedMap.content_sha256
        && evidence.vehicle_asset_id === qualifiedVehicle.asset_id
        && evidence.vehicle_content_sha256 === qualifiedVehicle.content_sha256;
      const bound = evidenceMatches && bindQualifiedAssetPair(
        activeJob,
        qualifiedMap,
        qualifiedVehicle,
        evidence.runtime_contracts,
      );
      if (!bound) {
        setError(chinese
          ? "认证证据、运行契约与资产版本不一致，无法绑定。请重新认证这一对资产。"
          : "Qualification evidence, runtime contracts, and asset versions do not match. Qualify the pair again.");
      }
    } catch (reason) {
      setError(localizedAutonomyError(reason, chinese, {
        zh: "无法读取并绑定认证运行契约。",
        en: "The qualified runtime contracts could not be loaded and bound.",
      }));
    } finally {
      setWorking(false);
    }
  };
  const runAction = async (
    action: (jobId: string) => Promise<AgentCoreAssetQualificationJob>,
  ) => {
    if (!activeJob) return;
    setWorking(true);
    setError(null);
    try {
      updateJob(await action(activeJob.job_id));
    } catch (reason) {
      setError(localizedAutonomyError(reason, chinese, {
        zh: "认证状态更新失败。",
        en: "Qualification state update failed.",
      }));
    } finally {
      setWorking(false);
    }
  };
  const states: Record<AgentCoreAssetQualificationJob["state"], [string, string]> = {
    created: ["等待开始", "Ready to start"],
    preparing: ["准备仿真资产", "Preparing assets"],
    running: ["PX4 与 Gazebo 正在运行", "PX4 and Gazebo running"],
    validating: ["正在验证证据", "Validating evidence"],
    paused: ["已暂停", "Paused"],
    qualified: ["成对认证完成", "Pair qualified"],
    failed: ["认证失败", "Qualification failed"],
    cancelled: ["已取消", "Cancelled"],
  };
  return (
    <section className="autonomy-config-card autonomy-pair-qualification">
      <header>
        <ShieldCheck aria-hidden="true" />
        <h2>{chinese ? "地图与无人机成对认证" : "Map and aircraft pair qualification"}</h2>
        {activeJob ? <em data-state={activeJob.state}>{states[activeJob.state][chinese ? 0 : 1]}</em> : null}
      </header>
      {state === "loading" ? <span className="autonomy-connector-state">{chinese ? "正在读取可认证资产" : "Loading eligible assets"}</span> : null}
      {state === "unavailable" ? <span className="autonomy-connector-state is-unavailable">{chinese ? "需要桌面端认证" : "Desktop qualification required"}</span> : null}
      {state === "ready" ? <div className="autonomy-pair-selectors">
        {selectableQualifiedJobs.length > 1 ? <label><span>{chinese ? "已认证地图组合" : "Qualified map pair"}</span><select value={activeJobId ?? ""} onChange={(event) => setActiveJobId(event.target.value || null)} disabled={working}><option value="">{chinese ? "选择已认证组合" : "Choose a qualified pair"}</option>{selectableQualifiedJobs.map((job) => {
          const mapVersion = versions.find((version) => version.asset_id === job.map_asset_id && version.content_sha256 === job.result_map_content_sha256);
          return <option key={job.job_id} value={job.job_id}>{mapVersion ? qualificationAssetLabel(mapVersion) : job.map_asset_id}</option>;
        })}</select></label> : null}
        <label><span>{chinese ? "地图版本" : "Map version"}</span><select value={mapHash} onChange={(event) => setMapHash(event.target.value)} disabled={working || Boolean(activeJob && !["qualified", "failed", "cancelled"].includes(activeJob.state))}><option value="">{chinese ? "选择地图" : "Choose map"}</option>{mapVersions.map((version) => <option key={version.content_sha256} value={version.content_sha256}>{qualificationAssetLabel(version)}</option>)}</select></label>
        <label><span>{chinese ? "无人机版本" : "Aircraft version"}</span><select value={vehicleHash} onChange={(event) => setVehicleHash(event.target.value)} disabled={working || Boolean(activeJob && !["qualified", "failed", "cancelled"].includes(activeJob.state))}><option value="">{chinese ? "选择无人机" : "Choose aircraft"}</option>{vehicleVersions.map((version) => <option key={version.content_sha256} value={version.content_sha256}>{qualificationAssetLabel(version)}</option>)}</select></label>
      </div> : null}
      {activeJob ? <div className="autonomy-pair-progress">
        <span><i style={{ width: `${activeJob.progress_percent}%` }} /></span>
        <strong>{activeJob.progress_percent}%</strong>
        <small>{activeJob.qualification_id ?? activeJob.job_id}</small>
      </div> : null}
      {activeJob ? <AgentCoreAssetIssueDetails
        jobId={activeJob.job_id}
        kind="qualification"
        chinese={chinese}
        enabled={Boolean(activeJob.issue_codes.length)}
      /> : null}
      {activeJob ? <AgentCoreQualificationEvidenceDetails job={activeJob} chinese={chinese} /> : null}
      {error ? <span className="autonomy-connector-state is-unavailable">{error}</span> : null}
      <footer className="autonomy-pair-actions">
        {activeJob?.state === "qualified" ? <button
          type="button"
          className="btn btn-primary"
          disabled={working || !qualifiedPairBindable || !qualifiedMap || !qualifiedVehicle}
          onClick={() => void bindActiveQualifiedPair()}
        >{chinese ? "绑定这一对资产" : "Bind this qualified pair"}</button> : null}
        {activeJob?.state === "paused" || activeJob?.state === "created" ? <button type="button" className="btn btn-primary" disabled={working} onClick={() => void runAction(startAgentCoreAssetQualificationJob)}>{chinese ? "继续认证" : "Resume qualification"}</button> : null}
        {activeJob && ["preparing", "running", "validating"].includes(activeJob.state) ? <button type="button" className="btn" disabled={working} onClick={() => void runAction(pauseAgentCoreAssetQualificationJob)}>{chinese ? "安全暂停" : "Pause safely"}</button> : null}
        {activeJob && !["qualified", "failed", "cancelled"].includes(activeJob.state) ? <button type="button" className="btn" disabled={working} onClick={() => void runAction(cancelAgentCoreAssetQualificationJob)}>{chinese ? "取消" : "Cancel"}</button> : null}
        {(!activeJob || ["qualified", "failed", "cancelled"].includes(activeJob.state)) ? <button type="button" className="btn btn-primary" disabled={working || !selectedMap || !selectedVehicle || state !== "ready"} onClick={() => void createAndStart()}>{chinese ? "开始真实仿真认证" : "Start real simulation qualification"}</button> : null}
      </footer>
    </section>
  );
}

function AutonomyTemplateIcon({ index }: { index: number }) {
  const Icon = [Route, Camera, Layers3][index] ?? Route;
  return <Icon className="assistant-example-icon" aria-hidden="true" strokeWidth={1.8} />;
}

function normalizedAssetReference(value: string): string {
  return value.normalize("NFKC").toLocaleLowerCase().replace(/[^\p{L}\p{N}]+/gu, "");
}

function resolveMissionAssets(
  workspace: AutonomyWorkspaceState,
  assetLibrary: AutonomyAssetLibrary,
  naturalLanguage: string,
): AutonomyWorkspaceState {
  const normalizedIntent = normalizedAssetReference(naturalLanguage);
  const referencedAsset = <T extends { id: string; name: string }>(assets: T[]): T | null => assets
    .map((asset) => ({
      asset,
      references: [asset.name, asset.id]
        .map(normalizedAssetReference)
        .filter((reference) => reference.length >= 4),
    }))
    .filter(({ references }) => references.some((reference) => normalizedIntent.includes(reference)))
    .sort((left, right) => Math.max(...right.references.map((reference) => reference.length))
      - Math.max(...left.references.map((reference) => reference.length)))[0]?.asset ?? null;
  const referencedAircraft = referencedAsset(assetLibrary.aircraft.filter(isAutonomyAircraftAssetQualified));
  const referencedMap = referencedAsset(assetLibrary.maps.filter(autonomyMapPackQualified));
  let aircraft = referencedAircraft ?? workspace.aircraft;
  let mapPack = referencedMap ?? workspace.mapPack;
  if (
    aircraft.qualificationReceiptId
    && mapPack.qualificationReceiptId
    && aircraft.qualificationReceiptId !== mapPack.qualificationReceiptId
  ) {
    if (referencedAircraft && !referencedMap) {
      mapPack = assetLibrary.maps.find((candidate) => (
        autonomyMapPackQualified(candidate)
        && candidate.qualificationReceiptId === referencedAircraft.qualificationReceiptId
      )) ?? mapPack;
    } else if (referencedMap && !referencedAircraft) {
      aircraft = assetLibrary.aircraft.find((candidate) => (
        isAutonomyAircraftAssetQualified(candidate)
        && candidate.qualificationReceiptId === referencedMap.qualificationReceiptId
      )) ?? aircraft;
    }
  }
  if (aircraft.id === workspace.aircraft.id && mapPack.id === workspace.mapPack.id) return workspace;
  const updatedAt = new Date().toISOString();
  return updatedWorkspace(workspace, {
    aircraft,
    mapPack,
    mission: {
      ...workspace.mission,
      aircraftProfileId: aircraft.id,
      mapPackId: mapPack.id,
      compiledPlan: null,
      updatedAt,
    },
  });
}


export function AutonomyPlatform() {
  const auth = useOptionalAuth();
  const theme = useEditionTheme();
  const location = useLocation();
  const { interfaceLocale } = useI18n();
  const chinese = interfaceLocale === "zh-CN";
  const copy = chinese ? SECTION_COPY.zh : SECTION_COPY.en;
  const ownerId = auth?.account?.id ?? "local";
  const edition = theme.id;
  const [workspace, setWorkspace] = useState(() => loadAutonomyWorkspace(ownerId, edition));
  const activeView = useRef({ ownerId, edition, pathname: location.pathname });
  const mounted = useRef(true);
  useEffect(() => { mounted.current = true; return () => { mounted.current = false; }; }, []);
  activeView.current = { ownerId, edition, pathname: location.pathname };
  const [workspaceError, setWorkspaceError] = useState<string | null>(null);
  const viewKey = JSON.stringify([ownerId, edition, location.pathname]);
  const [loadedViewKey, setLoadedViewKey] = useState<string | null>(null);
  const [assetLibrary, setAssetLibrary] = useState(() => {
    const current = loadAutonomyWorkspace(ownerId, edition);
    return loadAutonomyAssetLibrary(ownerId, edition, current);
  });
  const [missionComposerDraft, setMissionComposerDraft] = useState("");
  const [agentCorePlugins, setAgentCorePlugins] = useState<AgentCorePluginEntry[]>([]);
  const [agentCoreHealth, setAgentCoreHealth] = useState<"browser" | "checking" | "ready" | "unavailable">(
    publicDemoConsole ? "browser" : "checking",
  );
  const [agentCoreRestarting, setAgentCoreRestarting] = useState(false);
  useEffect(() => {
    const id = autonomyConversationId(location.pathname);
    const loadView = () => {
      try {
        preserveLegacyAutonomyConversation(ownerId, edition);
        const previous = loadAutonomyWorkspace(ownerId, edition);
        const next = id ? loadAutonomyConversation(ownerId, edition, id)
          : /^\/autonomy\/?$/u.test(location.pathname) ? newAutonomyConversation(previous) : previous;
        if (!next) throw new Error("AUTONOMY_CONVERSATION_NOT_FOUND");
        if (id) saveAutonomyWorkspace(ownerId, edition, next);
        setWorkspace(next);
        setAssetLibrary(loadAutonomyAssetLibrary(ownerId, edition, next));
        setWorkspaceError(null);
        setLoadedViewKey(JSON.stringify([ownerId, edition, location.pathname]));
      } catch {
        setWorkspaceError(chinese ? "无法读取或保存此会话，请检查本机存储后重试。" : "This conversation could not be read or saved. Check local storage and retry.");
      }
    };
    loadView();
    setMissionComposerDraft(
      !id && new URLSearchParams(location.search).get("from") === "tuning-chat"
        ? loadAutonomyHandoff() ?? "" : "",
    );
    const onChange = (event: Event) => {
      const detail = (event as CustomEvent).detail;
      if (id && detail?.ownerId === ownerId && detail?.edition === edition && detail?.id === id) loadView();
    };
    window.addEventListener(AUTONOMY_CONVERSATIONS_CHANGED, onChange);
    return () => window.removeEventListener(AUTONOMY_CONVERSATIONS_CHANGED, onChange);
  }, [edition, ownerId, location.pathname, location.search, chinese]);

  useEffect(() => {
    if (publicDemoConsole) {
      setAgentCoreHealth("browser");
      return undefined;
    }
    let active = true;
    setAgentCoreHealth("checking");
    void getAgentCoreStatus().then((status) => {
      if (active) setAgentCoreHealth(status.available ? "ready" : "unavailable");
    }).catch(() => {
      if (active) setAgentCoreHealth("unavailable");
    });
    return () => {
      active = false;
    };
  }, []);

  useEffect(() => {
    let active = true;
    void getAgentCoreBootstrap().then((bootstrap) => {
      if (active) setAgentCorePlugins(bootstrap.plugins);
    }).catch(() => {
      if (active) setAgentCorePlugins([]);
    });
    return () => {
      active = false;
    };
  }, [edition, location.pathname]);

  const retryAgentCore = useCallback(async () => {
    setAgentCoreRestarting(true);
    try {
      const status = await restartAgentCore();
      setAgentCoreHealth(status.available ? "ready" : "unavailable");
      if (status.available) {
        const bootstrap = await getAgentCoreBootstrap();
        setAgentCorePlugins(bootstrap.plugins);
      }
    } catch {
      setAgentCoreHealth("unavailable");
    } finally {
      setAgentCoreRestarting(false);
    }
  }, []);

  const persist = useCallback((next: AutonomyWorkspaceState) => {
    const id = next.mission.conversationId;
    if (id && isAutonomyConversationDeleted(ownerId, edition, id)) return;
    if (id && (next.mission.messages.length || next.mission.compiledPlan)) {
      saveAutonomyConversation(ownerId, edition, next);
    }
    const currentView = activeView.current;
    if (!mounted.current || currentView.ownerId !== ownerId || currentView.edition !== edition) return;
    const visibleId = autonomyConversationId(currentView.pathname);
    // 后台完成的旧会话仅写入自己的记录；不把新对话或其他会话切回去。
    if (visibleId ? visibleId !== id : id && (/^\/autonomy\/?$/u.test(currentView.pathname)
      || loadAutonomyWorkspace(ownerId, edition).mission.conversationId !== id)) return;
    const saved = saveAutonomyWorkspace(ownerId, edition, next);
    setWorkspace(saved);
    setAssetLibrary((current) => saveAutonomyAssetLibrary(
      ownerId,
      edition,
      withCurrentAutonomyAssets(current, saved),
    ));
  }, [edition, ownerId]);

  const registerExternalAsset = useCallback((
    version: AgentCoreAssetVersion,
    qualificationId: string | null = null,
    restore = false,
  ) => {
    const reference = externalAssetReferenceFromVersion(version, qualificationId);
    setAssetLibrary((current) => saveAutonomyAssetLibrary(
      ownerId,
      edition,
      withExternalAutonomyAsset(restore ? { ...current, removedMapIds: current.removedMapIds?.filter(id => id !== reference.id) } : current, reference),
    ));
    return reference;
  }, [edition, ownerId]);

  const bindQualifiedAssetPair = useCallback((
    job: AgentCoreAssetQualificationJob,
    mapVersion: AgentCoreAssetVersion,
    vehicleVersion: AgentCoreAssetVersion,
    runtimeContracts: AgentCoreAssetPairRuntimeContracts,
  ) => {
    const binding = bindVerifiedAssetPair(workspace, assetLibrary, job, mapVersion, vehicleVersion, runtimeContracts);
    if (!binding) return false;
    const { workspace: nextWorkspace, mapAsset, vehicleAsset } = binding;
    if (nextWorkspace.mission.conversationId && nextWorkspace.mission.messages.length) {
      saveAutonomyConversation(ownerId, edition, nextWorkspace);
    }
    const savedWorkspace = saveAutonomyWorkspace(ownerId, edition, nextWorkspace);
    setWorkspace(savedWorkspace);
    setAssetLibrary((current) => {
      const withPairReferences = withExternalAutonomyAsset(
        withExternalAutonomyAsset(current, mapAsset),
        vehicleAsset,
      );
      return saveAutonomyAssetLibrary(
        ownerId,
        edition,
        withCurrentAutonomyAssets(withPairReferences, savedWorkspace),
      );
    });
    return true;
  }, [assetLibrary, edition, ownerId, workspace]);

  const selectAircraft = useCallback((aircraftId: string) => {
    const aircraft = assetLibrary.aircraft.find((candidate) => candidate.id === aircraftId);
    if (
      !aircraft
      || !isAutonomyAircraftAssetQualified(aircraft)
      || aircraft.qualificationReceiptId !== workspace.mapPack.qualificationReceiptId
      || aircraft.id === workspace.aircraft.id
    ) return;
    const updatedAt = new Date().toISOString();
    persist(updatedWorkspace(workspace, {
      aircraft,
      mission: {
        ...workspace.mission,
        aircraftProfileId: aircraft.id,
        compiledPlan: null,
        updatedAt,
      },
    }));
  }, [assetLibrary.aircraft, persist, workspace]);

  const selectMap = useCallback((mapId: string) => {
    const mapPack = assetLibrary.maps.find((candidate) => candidate.id === mapId);
    if (
      !mapPack
      || !autonomyMapPackQualified(mapPack)
      || mapPack.qualificationReceiptId !== workspace.aircraft.qualificationReceiptId
      || mapPack.id === workspace.mapPack.id
    ) return;
    const updatedAt = new Date().toISOString();
    persist(updatedWorkspace(workspace, {
      mapPack,
      mission: {
        ...workspace.mission,
        mapPackId: mapPack.id,
        compiledPlan: null,
        updatedAt,
      },
    }));
  }, [assetLibrary.maps, persist, workspace]);

  const selectCatalogMap = useCallback(async (resourceId: string) => {
    try {
      const catalog = await getAgentCoreAssetPairCatalog();
      const pair = catalog.pairs.find((candidate) => (
        candidate.map_resource_id === resourceId
        && candidate.qualified_vehicle_asset_id === workspace.aircraft.agentCoreAssetId
        && candidate.status === "qualified_builtin"
      ));
      if (!pair) return false;
      const next = await bindCatalogAssetPair(workspace, assetLibrary, pair);
      persist(next);
      return true;
    } catch {
      return false;
    }
  }, [assetLibrary, persist, workspace]);

  const selectCatalogAircraft = useCallback(async (resourceId: string) => {
    const catalog = await getAgentCoreAssetPairCatalog();
    const pair = catalog.pairs.find((candidate) => (
      candidate.vehicle_resource_id === resourceId
      && candidate.qualified_map_asset_id === workspace.mapPack.agentCoreAssetId
      && candidate.status === "qualified_builtin"
    ));
    if (!pair) return false;
    persist(await bindCatalogAssetPair(workspace, assetLibrary, pair));
    return true;
  }, [assetLibrary, persist, workspace]);

  const removeAsset = useCallback((
    kind: "aircraft" | "map" | "external",
    id: string,
    contentSha256: string | null = null,
  ) => {
    if (kind === "map" || (kind === "external" && assetLibrary.externalAssets.some(asset => asset.id === id && asset.kind !== "vehicle"))) {
      setAssetLibrary(current => saveAutonomyAssetLibrary(ownerId, edition, {
        ...current,
        removedMapIds: [...new Set([...(current.removedMapIds ?? []), id])],
      }));
      return;
    }
    if (kind === "external") {
      setAssetLibrary((current) => saveAutonomyAssetLibrary(ownerId, edition, {
        ...current,
        externalAssets: current.externalAssets.filter((asset) => (
          asset.id !== id || (contentSha256 && asset.contentSha256 !== contentSha256)
        )),
      }));
      return;
    }
    const defaults = defaultAutonomyWorkspace();
    const removingCurrent = kind === "aircraft"
      ? workspace.aircraft.id === id
      : workspace.mapPack.id === id;
    const nextWorkspace = removingCurrent
      ? normalizeAutonomyWorkspace(updatedWorkspace(workspace, kind === "aircraft"
        ? {
            aircraft: defaults.aircraft,
            mission: {
              ...workspace.mission,
              aircraftProfileId: defaults.aircraft.id,
              compiledPlan: null,
              updatedAt: new Date().toISOString(),
            },
          }
        : {
            mapPack: defaults.mapPack,
            mission: {
              ...workspace.mission,
              mapPackId: defaults.mapPack.id,
              compiledPlan: null,
              updatedAt: new Date().toISOString(),
            },
          }))
      : workspace;
    const savedWorkspace = removingCurrent
      ? saveAutonomyWorkspace(ownerId, edition, nextWorkspace)
      : workspace;
    if (removingCurrent && savedWorkspace.mission.conversationId && savedWorkspace.mission.messages.length) {
      saveAutonomyConversation(ownerId, edition, savedWorkspace);
    }
    if (removingCurrent) setWorkspace(savedWorkspace);
    setAssetLibrary((current) => saveAutonomyAssetLibrary(
      ownerId,
      edition,
      withCurrentAutonomyAssets({
        ...current,
        aircraft: kind === "aircraft"
          ? current.aircraft.filter((asset) => asset.id !== id)
          : current.aircraft,
        maps: current.maps,
      }, savedWorkspace),
    ));
  }, [assetLibrary.externalAssets, edition, ownerId, workspace]);

  const sections: Array<{ id: AutonomySectionId; to: string }> = [
    { id: "overview", to: "/autonomy" },
    { id: "aircraft", to: "/autonomy/aircraft" },
    { id: "maps", to: "/autonomy/maps" },
    { id: "plugins", to: "/autonomy/plugins" },
    { id: "live", to: "/autonomy/live" },
  ];
  const currentSectionPath = normalizedAutonomyPath(location.pathname);
  const currentSection = sections.find((section) => section.to === currentSectionPath)?.id ?? "overview";
  const usesSidebarNavigation = edition === "autonomy";
  const healthAlert = agentCoreHealth === "unavailable" ? (
    <div className="agent-core-health-alert" role="alert">
      <ShieldCheck aria-hidden="true" />
      <span>
        {chinese
          ? "AGENT Core 未能启动；规划、插件、资产认证与执行均已安全闭锁。"
          : "AGENT Core could not start; planning, plugins, asset qualification, and execution are safely blocked."}
      </span>
      <button type="button" className="btn" disabled={agentCoreRestarting} onClick={() => void retryAgentCore()}>
        {agentCoreRestarting
          ? (chinese ? "正在重启" : "Restarting")
          : (chinese ? "重启 Core" : "Restart Core")}
      </button>
    </div>
  ) : null;

  return (
    <div className={`autonomy-platform-page${usesSidebarNavigation ? " is-sidebar-routed" : ""}`}>
      {!usesSidebarNavigation ? (
        <header className="autonomy-platform-header">
          <h1>{copy[currentSection]}</h1>
          <nav className="autonomy-section-switch" aria-label={copy.title}>
            <NavLink viewTransition to="/fly">{chinese ? "自由飞行" : "Free flight"}</NavLink>
            {sections.map(({ id, to }) => {
              const Icon = SECTION_ICONS[id];
              const selected = currentSectionPath === to;
              return (
                <NavLink
                  key={id}
                  to={to}
                  end={id === "overview"}
                  className={({ isActive }) => isActive || selected ? "active" : undefined}
                  aria-current={selected ? "page" : undefined}
                >
                  <Icon aria-hidden="true" />
                  <span>{copy[id]}</span>
                </NavLink>
              );
            })}
          </nav>
          {healthAlert}
        </header>
      ) : null}

      <main className="autonomy-platform-content">
        {usesSidebarNavigation && currentSection === "overview" ? <NavLink viewTransition className="btn" to="/fly">{chinese ? "自由飞行" : "Free flight"}</NavLink> : null}
        {usesSidebarNavigation ? healthAlert : null}
        {workspaceError ? <div role="alert">{workspaceError}</div> : loadedViewKey !== viewKey ? null : <Outlet context={{
          edition,
          chinese,
          workspace,
          assetLibrary,
          persist,
          selectAircraft,
          selectMap,
          selectCatalogMap,
          selectCatalogAircraft,
          registerExternalAsset,
          bindQualifiedAssetPair,
          agentCorePlugins,
          missionComposerDraft,
          setMissionComposerDraft,
          removeAsset,
        } satisfies WorkspaceContext} />}
      </main>
    </div>
  );
}

type ExecutionView = {
  accountId: string | null;
  conversationId: string;
  planRevisionId: string | null;
  threadId: string | null;
  state: string;
};

export function AutonomyOverview() {
  const {
    edition,
    chinese,
    workspace,
    assetLibrary,
    persist,
    agentCorePlugins,
    missionComposerDraft: composer,
    setMissionComposerDraft: setComposer,
  } = useAutonomyWorkspace();
  const auth = useOptionalAuth();
  const navigate = useNavigate();
  const ownerId = auth?.account?.id ?? "local";
  const generating = useAutonomyPlanning(ownerId, edition, workspace.mission.conversationId);
  const [executionView, setExecutionView] = useState<ExecutionView | null>(null);
  const [sendingChange, setSendingChange] = useState(false);
  const scope = JSON.stringify([ownerId, edition, workspace.mission.conversationId, workspace.mission.planningRunId]);
  const changeScope = useRef<string | null>(null);
  useEffect(() => {
    changeScope.current = scope;
    return () => { changeScope.current = null; };
  }, [scope]);
  const currentView = edition === "autonomy" && executionView?.accountId === (auth?.account?.id ?? null)
    && executionView.conversationId === workspace.mission.conversationId
    && executionView?.planRevisionId === workspace.mission.planningRunId ? executionView : null;
  const inFlight = currentView?.state === "executing" || currentView?.state === "holding";
  const executionMessageId = `execution-accepted:${workspace.mission.planningRunId ?? ""}`;
  const hasReceipt = workspace.mission.messages.some(item => item.id === executionMessageId);
  const waitingForRun = currentView?.state === "starting" || currentView?.state === "landing"
    || (edition === "autonomy" && !publicDemoConsole && Boolean(workspace.mission.compiledPlan)
      && (!currentView || currentView.state === "unavailable"))
    || (hasReceipt && !inFlight && !["completed", "failed"].includes(currentView?.state ?? ""));
  // 功能：
  //   在真实执行回执到达后，把受理状态写入原会话；不将受理冒充已经起飞。
  // 输入：
  //   无，使用当前已绑定的会话和计划修订。
  // 输出：
  //   无，持久化一条幂等的执行受理消息。
  const recordExecutionAccepted = () => {
    const id = workspace.mission.conversationId;
    if (!id) return;
    const current = loadAutonomyConversation(ownerId, edition, id);
    if (!current || current.mission.planningRunId !== workspace.mission.planningRunId || current.mission.messages.some((item) => item.id === executionMessageId)) return;
    const now = new Date().toISOString();
    persist({ ...current, mission: { ...current.mission, updatedAt: now, messages: [...current.mission.messages, {
      id: executionMessageId, role: "assistant", createdAt: now, planContractId: null,
      content: conversationUsesChinese(current) ? "本次仿真请求已受理。" : "Simulation request accepted.",
    }] } });
  };
  const preparationEvents = useAutonomyProgress(ownerId, edition, workspace.mission.conversationId);
  const submitting = useRef(false);
  const {
    settings: modelAccess,
    profiles: modelProfiles,
    activeProfileId,
    selectAccessMode,
    selectManagedModel,
    selectProfile,
  } = useModelAccess();
  const [contextMenuOpen, setContextMenuOpen] = useState(false);
  const [contextSubmenu, setContextSubmenu] = useState<"aircraft" | "map" | null>(null);
  const [selectedContextAircraftId, setSelectedContextAircraftId] = useState<string | null>(null);
  const [selectedContextMapId, setSelectedContextMapId] = useState<string | null>(null);
  const [assetPairCatalog, setAssetPairCatalog] = useState<AgentCoreAssetPairCatalog>(FALLBACK_ASSET_PAIR_CATALOG);
  const [error, setError] = useState<string | null>(null);
  const [managedModels, setManagedModels] = useState(
    auth?.account
      ? completeManagedModelCatalog([])
      : DEFAULT_MANAGED_MODEL_CATALOG,
  );
  const [managedModelsReady, setManagedModelsReady] = useState(!auth?.account);
  const [pendingAttachments, setPendingAttachments] = useState<File[]>([]);
  const [clarificationOther, setClarificationOther] = useState<Record<string, string>>({});
  const [openOtherQuestion, setOpenOtherQuestion] = useState<string | null>(null);
  const [inputProvenance, setInputProvenance] = useState<"text" | "web-speech" | "audio-attachment">("text");
  useEffect(() => {
    setError(null);
    setPendingAttachments([]);
    setInputProvenance("text");
    setContextMenuOpen(false);
    setContextSubmenu(null);
    setSelectedContextAircraftId(null);
    setSelectedContextMapId(null);
    setClarificationOther({});
    setOpenOtherQuestion(null);
  }, [ownerId, edition, workspace.mission.conversationId]);
  const contextMenuRef = useRef<HTMLDivElement>(null);
  const fileInputRef = useRef<HTMLInputElement>(null);
  const audioInputRef = useRef<HTMLInputElement>(null);
  const configuredProfiles = modelProfiles.filter((profile) => (
    profile.apiKey.trim()
    || (profile.agentCoreProfileId && profile.agentCoreSelectionId)
  ));
  const selectedManagedModel = managedModels.find(
    (model) => model.provider === modelAccess.managedProvider
      && model.model === modelAccess.managedModel
      && managedModelAvailableForAssistant(model),
  ) ?? null;
  const selectedCustomProfileId = modelAccess.accessMode === "byok"
    && configuredProfiles.some((profile) => profile.id === activeProfileId)
    ? activeProfileId
    : null;
  const selectedPlanningModel = modelAccess.accessMode === "platform"
    ? selectedManagedModel
      ? { accessMode: "platform" as const, provider: selectedManagedModel.provider, model: selectedManagedModel.model }
      : null
    : selectedCustomProfileId && modelAccess.model.trim()
      ? {
          accessMode: "byok" as const,
          provider: modelAccess.provider,
          model: modelAccess.model.trim(),
          agentCoreProfileId: modelAccess.agentCoreProfileId,
          agentCoreSelectionId: modelAccess.agentCoreSelectionId,
        }
      : null;
  const copy = chinese ? {
    question: "你希望无人机完成什么任务？",
    placeholder: "描述目标、途经点、环境和需要完成的工作…",
    workflow: "自主飞行任务",
    context: "任务上下文",
    aircraft: "选择无人机",
    map: "选择地图",
    selected: "已选择",
    notSelected: "未选择",
    clearSelection: "清除选择",
    back: "返回",
    allAircraft: "未选择地图，显示全部 13 种无人机",
    allMaps: "可用地图",
    filteredAircraft: "只显示与已选地图匹配的无人机",
    filteredMaps: "只显示与已选无人机匹配的地图",
    chooseBoth: "请同时选择一架无人机和一张匹配的地图，或将两项都清除后让系统根据任务自动选择。",
    pairNeedsQualification: "该无人机与地图在结构上兼容，但尚未完成实际仿真配对验收，请先在资产页完成配对认证。",
    selectedPairUnavailable: "已选无人机和地图的合格运行资产未安装，不能悄悄改用默认资产。",
    edit: "管理",
    send: "生成任务合同",
    model: "模型",
    addFiles: "添加任务文件",
    removeFile: "移除文件",
    fileLimit: "每个文件不超过 25 MB，一次最多 8 个。",
    invalidFile: "文件必须有效、每个不超过 25 MB，并且一次最多添加 8 个。",
    microphone: "使用语音输入",
    audioAttachment: "添加语音文件",
    voiceDisabled: "语音输入插件已关闭。",
    stopVoice: "停止语音输入",
    requestingVoice: "正在请求麦克风权限…",
    listening: "正在聆听…",
    voiceUnavailable: "当前环境无法使用语音输入，你仍可继续输入文字。",
    tooLong: "任务描述不能超过 2,000 个字符。",
    modelUnavailable: "请先选择可用于任务规划的模型。",
    modelFallback: "模型推理暂时不可用；系统已使用确定性安全编译器生成可审阅计划。",
    followUpPlaceholder: "继续补充地点、载荷、路线或安全要求…",
    deterministicPlanReply: "我已根据当前绑定的无人机、地图和安全约束生成可审阅的任务计划。你可以继续提出修改，我会在同一对话中更新任务合同与执行任务树。",
  } : {
    question: "What should your drone do?",
    placeholder: "Describe the goal, waypoints, environment, and work to complete…",
    workflow: "Autonomous mission",
    context: "Mission context",
    aircraft: "Select aircraft",
    map: "Select map",
    selected: "Selected",
    notSelected: "Not selected",
    clearSelection: "Clear selection",
    back: "Back",
    allAircraft: "No map selected; showing all 13 aircraft",
    allMaps: "Available maps",
    filteredAircraft: "Only aircraft compatible with the selected map are shown",
    filteredMaps: "Only maps compatible with the selected aircraft are shown",
    chooseBoth: "Select both a compatible aircraft and map, or clear both to let the mission choose automatically.",
    pairNeedsQualification: "This aircraft and map are structurally compatible but have not completed simulation pair qualification.",
    selectedPairUnavailable: "The qualified runtime assets for this selection are not installed; the app will not silently use defaults.",
    edit: "Manage",
    send: "Build mission contract",
    model: "Model",
    addFiles: "Attach mission files",
    removeFile: "Remove file",
    fileLimit: "Up to 8 files, 25 MB each.",
    invalidFile: "Files must be valid, at most 25 MB each, with no more than 8 attached.",
    microphone: "Use voice input",
    audioAttachment: "Attach an audio recording",
    voiceDisabled: "The voice-input plugin is disabled.",
    stopVoice: "Stop voice input",
    requestingVoice: "Requesting microphone access…",
    listening: "Listening…",
    voiceUnavailable: "Voice input is unavailable here. You can keep typing.",
    tooLong: "The mission description must stay within 2,000 characters.",
    modelUnavailable: "Choose an available planning model before continuing.",
    modelFallback: "Model reasoning was unavailable; the deterministic safety compiler generated a reviewable plan.",
    followUpPlaceholder: "Add a location, payload, route, or safety requirement…",
    deterministicPlanReply: "I generated a reviewable mission plan from the bound aircraft, map, and safety constraints. Continue with any changes and I will update the mission contract and execution graph in this conversation.",
  };
  const availableMapCatalog = useMemo(() => ({ ...assetPairCatalog, pairs: assetPairCatalog.pairs.filter(pair => {
    const assetId = pair.qualified_map_asset_id ?? (pair.map_resource_id === "dronedream-school-map" ? "dronedream.school-map.v1" : pair.map_resource_id);
    return !(assetLibrary.removedMapIds ?? []).includes(assetId);
  }) }), [assetPairCatalog, assetLibrary.removedMapIds]);
  const allAircraftChoices = useMemo(() => compatibleAircraftChoices(availableMapCatalog, null), [availableMapCatalog]);
  const allMapChoices = useMemo(() => compatibleMapChoices(availableMapCatalog, null), [availableMapCatalog]);
  const aircraftChoices = useMemo(
    () => compatibleAircraftChoices(availableMapCatalog, selectedContextMapId),
    [availableMapCatalog, selectedContextMapId],
  );
  const mapChoices = useMemo(
    () => compatibleMapChoices(availableMapCatalog, selectedContextAircraftId),
    [availableMapCatalog, selectedContextAircraftId],
  );
  const selectedAircraftChoice = allAircraftChoices.find((choice) => choice.resourceId === selectedContextAircraftId) ?? null;
  const selectedMapChoice = allMapChoices.find((choice) => choice.resourceId === selectedContextMapId) ?? null;
  const promptSuggestions = useMemo(() => autonomyPromptSuggestions(
    chinese,
    selectedAircraftChoice?.name[chinese ? "zh-CN" : "en-US"] ?? null,
    selectedMapChoice?.name[chinese ? "zh-CN" : "en-US"] ?? null,
  ), [chinese, selectedAircraftChoice, selectedMapChoice]);
  const contextSelectionComplete = (!selectedContextMapId && !selectedContextAircraftId)
    || isMissionReadyPair(selectedPair(availableMapCatalog, selectedContextMapId, selectedContextAircraftId));
  useEffect(() => {
    const selection = reconcilePairSelection(availableMapCatalog, selectedContextMapId, selectedContextAircraftId);
    if (selection.mapId !== selectedContextMapId) setSelectedContextMapId(selection.mapId);
    if (selection.vehicleId !== selectedContextAircraftId) setSelectedContextAircraftId(selection.vehicleId);
  }, [availableMapCatalog, selectedContextMapId, selectedContextAircraftId]);
  const localizedChoiceName = useCallback((choice: PairCatalogChoice | null) => (
    choice ? choice.name[chinese ? "zh-CN" : "en-US"] : copy.notSelected
  ), [chinese, copy.notSelected]);
  const appendTranscript = useCallback((transcript: string) => {
    setInputProvenance("web-speech");
    setComposer((current) => {
      const next = current.trim() ? `${current.trim()} ${transcript}` : transcript;
      return next.slice(0, 2_000);
    });
  }, [setComposer]);
  const voice = useVoiceInput({ locale: chinese ? "zh-CN" : "en", onTranscript: appendTranscript });
  const voicePlugins = agentCorePlugins.filter((plugin) => (
    plugin.placement.slot_id === "interaction.voice-input"
  ));
  const activeVoicePlugin = voicePlugins.find((plugin) => plugin.enabled && plugin.health === "healthy") ?? null;
  const voiceMode: "web-speech" | "audio-attachment" | "disabled" = activeVoicePlugin?.plugin_id === "voice.audio-attachment"
    ? "audio-attachment"
    : activeVoicePlugin?.plugin_id === "voice.web-speech" || voicePlugins.length === 0
      ? "web-speech"
      : "disabled";
  const enqueueAttachments = useCallback((files: File[], provenance: "text" | "audio-attachment" = "text") => {
    const valid = files.filter((file) => file.name.trim() && file.size > 0 && file.size <= 25 * 1024 * 1024);
    if (valid.length !== files.length) {
      setError(copy.invalidFile);
      return;
    }
    setPendingAttachments((current) => {
      const merged = [...current];
      for (const file of valid) {
        if (!merged.some((item) => item.name === file.name && item.size === file.size && item.lastModified === file.lastModified)) {
          merged.push(file);
        }
      }
      if (merged.length > 8) {
        setError(copy.invalidFile);
        return current;
      }
      return merged;
    });
    if (provenance === "audio-attachment") setInputProvenance("audio-attachment");
  }, [copy.invalidFile]);
  const conversationActive = workspace.mission.messages.length > 0 || Boolean(workspace.mission.compiledPlan);
  const conversationMessages: AutonomyConversationMessage[] = workspace.mission.messages.length
    ? workspace.mission.messages
    : workspace.mission.compiledPlan
      ? [
          {
            id: "migrated-user-message",
            role: "user",
            content: workspace.mission.intent,
            createdAt: workspace.mission.updatedAt,
            planContractId: null,
          },
          {
            id: "migrated-assistant-message",
            role: "assistant",
            content: workspace.mission.planningBrief || (conversationUsesChinese(workspace) ? "任务计划已生成。" : "The mission plan is ready."),
            createdAt: workspace.mission.updatedAt,
            planContractId: workspace.mission.compiledPlan.contractId,
          },
        ]
      : [];

  useEffect(() => {
    let active = true;
    void getAgentCoreAssetPairCatalog().then((catalog) => {
      if (active && catalog.pair_count === catalog.pairs.length) {
        setAssetPairCatalog(catalog);
      }
    }).catch(() => {
      // The immutable built-in matrix keeps the picker complete while the sidecar starts.
    });
    return () => { active = false; };
  }, []);

  useEffect(() => {
    if (!auth?.account) {
      setManagedModels(DEFAULT_MANAGED_MODEL_CATALOG);
      setManagedModelsReady(true);
      return;
    }
    let active = true;
    setManagedModelsReady(false);
    void getManagedModelCatalog()
      .then((catalog) => {
        if (!active) return;
        setManagedModels(completeManagedModelCatalog(catalog.models));
        setManagedModelsReady(true);
      })
      .catch(() => {
        if (!active) return;
        setManagedModels(completeManagedModelCatalog([]));
        setManagedModelsReady(true);
      });
    return () => {
      active = false;
    };
  }, [auth?.account]);

  useEffect(() => {
    if (
      modelAccess.accessMode !== "platform"
      || selectedManagedModel
      || !managedModelsReady
    ) return;
    const fallback = managedModels.find(managedModelAvailableForAssistant);
    if (fallback) selectManagedModel(fallback.provider, fallback.model);
  }, [
    managedModels,
    managedModelsReady,
    modelAccess.accessMode,
    selectManagedModel,
    selectedManagedModel,
  ]);

  useEffect(() => {
    if (!contextMenuOpen) return undefined;
    const closeOnOutside = (event: PointerEvent) => {
      if (!contextMenuRef.current?.contains(event.target as Node)) {
        setContextMenuOpen(false);
        setContextSubmenu(null);
      }
    };
    const closeOnEscape = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        if (contextSubmenu) setContextSubmenu(null);
        else setContextMenuOpen(false);
      }
    };
    document.addEventListener("pointerdown", closeOnOutside);
    document.addEventListener("keydown", closeOnEscape);
    return () => {
      document.removeEventListener("pointerdown", closeOnOutside);
      document.removeEventListener("keydown", closeOnEscape);
    };
  }, [contextMenuOpen, contextSubmenu]);

  useLayoutEffect(() => {
    if (!contextMenuOpen) return;
    const root = contextMenuRef.current;
    const menu = root?.querySelector<HTMLElement>(".autonomy-context-popover");
    if (!root || !menu) return;
    const place = () => {
      const margin = 16;
      const anchor = root.getBoundingClientRect();
      const width = menu.getBoundingClientRect().width;
      menu.style.left = `${Math.max(margin, Math.min(anchor.left, window.innerWidth - width - margin)) - anchor.left}px`;
      const submenu = menu.querySelector<HTMLElement>(".autonomy-context-submenu");
      if (!submenu) return;
      const row = submenu.parentElement!.getBoundingClientRect();
      const box = submenu.getBoundingClientRect();
      const right = row.right + 7;
      const left = right + box.width <= window.innerWidth - margin
        ? right
        : row.left - box.width - 7 >= margin
          ? row.left - box.width - 7
          : Math.max(margin, window.innerWidth - box.width - margin);
      const top = Math.max(margin, Math.min(row.bottom - box.height, window.innerHeight - box.height - margin));
      submenu.style.left = `${left - row.left}px`;
      submenu.style.top = `${top - row.top}px`;
      submenu.style.bottom = "auto";
      submenu.style.right = "auto";
    };
    place();
    const observer = new ResizeObserver(place);
    observer.observe(menu);
    const submenu = menu.querySelector<HTMLElement>(".autonomy-context-submenu");
    if (submenu) observer.observe(submenu);
    window.addEventListener("resize", place);
    window.addEventListener("scroll", place, true);
    return () => {
      observer.disconnect();
      window.removeEventListener("resize", place);
      window.removeEventListener("scroll", place, true);
    };
  }, [contextMenuOpen, contextSubmenu, selectedContextAircraftId, selectedContextMapId]);

  const sendFlightChange = async (text: string) => {
    const { conversationId, planningRunId } = workspace.mission;
    const zh = conversationUsesChinese(workspace);
    if (!conversationId || !planningRunId || !currentView?.threadId) return;
    if (pendingAttachments.length || text.length > 1000) {
      setError(zh ? "飞行中仅支持 1000 字以内的文字指令，请移除附件。" : "During flight, remove attachments and use up to 1,000 characters.");
      return;
    }
    voice.cancel();
    submitting.current = true;
    setSendingChange(true);
    setError(null);
    let received = false;
    try {
      const receipt = await submitRuntimeMessageToBoundAgentCore({
        edition, accountId: auth?.account?.id ?? null, conversationId, text,
        threadId: currentView.threadId, planRevisionId: planningRunId,
      });
      received = true;
      const saved = loadAutonomyConversation(ownerId, edition, conversationId);
      if (!saved || saved.mission.planningRunId !== planningRunId) return;
      const now = new Date().toISOString();
      const messages: AutonomyConversationMessage[] = [
        { id: receipt.message_id, role: "user", content: text, createdAt: now, planContractId: null },
        { id: `ack:${receipt.message_id}`, role: "assistant", createdAt: now, planContractId: null,
          content: zh ? "已收到更改，等待飞行系统确认。" : "Change received. Waiting for flight confirmation." },
      ];
      persist({ ...saved, mission: { ...saved.mission, updatedAt: now,
        messages: [...saved.mission.messages, ...messages] } });
      if (changeScope.current === scope) {
        setComposer(draft => draft.trim() === text ? "" : draft);
        setInputProvenance("text");
      }
    } catch (reason) {
      if (changeScope.current !== scope) return;
      setError(received
        ? (zh ? "更改已收到，但本地记录保存失败。请勿重复发送。" : "Change received, but saving the conversation failed. Do not resend.")
        : localizedAutonomyError(reason, zh, {
          zh: "未能确认指令是否收到。请检查任务状态，原计划已保留。",
          en: "Could not confirm delivery. Check the flight status. The original plan is intact.",
        }));
    } finally {
      submitting.current = false;
      setSendingChange(false);
    }
  };

  const submitMission = async (event?: FormEvent, intentOverride?: string, displayIntentOverride?: string) => {
    event?.preventDefault();
    if (submitting.current) return;
    const intent = (intentOverride ?? composer).trim();
    if (!intent) return;
    if (waitingForRun) return;
    if (inFlight) return sendFlightChange(intent);
    if (intent.length > 2_000) {
      setError(copy.tooLong);
      return;
    }
    if (!selectedPlanningModel || generating) {
      setError(copy.modelUnavailable);
      return;
    }
    voice.cancel();
    consumeAutonomyHandoff();
    const assistantWorkspaceId = workspace.mission.conversationId ?? createExperimentWorkspaceId();
    const releasePlanning = acquireAutonomyPlanning(ownerId, edition, assistantWorkspaceId);
    if (!releasePlanning) return;
    submitting.current = true;
    setError(null);
    let submittedWorkspace: AutonomyWorkspaceState | null = null;
    const responseChinese = taskUsesChinese(intent, conversationUsesChinese(workspace));
    try {
      const submittedAttachments = intentOverride === undefined
        ? pendingAttachments.slice(0, 8)
        : [];
      let selectedWorkspace: AutonomyWorkspaceState;
      if (!selectedContextAircraftId && !selectedContextMapId) {
        selectedWorkspace = resolveMissionAssets(workspace, assetLibrary, intent);
      } else {
        if (!selectedContextAircraftId || !selectedContextMapId) throw new Error(copy.chooseBoth);
        const pair = selectedPair(availableMapCatalog, selectedContextMapId, selectedContextAircraftId);
        if (!pair?.compatible) throw new Error(copy.chooseBoth);
        if (pair.status !== "qualified_builtin" || !pair.qualification_id) throw new Error(copy.pairNeedsQualification);
        try {
          selectedWorkspace = await bindCatalogAssetPair(workspace, assetLibrary, pair);
        } catch {
          throw new Error(copy.selectedPairUnavailable);
        }
      }
      const turnId = crypto.randomUUID();
      const replyChinese = taskUsesChinese(intent, conversationUsesChinese(selectedWorkspace));
      const followUpPrefix = replyChinese ? "\n补充指令：" : "\nFollow-up instruction: ";
      const revisedIntent = selectedWorkspace.mission.messages.length || selectedWorkspace.mission.compiledPlan
        ? `${selectedWorkspace.mission.intent.slice(0, Math.max(0, 2_000 - followUpPrefix.length - intent.length))}${followUpPrefix}${intent}`
        : intent;
      const submittedAt = new Date().toISOString();
      const userMessage: AutonomyConversationMessage = {
        id: `user-${turnId}`,
        role: "user",
        content: (displayIntentOverride ?? intent).trim(),
        createdAt: submittedAt,
        planContractId: null,
        attachments: submittedAttachments.map((file) => ({
          name: file.name,
          contentType: file.type || "application/octet-stream",
          byteSize: file.size,
        })),
      };
      const priorMessages = selectedWorkspace.mission.messages;
      const submitted = updatedWorkspace(selectedWorkspace, {
        mission: {
          ...selectedWorkspace.mission,
          intent: revisedIntent,
          conversationId: assistantWorkspaceId,
          messages: [...priorMessages, userMessage].slice(-100),
          aircraftProfileId: selectedWorkspace.aircraft.id,
          mapPackId: selectedWorkspace.mapPack.id,
          compiledPlan: null,
          planningRunId: null,
          planningError: null,
          updatedAt: submittedAt,
        },
      });
      // 首条消息先持久化并进入独立页面，资产或云端失败也不会吞掉会话。
      persist(submitted);
      submittedWorkspace = submitted;
      setComposer("");
      navigate(autonomyConversationPath(assistantWorkspaceId), { replace: !workspace.mission.conversationId });
      setPendingAttachments([]);
      setInputProvenance("text");
      const missionWorkspace = publicDemoConsole
        ? submitted
        : await reconcileAgentCoreWorkspace(submitted, assetLibrary);
      submittedWorkspace = missionWorkspace;
      const planning = await planAutonomyMission({
        edition,
        workspace: missionWorkspace,
        intent: revisedIntent,
        instruction: intent,
        conversationId: assistantWorkspaceId,
        turnId,
        chinese: replyChinese,
        selectedModel: selectedPlanningModel,
        accountId: auth?.account?.id ?? null,
        publicDemo: publicDemoConsole,
        requestPurpose: "initial_plan",
        attachments: submittedAttachments,
        inputChannel: inputProvenance === "text" ? "text" : "voice",
        transcriptSource: inputProvenance === "text" ? null : inputProvenance,
        onConversationTitle: listAutonomyConversations(ownerId, edition).some((item) => item.id === assistantWorkspaceId && item.generatedTitle)
          ? undefined : (title) => updateAutonomyConversation(ownerId, edition, assistantWorkspaceId, { title }),
        onProgress: (event) => publishAutonomyProgress(ownerId, edition, assistantWorkspaceId, event),
      });
      if (!planning.compiledPlan) {
        const updatedAt = new Date().toISOString();
        const assistantMessage: AutonomyConversationMessage = {
          id: `assistant-${turnId}`,
          role: "assistant",
          content: planning.planningBrief,
          createdAt: updatedAt,
          planContractId: null,
          clarification: planning.clarification ?? undefined,
        };
        persist(updatedWorkspace(missionWorkspace, {
          mission: {
            ...missionWorkspace.mission,
            intent: revisedIntent,
            planningModel: selectedPlanningModel,
            planningBrief: planning.planningBrief,
            planningRunId: planning.planningRunId,
            conversationId: assistantWorkspaceId,
            messages: [...priorMessages, userMessage, assistantMessage].slice(-100),
            aircraftProfileId: missionWorkspace.aircraft.id,
            mapPackId: missionWorkspace.mapPack.id,
            compiledPlan: null,
            currentStep: 0,
            updatedAt,
          },
        }));
        return;
      }
      const updatedAt = new Date().toISOString();
      const assistantMessage: AutonomyConversationMessage = {
        id: `assistant-${turnId}`,
        role: "assistant",
        content: planning.planningBrief || (replyChinese ? "任务计划已生成。" : "The mission plan is ready."),
        createdAt: updatedAt,
        planContractId: planning.compiledPlan.contractId,
      };
      persist(updatedWorkspace(missionWorkspace, {
        mission: {
          ...missionWorkspace.mission,
          intent: revisedIntent,
          planningModel: selectedPlanningModel,
          planningBrief: planning.planningBrief,
          planningRunId: planning.planningRunId,
          conversationId: assistantWorkspaceId,
          messages: [...priorMessages, userMessage, assistantMessage].slice(-100),
          aircraftProfileId: missionWorkspace.aircraft.id,
          mapPackId: missionWorkspace.mapPack.id,
          compiledPlan: planning.compiledPlan,
          currentStep: 0,
          updatedAt,
        },
      }));
    } catch (reason) {
      const message = localizedAutonomyError(reason, responseChinese, {
        zh: "请检查规划模型、任务资产与运行环境后重试。",
        en: "Check the planning model, mission assets, and runtime before trying again.",
      });
      if (submittedWorkspace) {
        try {
          const failedAt = new Date().toISOString();
          const recovery = reason instanceof AgentCoreRequestError
            && reason.message === "ROUTE_ALTERNATIVE_NO_FEASIBLE_CANDIDATE"
            ? (responseChinese
                ? "当前地图中的命名地点没有找到满足机体净空的可执行三维航迹。系统已保留任务；请检查所选地图与无人机，或更换目标地点后重新规划。"
                : "No clearance-valid 3D route was found between the named places for this aircraft. The task is preserved; review the selected map and aircraft or choose another destination, then replan.")
            : message;
          const failureMessage: AutonomyConversationMessage = {
            id: `assistant-error-${crypto.randomUUID()}`,
            role: "assistant",
            kind: "error",
            content: recovery,
            createdAt: failedAt,
            planContractId: null,
          };
          persist(updatedWorkspace(submittedWorkspace, { mission: {
            ...submittedWorkspace.mission,
            messages: [...submittedWorkspace.mission.messages, failureMessage].slice(-100),
            planningError: null,
            compiledPlan: null,
            updatedAt: failedAt,
          } }));
        } catch { setError(responseChinese ? "会话保存失败，请检查本机存储。" : "Conversation could not be saved. Check local storage."); }
      } else setError(message);
    } finally {
      submitting.current = false;
      releasePlanning();
    }
  };

  const composerPrompt = inFlight
    ? (chinese ? "向当前飞行发送更改" : "Send a change to this flight")
    : conversationActive ? copy.followUpPlaceholder : copy.placeholder;
  const voiceStatus = voice.state === "requesting"
    ? copy.requestingVoice
    : voice.state === "listening"
      ? copy.listening
      : voice.error
        ? copy.voiceUnavailable
        : null;

  return (
    <section className={`autonomy-command-page ${conversationActive ? "is-conversation" : ""}`} data-grants-hardware-authority="false">
      <div className={`autonomy-command-stage ${conversationActive ? "is-conversation" : ""}`}>
        {conversationActive ? (
          <div className="autonomy-conversation-scroll">
            <div className="autonomy-conversation-thread" aria-live="polite">
              {conversationMessages.map((message) => (
                <article className={`autonomy-conversation-message is-${message.role}`} key={message.id}>
                  {message.role === "assistant" ? (
                    <span className="autonomy-conversation-avatar" aria-hidden="true"><QuadcopterIcon /></span>
                  ) : null}
                  <div className="autonomy-conversation-body">
                    {/* Preserve the conversation while presenting internal clarification fields in the user's language. */}
                    {message.id === executionMessageId && workspace.mission.conversationId ? (
                      <InlineSimulationViewer
                        key={message.id}
                        chinese={conversationUsesChinese(workspace)}
                        conversationId={workspace.mission.conversationId}
                        viewState={currentView}
                        workspace={workspace}
                      />
                    ) : <p role={message.kind === "error" ? "alert" : undefined}>{message.clarification
                      ? clarificationBrief([], presentAutonomyClarification(message.clarification, conversationUsesChinese(workspace)), conversationUsesChinese(workspace))
                      : message.content}</p>}
                    {message.clarification?.questions.map((question) => {
                      const presentedClarification = presentAutonomyClarification({ questions: [question] }, conversationUsesChinese(workspace));
                      const presentedQuestion = presentedClarification?.questions[0] ?? question;
                      const key = `${message.id}:${question.questionId}`;
                      const active = conversationMessages.at(-1)?.id === message.id && !generating;
                      const otherOpen = openOtherQuestion === key;
                      return <section className="autonomy-clarification" key={key} aria-label={presentedQuestion.prompt}>
                        <strong>{presentedQuestion.prompt}</strong>
                        {presentedQuestion.options.length ? <div className="autonomy-clarification-options">
                          {presentedQuestion.options.map((option) => <button
                            type="button"
                            key={option.optionId}
                            disabled={!active}
                            onClick={() => {
                              const answerChinese = conversationUsesChinese(workspace);
                              void submitMission(
                                undefined,
                                clarificationOptionAnswer(presentedQuestion, option, answerChinese),
                                clarificationOptionDisplayAnswer(presentedQuestion, option, answerChinese),
                              );
                            }}
                          ><span>{option.optionId}</span><b>{option.label}</b></button>)}
                          {presentedQuestion.allowOther ? <button
                            type="button"
                            disabled={!active}
                            aria-expanded={otherOpen}
                            onClick={() => setOpenOtherQuestion((current) => current === key ? null : key)}
                          ><span>{String.fromCharCode(65 + presentedQuestion.options.length)}</span><b>{presentedQuestion.otherLabel}</b></button> : null}
                        </div> : null}
                        {presentedQuestion.allowOther && otherOpen ? <div className="autonomy-clarification-other">
                          <input
                            value={clarificationOther[key] ?? ""}
                            maxLength={240}
                            autoFocus
                            aria-label={presentedQuestion.otherLabel}
                            onChange={(event) => setClarificationOther((current) => ({ ...current, [key]: event.target.value }))}
                            onKeyDown={(event) => {
                              if (event.key === "Enter" && !event.nativeEvent.isComposing) {
                                event.preventDefault();
                                const answer = (clarificationOther[key] ?? "").trim();
                                if (answer) void submitMission(undefined, clarificationOtherAnswer(presentedQuestion, answer, conversationUsesChinese(workspace)));
                              }
                            }}
                          />
                          <button type="button" disabled={!(clarificationOther[key] ?? "").trim() || !active} onClick={() => {
                            const answer = (clarificationOther[key] ?? "").trim();
                            if (answer) void submitMission(undefined, clarificationOtherAnswer(presentedQuestion, answer, conversationUsesChinese(workspace)));
                          }}>{conversationUsesChinese(workspace) ? "提交" : "Submit"}</button>
                        </div> : null}
                      </section>;
                    })}
                    {message.attachments?.length ? (
                      <div className="autonomy-message-attachments">
                        {message.attachments.map((attachment) => (
                          <span key={`${message.id}:${attachment.name}:${attachment.byteSize}`}>
                            <Paperclip aria-hidden="true" />
                            {attachment.name}
                          </span>
                        ))}
                      </div>
                    ) : null}
                    {message.role === "assistant"
                      && workspace.mission.compiledPlan
                      && message.planContractId === workspace.mission.compiledPlan.contractId
                      ? <MissionPlanCard chinese={conversationUsesChinese(workspace)} workspace={workspace} title={listAutonomyConversations(ownerId, edition).find((item) => item.id === workspace.mission.conversationId)?.title ?? (conversationUsesChinese(workspace) ? "任务计划" : "Mission plan")} formatIssue={localizedPlanIssue} controls={edition === "autonomy" && !publicDemoConsole ? <AgentCoreLiveMission key={`${ownerId}:${workspace.mission.conversationId}:${workspace.mission.planningRunId}`} chinese={conversationUsesChinese(workspace)} workspace={workspace} planningModel={workspace.mission.planningModel} accountId={auth?.account?.id ?? null} compact onAccepted={recordExecutionAccepted} onViewState={setExecutionView} /> : undefined} />
                      : null}
                  </div>
                  {message.role === "user" ? (
                    <span className="autonomy-conversation-avatar is-user-account" aria-label={auth?.account?.displayName ?? (chinese ? "本地用户" : "Local user")}>
                      {auth?.account?.avatarUrl ? (
                        <img src={auth.account.avatarUrl} alt="" />
                      ) : auth?.account?.displayName ? (
                        auth.account.displayName.slice(0, 1).toLocaleUpperCase()
                      ) : (
                        <CircleUserRound aria-hidden="true" />
                      )}
                    </span>
                  ) : null}
                </article>
              ))}
              {generating ? (
                <article className="autonomy-conversation-message is-assistant is-generating" aria-label={conversationUsesChinese(workspace) ? "正在生成任务计划" : "Generating mission plan"}>
                  <span className="autonomy-conversation-avatar" aria-hidden="true"><QuadcopterIcon /></span>
                  <PreparationProgress events={preparationEvents} chinese={conversationUsesChinese(workspace)} />
                </article>
              ) : null}
            </div>
          </div>
        ) : (
          <>
            <div className="assistant-hero-icon autonomy-command-hero-icon" aria-hidden="true">
              <QuadcopterIcon />
            </div>
            <h2>{copy.question}</h2>
            <div className="assistant-examples autonomy-command-examples">
              {promptSuggestions.map((example, index) => (
                <button
                  type="button"
                  key={example.title}
                  title={example.body}
                  aria-label={example.title}
                  onClick={() => setComposer(example.body)}
                >
                  <span className="assistant-example-heading">
                    <AutonomyTemplateIcon index={index} />
                    <span>
                      <strong>{example.title}</strong>
                      <small>{example.body}</small>
                    </span>
                  </span>
                </button>
              ))}
            </div>
          </>
        )}
        <form className="assistant-composer autonomy-command-composer" onSubmit={submitMission}>
          <textarea
            value={composer}
            maxLength={2_000}
            rows={conversationActive ? 2 : 3}
            placeholder={composerPrompt}
            aria-label={composerPrompt}
            onChange={(event) => {
              setComposer(event.target.value);
              setError(null);
            }}
            onKeyDown={(event) => {
              if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) {
                event.preventDefault();
                event.currentTarget.form?.requestSubmit();
              }
            }}
          />
          <input
            ref={fileInputRef}
            type="file"
            multiple
            hidden
            onChange={(event) => {
              enqueueAttachments(Array.from(event.currentTarget.files ?? []));
              event.currentTarget.value = "";
            }}
          />
          <input
            ref={audioInputRef}
            type="file"
            accept="audio/*,.wav,.mp3,.m4a,.flac,.ogg,.opus,.aac"
            hidden
            onChange={(event) => {
              enqueueAttachments(Array.from(event.currentTarget.files ?? []), "audio-attachment");
              event.currentTarget.value = "";
            }}
          />
          {pendingAttachments.length ? (
            <div className="autonomy-pending-attachments" aria-label={copy.addFiles}>
              {pendingAttachments.map((file) => (
                <span key={`${file.name}:${file.size}:${file.lastModified}`}>
                  <Paperclip aria-hidden="true" />
                  <b>{file.name}</b>
                  <small>{Math.max(1, Math.ceil(file.size / 1024))} KB</small>
                  <button
                    type="button"
                    aria-label={`${copy.removeFile}: ${file.name}`}
                    title={`${copy.removeFile}: ${file.name}`}
                    onClick={() => {
                      const next = pendingAttachments.filter((item) => item !== file);
                      setPendingAttachments(next);
                      if (
                        inputProvenance === "audio-attachment"
                        && !next.some((item) => item.type.startsWith("audio/"))
                      ) setInputProvenance("text");
                    }}
                  >×</button>
                </span>
              ))}
            </div>
          ) : null}
          <div className="assistant-composer-bar">
            <div className="assistant-add-menu" ref={contextMenuRef}>
              <button
                type="button"
                className="assistant-add-button"
                aria-label={copy.context}
                title={copy.context}
                aria-haspopup="dialog"
                aria-expanded={contextMenuOpen}
                onClick={() => setContextMenuOpen((current) => {
                  if (current) setContextSubmenu(null);
                  return !current;
                })}
              >
                <Plus aria-hidden="true" strokeWidth={1.8} />
              </button>
              {contextMenuOpen ? (
                <div className="assistant-add-popover autonomy-context-popover" role="menu" aria-label={copy.context}>
                  <strong className="assistant-task-popover-title">{copy.context}</strong>
                  {edition === "autonomy" ? <button type="button" role="menuitem" className="autonomy-context-menu-row autonomy-context-file-action" onClick={() => {
                    setContextMenuOpen(false);
                    setContextSubmenu(null);
                    fileInputRef.current?.click();
                  }}><Paperclip aria-hidden="true" /><b>{copy.addFiles}</b></button> : null}
                  {(["aircraft", "map"] as const).map((kind) => {
                    const open = contextSubmenu === kind;
                    const isAircraft = kind === "aircraft";
                    const choices = isAircraft ? allAircraftChoices : allMapChoices;
                    const availableChoices = isAircraft ? aircraftChoices : mapChoices;
                    const selectedId = isAircraft ? selectedContextAircraftId : selectedContextMapId;
                    const selectedChoice = isAircraft ? selectedAircraftChoice : selectedMapChoice;
                    const title = selectedChoice ? localizedChoiceName(selectedChoice) : isAircraft ? copy.aircraft : copy.map;
                    return <div className="autonomy-context-cascade" key={kind} onPointerEnter={() => setContextSubmenu(kind)}>
                      <button
                        type="button"
                        role="menuitem"
                        className="autonomy-context-menu-row"
                        aria-haspopup="menu"
                        aria-expanded={open}
                        onFocus={() => setContextSubmenu(kind)}
                        onClick={() => setContextSubmenu(kind)}
                      >
                        {isAircraft ? <QuadcopterIcon aria-hidden="true" /> : <Layers3 aria-hidden="true" />}
                        <b>{title}</b>
                        <ChevronRight aria-hidden="true" />
                      </button>
                      {open ? <div className="autonomy-context-submenu" role="menu" aria-label={isAircraft ? copy.aircraft : copy.map}>
                        <button
                          type="button"
                          role="menuitemradio"
                          aria-checked={!selectedId}
                          className="autonomy-context-choice is-clear"
                          onClick={() => {
                            if (isAircraft) setSelectedContextAircraftId(null);
                            else setSelectedContextMapId(null);
                            setError(null);
                            setContextSubmenu(null);
                          }}
                        ><b>{copy.clearSelection}</b>{!selectedId ? <span aria-hidden="true">✓</span> : null}</button>
                        {choices.map((choice) => {
                          const selected = selectedId === choice.resourceId;
                          const available = availableChoices.some((item) => item.resourceId === choice.resourceId && item.qualifiedPairCount > 0);
                          return <button
                            type="button"
                            className="autonomy-context-choice"
                            role="menuitemradio"
                            aria-checked={selected}
                            disabled={!available}
                            title={available ? undefined : chinese ? "暂无可用飞行配对" : "No available flight pairing"}
                            key={choice.resourceId}
                            onClick={() => {
                              if (isAircraft) setSelectedContextAircraftId(choice.resourceId);
                              else setSelectedContextMapId(choice.resourceId);
                              setError(null);
                              setContextSubmenu(null);
                            }}
                          ><b>{choice.name[chinese ? "zh-CN" : "en-US"]}</b>{selected ? <span aria-hidden="true">✓</span> : null}</button>;
                        })}
                      </div> : null}
                    </div>;
                  })}
                </div>
              ) : null}
            </div>
            <span className="assistant-task-chip is-explicit"><Route aria-hidden="true" />{copy.workflow}</span>
            {selectedAircraftChoice || conversationActive ? <span className="assistant-asset-chip is-aircraft">
              <QuadcopterIcon aria-hidden="true" />{selectedAircraftChoice
                ? localizedChoiceName(selectedAircraftChoice)
                : catalogAssetPresentation("vehicle", workspace.aircraft.agentCoreAssetId?.trim() || workspace.aircraft.id, workspace.aircraft.name, chinese).name}
            </span> : null}
            {selectedMapChoice || conversationActive ? <span className="assistant-asset-chip is-map">
              <Layers3 aria-hidden="true" />{selectedMapChoice
                ? localizedChoiceName(selectedMapChoice)
                : catalogAssetPresentation("map", workspace.mapPack.agentCoreAssetId?.trim() || workspace.mapPack.id, workspace.mapPack.name, chinese).name}
            </span> : null}
            <span className="assistant-composer-spacer" />
            <AssistantModelPicker
              ariaLabel={copy.model}
              chooseModelLabel={chinese ? "选择模型" : "Choose model"}
              defaultGroupLabel={chinese ? "默认" : "Default"}
              customGroupLabel={chinese ? "自定义" : "Custom"}
              addCustomModelLabel={chinese ? "添加自定义模型" : "Add custom model"}
              temporarilyUnavailableLabel={chinese ? "暂时不可用" : "Temporarily unavailable"}
              defaultModels={managedModels}
              customProfiles={configuredProfiles}
              selectedDefault={modelAccess.accessMode === "platform" ? selectedManagedModel : null}
              selectedCustomId={selectedCustomProfileId}
              disabled={!managedModelsReady}
              onSelectDefault={(model) => {
                selectAccessMode("platform");
                selectManagedModel(model.provider, model.model);
              }}
              onSelectCustom={(profileId) => {
                selectProfile(profileId);
                selectAccessMode("byok");
              }}
              onOpenSettings={() => openAppSettings("model")}
            />
            <button
              type="button"
              className={`assistant-voice-button ${voice.state === "listening" ? "listening" : ""}`}
              aria-label={voice.state === "listening" ? copy.stopVoice : voiceMode === "audio-attachment" ? copy.audioAttachment : copy.microphone}
              title={voice.state === "listening" ? copy.stopVoice : voiceMode === "audio-attachment" ? copy.audioAttachment : copy.microphone}
              onClick={() => {
                if (voiceMode === "disabled") {
                  setError(copy.voiceDisabled);
                  return;
                }
                if (voiceMode === "audio-attachment") {
                  audioInputRef.current?.click();
                  return;
                }
                if (voice.state === "listening") {
                  voice.stop();
                  return;
                }
                void voice.start();
              }}
            >
              <Mic aria-hidden="true" strokeWidth={1.9} />
            </button>
            <button
              type="submit"
              className="assistant-send-button"
              disabled={!composer.trim() || sendingChange || waitingForRun || generating
                || (!inFlight && (!managedModelsReady || !selectedPlanningModel || !contextSelectionComplete))}
              aria-label={copy.send}
              title={contextSelectionComplete ? copy.send : copy.chooseBoth}
            >
              <ArrowUp aria-hidden="true" strokeWidth={2} />
            </button>
          </div>
          {voiceStatus ? <p className="assistant-composer-status">{voiceStatus}</p> : null}
          {inFlight && <p className="assistant-composer-status" role="status">{sendingChange
            ? (chinese ? "正在发送更改…" : "Sending change…")
            : (chinese ? "更改会发给当前飞行，系统先请求悬停，再评估指令。" : "Changes go to this flight. The system requests a hold before reviewing them.")}</p>}
          {error || workspace.mission.planningError ? <p className="assistant-composer-error" role="alert">{error || workspace.mission.planningError}</p> : null}
        </form>
      </div>
    </section>
  );
}

const MAP_REPRESENTATION_LABELS: Record<AutonomyMapPack["representation"], { zh: string; en: string }> = {
  "hybrid-3d": { zh: "混合三维", en: "Hybrid 3D" },
  mesh: { zh: "网格", en: "Mesh" },
  "point-cloud": { zh: "点云", en: "Point cloud" },
  occupancy: { zh: "占据栅格 / ESDF", en: "Occupancy / ESDF" },
  terrain: { zh: "地形 / DEM", en: "Terrain / DEM" },
};

function mapRepresentationLabel(value: AutonomyMapPack["representation"], chinese: boolean): string {
  return chinese ? MAP_REPRESENTATION_LABELS[value].zh : MAP_REPRESENTATION_LABELS[value].en;
}

const VEHICLE_DETAIL_LABELS: Record<string, string> = {
  air_pressure: "气压计",
  air_speed: "空速计",
  altitude_hold: "定高飞行",
  basic_control: "基础控制",
  camera: "相机",
  camera_imu: "相机惯性测量单元",
  camera_perception_without_camera_dependency: "未安装相机时的视觉感知",
  camera_pointing: "定向拍摄",
  corridor_navigation: "走廊导航",
  custom_optical_flow: "光流",
  depth_avoidance: "深度避障",
  depth_avoidance_without_additional_sensor: "未增加深度传感器时的深度避障",
  depth_camera: "深度相机",
  depth_only_vertical_clearance: "仅依赖深度相机的垂直净空判断",
  doorways: "门口通行",
  external_vision: "外部视觉定位",
  forward_avoidance: "前向避障",
  forward_obstacle_avoidance_without_additional_sensor: "未增加前视传感器时的前向避障",
  full_surround_avoidance_without_additional_sensor: "未增加环视传感器时的全向避障",
  gps_denied_hover: "无卫星定位悬停",
  gpu_lidar: "激光雷达",
  ground_clearance: "离地净空",
  horizontal_clearance: "水平净空",
  hover: "悬停",
  imu: "惯性测量单元",
  indoor_autonomy_without_perception: "无感知设备的室内自主飞行",
  indoor_corridors: "室内走廊",
  indoor_navigation: "室内导航",
  indoor_position_hold: "室内定点",
  inspection: "巡检",
  landmark_navigation: "视觉路标导航",
  long_range_fixed_wing: "固定翼长航程",
  magnetometer: "磁力计",
  marker_detection: "标记识别",
  metric_depth_without_additional_sensor: "未增加测距传感器时的绝对深度估计",
  navsat: "卫星定位",
  near_field_avoidance: "近场避障",
  odometry_publisher: "视觉里程计",
  open_area: "开放场地",
  outdoor_long_range: "室外长航程",
  outdoor_research: "室外研究",
  precision_landing: "精确降落",
  site_transit: "场地间转运",
  stairs: "楼梯间",
  state_fusion: "状态融合",
  target_tracking: "目标跟踪",
  tight_doorways: "狭窄门口",
  transition_flight: "转换飞行",
  vertical_takeoff: "垂直起降",
  visual_detection: "视觉检测",
  visual_odometry: "视觉里程计",
  vtol_research: "垂直起降研究",
};

function localizedVehicleDetails(values: string[], chinese: boolean): string {
  if (values.length === 0) return "—";
  return values.map((value) => chinese ? (VEHICLE_DETAIL_LABELS[value] ?? value) : value).join(" · ");
}

function RepositoryAssetPreview({
  kind,
  previewUrl,
  previewKey,
  name,
}: {
  kind: CatalogAssetKind;
  previewUrl: string | null;
  previewKey: string | null;
  name: string;
}) {
  const FallbackIcon = kind === "map" ? Layers3 : QuadcopterIcon;
  return (
    <span
      className={`autonomy-repository-preview is-${kind === "map" ? "map" : "aircraft"}`}
      data-preview-key={previewKey ?? undefined}
    >
      <FallbackIcon aria-hidden="true" />
      {previewUrl ? (
        <img
          src={previewUrl}
          alt={name}
          loading="lazy"
          onError={(event) => { event.currentTarget.hidden = true; }}
        />
      ) : null}
    </span>
  );
}

const REPOSITORY_PENDING_SLOTS = [1, 2, 3, 4, 5] as const;

function RepositoryPendingCard({ kind, index, chinese }: { kind: CatalogAssetKind; index: number; chinese: boolean }) {
  const name = kind === "map"
    ? (chinese ? "地图待添加" : "Map Pending")
    : (chinese ? "无人机待添加" : "Aircraft Pending");
  const previewUrl = `${import.meta.env.BASE_URL}assets/${kind === "map" ? "maps/images/kumpula-campus-source.jpg" : "aircraft/images/x500-depth.webp"}`;
  return <article className="autonomy-repository-pending" aria-disabled="true" data-pending-slot={index}>
    <div className="autonomy-repository-card-surface" aria-label={`${name} ${index}`}>
      <RepositoryAssetPreview kind={kind} previewUrl={previewUrl} previewKey={null} name={`${name} ${index}`} />
      <span className="autonomy-repository-copy"><strong>{name}</strong></span>
    </div>
    <button
      type="button"
      className="autonomy-repository-delete"
      aria-label={chinese ? `删除待添加${kind === "map" ? "地图" : "无人机"}` : `Delete pending ${kind}`}
      disabled
    ><Trash2 aria-hidden="true" /></button>
  </article>;
}

type RepositoryDetails = {
  title: string;
  description?: string;
  rows: Array<[string, string]>;
  kind: CatalogAssetKind;
  previewKey: string | null;
};

function useHiddenCatalogResources(kind: CatalogAssetKind): [Set<string>, (key: string) => void] {
  const storageKey = `dronedream:autonomy-hidden-catalog:v1:${kind}`;
  const [hidden, setHidden] = useState<Set<string>>(() => {
    try {
      const parsed = JSON.parse(window.localStorage.getItem(storageKey) ?? "[]") as unknown;
      return new Set(Array.isArray(parsed) ? parsed.filter((item): item is string => typeof item === "string").slice(0, 100) : []);
    } catch {
      return new Set();
    }
  });
  const hide = (key: string) => setHidden((current) => {
    const next = new Set(current);
    next.add(key);
    try {
      window.localStorage.setItem(storageKey, JSON.stringify([...next].slice(0, 100)));
    } catch {
      // The catalog remains hidden for this session when storage is disabled.
    }
    return next;
  });
  return [hidden, hide];
}

export function AutonomyAircraft() {
  const {
    edition,
    chinese,
    assetLibrary,
    selectAircraft,
    selectCatalogAircraft,
    registerExternalAsset,
    removeAsset,
  } = useAutonomyWorkspace();
  const [details, setDetails] = useState<RepositoryDetails | null>(null);
  const [selectedRepositoryAircraftId, setSelectedRepositoryAircraftId] = useState<string | null>(null);
  const [hiddenCatalogResources, hideCatalogResource] = useHiddenCatalogResources("vehicle");
  const [defaultResources, setDefaultResources] = useState<AgentCoreVehicleResource[]>([]);
  const [resourceStates, setResourceStates] = useState<Record<string, "idle" | "working" | "qualification" | "ready" | "error">>({});
  const catalogDefinitions = catalogAssetDefinitions("vehicle");
  const customAircraft = assetLibrary.aircraft.filter((aircraft) => !catalogDefinitions.some(definition => definition.key === catalogAssetKey(
    "vehicle",
    aircraft.agentCoreAssetId?.trim() || aircraft.id,
    aircraft.name,
  )));
  const externalAircraft = unrepresentedExternalAssets(
    "vehicle",
    [
      ...catalogDefinitions.map((definition) => ({ id: definition.resourceId, name: definition.en })),
      ...customAircraft.map((aircraft) => ({ id: aircraft.agentCoreAssetId?.trim() || aircraft.id, name: aircraft.name })),
    ],
    assetLibrary.externalAssets,
  );
  const openAircraftDetails = (aircraft: AutonomyWorkspaceState["aircraft"]) => setDetails({
    title: catalogAssetPresentation("vehicle", aircraft.agentCoreAssetId?.trim() || aircraft.id, aircraft.name, chinese).name,
    kind: "vehicle",
    previewKey: catalogAssetKey("vehicle", aircraft.agentCoreAssetId?.trim() || aircraft.id, aircraft.name),
    rows: [
      [chinese ? "制造商" : "Manufacturer", aircraft.manufacturer || "—"],
      [chinese ? "机架" : "Airframe", aircraft.airframe || "—"],
      [chinese ? "飞控" : "Flight controller", aircraft.flightController || "—"],
      [chinese ? "传感器" : "Sensors", localizedVehicleDetails(aircraft.sensors, chinese)],
      [chinese ? "固件" : "Firmware", aircraft.firmware || aircraft.autopilot.toUpperCase()],
      [chinese ? "控制接口" : "Control interface", aircraft.controlInterface.toUpperCase()],
      [chinese ? "机身尺寸" : "Body size", `${aircraft.bodyLengthM} × ${aircraft.bodyWidthM} × ${aircraft.bodyHeightM} m`],
      [chinese ? "空机质量" : "Dry mass", `${aircraft.dryMassKg.toFixed(2)} kg`],
      [chinese ? "最大起飞质量" : "Takeoff mass", `${aircraft.maximumTakeoffMassKg.toFixed(2)} kg`],
      [chinese ? "任务载荷" : "Payload", `${aircraft.maximumPickupPayloadKg} kg`],
      [chinese ? "电池能量" : "Battery", `${aircraft.batteryEnergyWh} Wh`],
      [chinese ? "速度上限" : "Speed limit", `${aircraft.maximumSpeedMps} m/s`],
    ],
  });
  useEffect(() => {
    let active = true;
    void listAgentCoreVehicleResources().then((catalog) => {
      if (active) setDefaultResources(catalog.resources);
    }).catch(() => {
      if (active) setDefaultResources([]);
    });
    return () => { active = false; };
  }, []);
  const resourceName = (resource: AgentCoreVehicleResource) => resource.display_name[chinese ? "zh-CN" : "en-US"];
  const openResourceDetails = (resource: AgentCoreVehicleResource) => setDetails({
    title: resourceName(resource),
    kind: "vehicle",
    previewKey: catalogAssetKey("vehicle", resource.resource_id, resourceName(resource)),
    rows: [
      [chinese ? "说明" : "Description", resource.description[chinese ? "zh-CN" : "en-US"]],
      [chinese ? "来源" : "Source", `PX4 Gazebo Models @ ${resource.analysis.source_commit.slice(0, 12)}`],
      [chinese ? "许可证" : "License", resource.license.spdx_id],
      [chinese ? "机型" : "Vehicle class", chinese
        ? (resource.vehicle_class === "multicopter" ? "多旋翼" : resource.vehicle_class === "vtol" ? "垂直起降固定翼" : resource.vehicle_class)
        : resource.vehicle_class],
      [chinese ? "传感器" : "Sensors", localizedVehicleDetails(resource.analysis.resolved_sensor_types, chinese)],
      [chinese ? "模型依赖" : "Model dependencies", resource.analysis.dependency_models.join(" · ") || (chinese ? "无外部模型依赖" : "No external model dependency")],
      [chinese ? "适合任务" : "Recommended for", localizedVehicleDetails(resource.analysis.recommended_for, chinese)],
      [chinese ? "不适合任务" : "Excluded from", localizedVehicleDetails(resource.analysis.excluded_from, chinese)],
      [chinese ? "预解析" : "Pre-analysis", chinese ? "已完成 SDF、传感器、插件和依赖解析" : "SDF, sensor, plugin, and dependency analysis complete"],
      [chinese ? "飞行状态" : "Flight", chinese ? "需解析依赖并与具体地图配对验收" : "Requires dependencies and aircraft-map qualification"],
    ],
  });
  const prepareDefaultResource = async (resource: AgentCoreVehicleResource) => {
    if (resourceStates[resource.resource_id] === "working") return;
    setResourceStates((current) => ({ ...current, [resource.resource_id]: "working" }));
    try {
      const created = await createAgentCoreRemoteAssetImportJob({
        source_type: resource.source.source_type,
        location: resource.source.location,
        expected_kind: resource.source.expected_kind,
        source_format: resource.source.source_format,
        expected_sha256: resource.source.expected_sha256,
        git_ref: resource.source.git_ref,
        subpath: resource.source.subpath,
      });
      const processed = await processAgentCoreAssetImportJob(created.job_id);
      if (processed.asset_id) {
        const contentSha256 = processed.qualified_content_sha256
          ?? processed.normalized_content_sha256;
        const bootstrap = await getAgentCoreBootstrap();
        const version = bootstrap.asset_versions.find((candidate) => (
          candidate.asset_id === processed.asset_id
          && (!contentSha256 || candidate.content_sha256 === contentSha256)
        ));
        if (version) registerExternalAsset(version);
      }
      setResourceStates((current) => ({
        ...current,
        [resource.resource_id]: processed.state === "qualified" ? "ready"
          : processed.state === "needs_input" ? "qualification" : "error",
      }));
    } catch {
      setResourceStates((current) => ({ ...current, [resource.resource_id]: "error" }));
    }
  };

  return (
    <section className="autonomy-repository-page">
      <h1 className="sr-only">{chinese ? "无人机" : "Aircraft"}</h1>
      <div className="autonomy-repository-toolbar">
        <p>{chinese ? "双击卡片查看详情" : "Double-click a card for details"}</p>
        <AutonomyAssetConnectorPanel kind="vehicle" chinese={chinese} compact />
      </div>
      <div className="autonomy-repository-grid" aria-label={chinese ? "无人机仓库" : "Aircraft repository"}>
        {catalogDefinitions.filter((definition) => !hiddenCatalogResources.has(definition.key)).map((definition) => {
          const aircraft = assetLibrary.aircraft.find((candidate) => catalogAssetKey(
            "vehicle",
            candidate.agentCoreAssetId?.trim() || candidate.id,
            candidate.name,
          ) === definition.key);
          const resource = defaultResources.find((candidate) => (
            candidate.resource_id === definition.resourceId
            || catalogAssetKey("vehicle", candidate.resource_id, resourceName(candidate)) === definition.key
          ));
          const presentation = catalogAssetPresentation("vehicle", definition.resourceId, definition.en, chinese);
          const state = resource ? resourceStates[resource.resource_id] ?? "idle" : "idle";
          return <article
            key={definition.key}
            data-catalog-resource="true"
            data-selected={selectedRepositoryAircraftId === (aircraft?.id ?? definition.resourceId)}
          >
            <button
              type="button"
              className="autonomy-repository-card-surface"
              onClick={() => {
                void selectCatalogAircraft(definition.resourceId).then((selected) => {
                  if (selected) setSelectedRepositoryAircraftId(aircraft?.id ?? definition.resourceId);
                }).catch(() => setResourceStates((current) => ({ ...current, [definition.resourceId]: "error" })));
              }}
              onDoubleClick={() => {
                if (aircraft) openAircraftDetails(aircraft);
                else if (resource) openResourceDetails(resource);
                else setDetails({ title: presentation.name, kind: "vehicle", previewKey: presentation.key, rows: [[chinese ? "状态" : "Status", chinese ? "资源目录可见，运行服务启动后加载详情" : "Catalogued; details load when the runtime is ready"]] });
              }}
            >
              <RepositoryAssetPreview kind="vehicle" previewUrl={presentation.previewUrl} previewKey={presentation.key} name={presentation.name} />
              <span className="autonomy-repository-copy">
                <strong title={presentation.name}>{presentation.name}</strong>
              </span>
            </button>
            {resource && !aircraft ? <button
              type="button"
              className="autonomy-repository-interpret"
              data-state={state === "working" ? "busy" : state === "ready" ? "done" : state === "error" ? "error" : undefined}
              disabled={state === "working" || state === "ready" || state === "qualification"}
              aria-label={chinese ? `准备 ${presentation.name}` : `Prepare ${presentation.name}`}
              title={chinese ? "准备这个无人机资源" : "Prepare this aircraft resource"}
              onClick={() => void prepareDefaultResource(resource)}
            ><Upload aria-hidden="true" /></button> : null}
            <button
              type="button"
              className="autonomy-repository-delete"
              aria-label={chinese ? "删除无人机" : "Delete aircraft"}
              title={chinese ? `删除 ${presentation.name}` : `Delete ${presentation.name}`}
              onClick={() => {
                hideCatalogResource(definition.key);
                if (aircraft?.id === selectedRepositoryAircraftId) setSelectedRepositoryAircraftId(null);
              }}
            ><Trash2 aria-hidden="true" /></button>
          </article>;
        })}
        {customAircraft.map((aircraft) => {
          const presentation = catalogAssetPresentation("vehicle", aircraft.agentCoreAssetId?.trim() || aircraft.id, aircraft.name, chinese);
          return <article key={aircraft.id} data-selected={selectedRepositoryAircraftId === aircraft.id}>
            <button type="button" className="autonomy-repository-card-surface" onClick={() => {
              setSelectedRepositoryAircraftId(aircraft.id);
              selectAircraft(aircraft.id);
            }} onDoubleClick={() => openAircraftDetails(aircraft)}>
              <RepositoryAssetPreview kind="vehicle" previewUrl={presentation.previewUrl} previewKey={presentation.key} name={presentation.name} />
              <span className="autonomy-repository-copy"><strong title={presentation.name}>{presentation.name}</strong></span>
            </button>
            <AssetInterpretButton edition={edition} chinese={chinese} kind="vehicle" assetId={aircraft.agentCoreAssetId ?? null} contentSha256={aircraft.agentCoreContentSha256 ?? null} name={aircraft.name} />
            <button type="button" className="autonomy-repository-delete" aria-label={chinese ? "删除无人机" : "Delete aircraft"} title={chinese ? `删除 ${aircraft.name}` : `Delete ${aircraft.name}`} onClick={() => removeAsset("aircraft", aircraft.id)}><Trash2 aria-hidden="true" /></button>
          </article>;
        })}
        {externalAircraft.map((asset) => (
          <article key={`${asset.id}:${asset.contentSha256}`}>
            <button
              type="button"
              className="autonomy-repository-card-surface"
              onDoubleClick={() => setDetails({
                title: asset.name,
                kind: "vehicle",
                previewKey: catalogAssetKey("vehicle", asset.id, asset.name),
                rows: [
                  [chinese ? "来源" : "Source", asset.sourceApplication || "—"],
                  [chinese ? "格式" : "Format", asset.sourceFormat.toUpperCase()],
                  [chinese ? "状态" : "Status", asset.maturity.replaceAll("_", " ")],
                ],
              })}
            >
              <RepositoryAssetPreview kind="vehicle" previewUrl={null} previewKey={null} name={asset.name} />
              <span className="autonomy-repository-copy"><strong title={asset.name}>{asset.name}</strong></span>
            </button>
            <AssetInterpretButton edition={edition} chinese={chinese} kind="vehicle" assetId={asset.id} contentSha256={asset.contentSha256} name={asset.name} />
            <button type="button" className="autonomy-repository-delete" aria-label={chinese ? "删除无人机" : "Delete aircraft"} title={chinese ? `删除 ${asset.name}` : `Delete ${asset.name}`} onClick={() => removeAsset("external", asset.id, asset.contentSha256)}><Trash2 aria-hidden="true" /></button>
          </article>
        ))}
        {catalogDefinitions.length + customAircraft.length + externalAircraft.length < 6
          ? REPOSITORY_PENDING_SLOTS.slice(0, 6 - catalogDefinitions.length - customAircraft.length - externalAircraft.length)
            .map((slot) => <RepositoryPendingCard key={`vehicle-pending-${slot}`} kind="vehicle" index={slot} chinese={chinese} />)
          : null}
      </div>
      {details ? <RepositoryDetailsDialog chinese={chinese} details={details} onClose={() => setDetails(null)} /> : null}
    </section>
  );
}

export function AutonomyMaps() {
  const {
    chinese,
    edition,
    removeAsset,
    assetLibrary,
    selectMap,
    selectCatalogMap,
    workspace,
  } = useAutonomyWorkspace();
  const [details, setDetails] = useState<RepositoryDetails | null>(null);
  const [selectedRepositoryMapId, setSelectedRepositoryMapId] = useState<string | null>(null);
  const [defaultResources, setDefaultResources] = useState<AgentCoreMapResource[]>([]);
  const [requestedPage, setRequestedPage] = useState(0);
  const removedMapIds = assetLibrary.removedMapIds ?? [];
  const catalogDefinitions = catalogAssetDefinitions("map").filter((definition) => (
    !removedMapIds.includes(definition.resourceId)
    && !(definition.assetId && removedMapIds.includes(definition.assetId))
  ));
  const customMaps = assetLibrary.maps.filter(map => !catalogAssetKey("map", map.agentCoreAssetId || map.id, map.name));
  const externalMaps = unrepresentedExternalAssets("map", [
    ...catalogDefinitions.map(item => ({ id: item.resourceId, name: item.en })),
    ...customMaps.map(map => ({ id: map.agentCoreAssetId || map.id, name: map.name })),
  ], assetLibrary.externalAssets);
  const mapsPerPage = 6;
  const importOffset = catalogDefinitions.length + customMaps.length;
  const totalMaps = importOffset + externalMaps.length;
  const pageCount = Math.max(1, Math.ceil(totalMaps / mapsPerPage));
  const page = Math.min(requestedPage, pageCount - 1);
  const start = page * mapsPerPage;
  const end = start + mapsPerPage;
  const visibleCatalog = catalogDefinitions.slice(start, end);
  const visibleCustom = customMaps.slice(Math.max(0, start - catalogDefinitions.length), Math.max(0, end - catalogDefinitions.length));
  const visibleImports = externalMaps.slice(Math.max(0, start - importOffset), Math.max(0, end - importOffset));
  const openMapDetails = useCallback((
    mapPack: AutonomyMapPack,
    resource: AgentCoreMapResource | undefined,
    title: string,
  ) => setDetails({
    title,
    kind: "map",
    previewKey: catalogAssetKey("map", mapPack.agentCoreAssetId?.trim() || mapPack.id, mapPack.name),
    rows: [
      [chinese ? "类型" : "Type", mapRepresentationLabel(mapPack.representation, chinese)],
      [chinese ? "坐标系" : "Coordinates", mapPack.coordinateFrame],
      [chinese ? "分辨率" : "Resolution", `${mapPack.resolutionM} m`],
      [chinese ? "建筑" : "Buildings", String(resource?.analysis.building_count ?? resource?.analysis.model_count ?? "—")],
      [chinese ? "范围" : "Size", `${(resource?.analysis.bounds_m ?? mapPack.boundsM).x} × ${(resource?.analysis.bounds_m ?? mapPack.boundsM).y} × ${(resource?.analysis.bounds_m ?? mapPack.boundsM).z} m`],
      [chinese ? "来源" : "Source", resource?.analysis.source_page ?? (resource?.source.source_type === "bundled_ddpkg" ? "City of Helsinki open data" : resource?.source.source_type ?? "—")],
    ],
  }), [chinese]);

  useEffect(() => {
    let active = true;
    void listAgentCoreMapResources().then((catalog) => {
      if (active) setDefaultResources(catalog.resources);
    }).catch(() => {
      if (active) setDefaultResources([]);
    });
    return () => { active = false; };
  }, []);
  const resourceName = (resource: AgentCoreMapResource) => resource.display_name[chinese ? "zh-CN" : "en-US"];
  const openResourceDetails = (resource: AgentCoreMapResource) => setDetails({
    title: resourceName(resource),
    kind: "map",
    previewKey: catalogAssetKey("map", resource.resource_id, resourceName(resource)),
    rows: [
      [chinese ? "建筑" : "Buildings", String(resource.analysis.building_count ?? resource.analysis.model_count ?? 0)],
      [chinese ? "坐标系" : "Coordinates", resource.analysis.coordinate_frame ?? "—"],
      [chinese ? "分辨率" : "Resolution", typeof resource.analysis.resolution_m === "number" ? `${resource.analysis.resolution_m} m` : "—"],
      [chinese ? "范围" : "Size", resource.analysis.bounds_m ? `${resource.analysis.bounds_m.x} × ${resource.analysis.bounds_m.y} × ${resource.analysis.bounds_m.z} m` : "—"],
      [chinese ? "来源" : "Source", resource.analysis.source_page ?? (resource.source.source_type === "bundled_ddpkg" ? "City of Helsinki open data" : resource.source.source_type)],
      [chinese ? "许可" : "License", resource.license.spdx_id],
    ],
  });
  return (
    <section className="autonomy-repository-page autonomy-map-repository">
      <h1 className="sr-only">{chinese ? "地图" : "Maps"}</h1>
      <div className="autonomy-repository-toolbar">
        <p>{chinese ? "双击卡片查看详情" : "Double-click a card for details"}</p>
        {pageCount > 1 && <nav className="fixed-scenarios-pagination" aria-label={chinese ? "地图分页" : "Map pages"}>
          <button type="button" aria-label={chinese ? "上一页" : "Previous page"} disabled={page === 0} onClick={() => setRequestedPage(page - 1)}><ChevronLeft aria-hidden="true" /></button>
          <span aria-live="polite">{page + 1} / {pageCount}</span>
          <button type="button" aria-label={chinese ? "下一页" : "Next page"} disabled={page === pageCount - 1} onClick={() => setRequestedPage(page + 1)}><ChevronRight aria-hidden="true" /></button>
        </nav>}
        <AutonomyAssetConnectorPanel kind="map" chinese={chinese} compact />
      </div>
      <div
        className="autonomy-repository-grid"
        role="region"
        aria-label={chinese ? "地图仓库" : "Map repository"}
      >
        {visibleCatalog.map((definition) => {
          const mapPack = assetLibrary.maps.find((candidate) => catalogAssetKey(
            "map",
            candidate.agentCoreAssetId?.trim() || candidate.id,
            candidate.name,
          ) === definition.key);
          const resource = defaultResources.find((candidate) => (
            candidate.resource_id === definition.resourceId
            || catalogAssetKey("map", candidate.resource_id, resourceName(candidate)) === definition.key
          ));
          const presentation = catalogAssetPresentation("map", definition.resourceId, definition.en, chinese);
          return <article
            key={definition.key}
            data-catalog-resource="true"
            data-selected={selectedRepositoryMapId === (mapPack?.id ?? definition.resourceId)}
          >
            <button
              type="button"
              className="autonomy-repository-card-surface"
              onClick={() => {
                void selectCatalogMap(definition.resourceId).then((selected) => {
                  if (selected) setSelectedRepositoryMapId(mapPack?.id ?? definition.resourceId);
                });
              }}
              onDoubleClick={() => {
                if (mapPack) openMapDetails(mapPack, resource, presentation.name);
                else if (resource) openResourceDetails(resource);
                else setDetails({ title: presentation.name, kind: "map", previewKey: presentation.key, rows: [[chinese ? "状态" : "Status", chinese ? "资源目录可见，运行服务启动后加载详情" : "Catalogued; details load when the runtime is ready"]] });
              }}
            >
              <RepositoryAssetPreview kind="map" previewUrl={presentation.previewUrl} previewKey={presentation.key} name={presentation.name} />
              <span className="autonomy-repository-copy"><strong title={presentation.name}>{presentation.name}</strong></span>
            </button>
            <button type="button" className="autonomy-repository-delete" aria-label={chinese ? "删除地图" : "Delete map"} onClick={() => removeAsset("map", mapPack?.agentCoreAssetId || definition.assetId || definition.resourceId)}><Trash2 aria-hidden="true" /></button>
          </article>;
        })}
        {visibleCustom.map(map => <article key={map.id} data-selected={workspace.mapPack.id === map.id}>
          <button type="button" className="autonomy-repository-card-surface"
            onClick={() => selectMap(map.id)} onDoubleClick={() => openMapDetails(map, undefined, map.name)}>
            <RepositoryAssetPreview kind="map" previewUrl={null} previewKey={null} name={map.name} />
            <span className="autonomy-repository-copy"><strong>{map.name}</strong></span>
          </button>
          <button type="button" className="autonomy-repository-delete" aria-label={chinese ? "删除地图" : "Delete map"} onClick={() => removeAsset("map", map.agentCoreAssetId || map.id)}><Trash2 aria-hidden="true" /></button>
        </article>)}
        {visibleImports.map((asset) => {
          const name = asset.name;
          return <article key={`${asset.id}:${asset.contentSha256}`}>
            <button type="button" className="autonomy-repository-card-surface" onDoubleClick={() => setDetails({
              title: name, kind: "map", previewKey: null,
              rows: [
                [chinese ? "状态" : "Status", asset.maturity === "visual_only"
                  ? (chinese ? "仅可浏览" : "Visualization only")
                  : asset.maturity.replaceAll("_", " ")],
                [chinese ? "格式" : "Format", asset.sourceFormat],
                [chinese ? "来源" : "Source", asset.sourceApplication || "—"],
              ],
            })}>
              <RepositoryAssetPreview kind="map" previewUrl={null} previewKey={null} name={name} />
              <span className="autonomy-repository-copy"><strong>{name}</strong></span>
            </button>
            <AssetInterpretButton edition={edition} chinese={chinese} kind="map" assetId={asset.id} contentSha256={asset.contentSha256} name={name} />
            <button type="button" className="autonomy-repository-delete" aria-label={chinese ? "删除地图" : "Delete map"} onClick={() => removeAsset("external", asset.id, asset.contentSha256)}><Trash2 aria-hidden="true" /></button>
          </article>;
        })}
        {totalMaps < mapsPerPage && REPOSITORY_PENDING_SLOTS.slice(0, mapsPerPage - totalMaps)
          .map((slot) => <RepositoryPendingCard key={`map-pending-${slot}`} kind="map" index={slot} chinese={chinese} />)}
      </div>
      {details ? <RepositoryDetailsDialog chinese={chinese} details={details} onClose={() => setDetails(null)} /> : null}
    </section>
  );
}

function RepositoryDetailsDialog({
  chinese,
  details,
  onClose,
}: {
  chinese: boolean;
  details: RepositoryDetails;
  onClose: () => void;
}) {
  const [selectedBuilding, setSelectedBuilding] = useState<CatalogBuildingSelection | null>(null);
  const [mapMetadata, setMapMetadata] = useState<CatalogMapMetadata | null>(null);
  const [vehicleMetadata, setVehicleMetadata] = useState<CatalogVehicleMetadata | null>(null);
  const rows = details.kind === "map" && mapMetadata ? [
    [chinese ? "类型" : "Type", "Hybrid 3D"],
    [chinese ? "坐标系" : "Coordinates", mapMetadata.coordinate_frame],
    [chinese ? "分辨率" : "Resolution", `${Number(mapMetadata.resolution_m.toFixed(3))} m`],
    [chinese ? "建筑" : "Buildings", String(mapMetadata.building_count)],
    [chinese ? "范围" : "Size", `${mapMetadata.bounds_m.x} × ${mapMetadata.bounds_m.y} × ${mapMetadata.bounds_m.z} m`],
    [chinese ? "来源" : "Source", mapMetadata.source],
  ] : details.kind === "vehicle" && vehicleMetadata ? [
    ...details.rows.filter(([label]) => !["Dry mass", "空机质量", "Source", "来源"].includes(label)),
    [chinese ? "空机质量" : "Dry mass", `${Number(vehicleMetadata.mass_kg.toFixed(3))} kg`],
    [chinese ? "模型尺寸" : "Model size", `${vehicleMetadata.size_m.map(value => Number(value.toFixed(3))).join(" × ")} m`],
    [chinese ? "来源" : "Source", `PX4 Gazebo Models @ ${vehicleMetadata.source_revision.slice(0, 12)}`],
  ] : details.rows;
  return (
    <div className="autonomy-repository-dialog-backdrop" role="presentation" onMouseDown={(event) => {
      if (event.target === event.currentTarget) onClose();
    }}>
      <section className="autonomy-repository-dialog" data-kind={details.kind} role="dialog" aria-modal="true" aria-label={details.title}>
        <header><h2>{details.title}</h2><button type="button" onClick={onClose} aria-label={chinese ? "关闭" : "Close"}><X aria-hidden="true" /></button></header>
        <div className="autonomy-repository-dialog-body">
          <div className="autonomy-repository-dialog-copy">
            {details.description ? <p>{details.description}</p> : null}
            <dl>{rows.map(([label, value]) => <div key={label}><dt>{label}</dt><dd>{value}</dd></div>)}</dl>
            {details.kind === "map" && selectedBuilding ? <aside
              className="autonomy-repository-building-card"
              aria-live="polite"
              data-building-number={selectedBuilding.number}
            >
              <dl>
                <div><dt>{chinese ? "编号" : "No."}</dt><dd>{selectedBuilding.number}</dd></div>
                <div><dt>{chinese ? "名称" : "Name"}</dt><dd>{chinese ? selectedBuilding.name_zh : selectedBuilding.name}</dd></div>
                <div><dt>{chinese ? "功能" : "Function"}</dt><dd>{chinese ? selectedBuilding.function_zh : selectedBuilding.function}</dd></div>
              </dl>
            </aside> : null}
          </div>
          <RepositoryAsset3DView
            kind={details.kind}
            previewKey={details.previewKey}
            name={details.title}
            chinese={chinese}
            onBuildingSelect={details.kind === "map" ? setSelectedBuilding : undefined}
            onMapMetadata={details.kind === "map" ? setMapMetadata : undefined}
            onVehicleMetadata={details.kind === "vehicle" ? setVehicleMetadata : undefined}
          />
        </div>
      </section>
    </div>
  );
}

// 仿真开始后跟随受控机体。电源键只控制观察画面。
function InlineSimulationViewer({
  chinese,
  conversationId,
  viewState,
  workspace,
}: {
  chinese: boolean;
  conversationId: string;
  viewState: ExecutionView | null;
  workspace: AutonomyWorkspaceState;
}) {
  const viewer = useRef<HTMLElement>(null);
  const [override, setOverride] = useState<boolean | null>(null);
  const threadId = viewState?.threadId;
  const [sources, setSources] = useState<AgentCoreLiveSource[]>([]);
  const [follow, setFollow] = useState(false);
  const [cameraId, setCameraId] = useState<string | null>(null);
  const state = viewState?.conversationId === conversationId ? viewState.state.toLowerCase() : "";
  const stopped = ["failed", "aborted", "cancelled", "canceled"].includes(state);
  const powered = override ?? follow;
  const sourceId = hasObserver(sources) ? "observer" : cameraId;
  const active = ["executing", "holding", "landing"].includes(state);
  const executionComplete = viewState?.conversationId === conversationId
    && ["complete", "completed", "verified"].includes(viewState.state.toLowerCase());

  useEffect(() => {
    setSources([]);
    setFollow(false);
    setCameraId(null);
  }, [threadId]);

  useEffect(() => {
    if (!threadId || !active) return;
    let cancelled = false;
    let timer = 0;
    const refresh = async () => {
      try {
        const catalog = await getAgentCoreLiveSources(threadId);
        if (cancelled) return;
        setSources(catalog.sources);
        // Open the observer while Gazebo starts. Manual power-off takes
        // precedence, and an idle or hardware-only thread never autoplays.
        if (catalog.mode === "simulation" || hasObserver(catalog.sources)) setFollow(true);
        const source = catalog.sources.find(item => item.mode === "simulation" && item.ready && item.transport === "agent-core-frame");
        if (source && !hasObserver(catalog.sources)) {
          const frame = await getAgentCoreLiveFrame(threadId, source.id);
          if (cancelled) return;
          const bitmap = await createImageBitmap(frame);
          if (!cancelled) setCameraId(bitmap.width > 0 && bitmap.height > 0 ? source.id : null);
          bitmap.close();
        } else setCameraId(null);
      } catch { if (!cancelled) setCameraId(null); }
      if (!cancelled) timer = window.setTimeout(refresh, 950);
    };
    void refresh();
    return () => { cancelled = true; window.clearTimeout(timer); };
  }, [active, threadId]);

  useEffect(() => {
    if (powered && threadId) viewer.current?.scrollIntoView?.({ block: "nearest" });
  }, [powered, threadId]);

  const livePath = active && sourceId
    ? `/autonomy/conversations/${encodeURIComponent(conversationId)}/live?source=${encodeURIComponent(sourceId)}&autoplay=1`
    : null;
  return <section ref={viewer} className="autonomy-inline-simulation" data-state={viewState?.state ?? "unbound"}>
    <header>
      <span>{executionComplete
        ? (chinese ? "本次飞行已结束。" : "Flight ended.")
        : stopped ? (chinese ? "本次任务已停止。" : "Mission stopped.")
        : state === "landing" ? (chinese ? "正在降落…" : "Landing…")
        : state === "holding" ? (chinese ? "已请求悬停，正在处理指令。" : "Hold requested. Processing the instruction.")
        : state === "executing" ? (chinese ? "已收到你的开始指令，仿真正在运行。" : "Start command received. Simulation is running.")
        : state === "unavailable" ? (chinese ? "暂时无法确认飞行状态，正在重连…" : "Flight status unavailable. Reconnecting…")
        : (chinese ? "正在核对飞行状态…" : "Checking flight status…")}</span>
      <div className="flight-tools">
        <button type="button" aria-pressed={powered}
          aria-label={powered ? (chinese ? "关闭运行画面" : "Turn off simulation view") : (chinese ? "打开运行画面" : "Turn on simulation view")}
          onClick={() => setOverride(!powered)}><Power aria-hidden="true" /></button>
        {livePath
          ? <Link to={livePath} aria-label={chinese ? "在 Live 中查看" : "Open in Live"}><Video aria-hidden="true" /></Link>
          : <button type="button" disabled aria-label={chinese ? "Live 画面尚未就绪" : "Live view is not ready"}><Video aria-hidden="true" /></button>}
      </div>
    </header>
    {powered && threadId && <FlightView key={threadId} threadId={threadId} workspace={workspace}
      chinese={chinese} sources={sources} follow={follow} ended={stopped || executionComplete} />}
  </section>;
}

// 功能：
//   显示当前任务状态与显式启动入口；仅在确认时调用绑定计划的执行接口。
// 输入：
//   chinese：对话语言；workspace：当前会话；planningModel：规划时的模型；accountId：账户。
// 输出：
//   panel：启动检查、确认按钮及执行状态面板。
export function AgentCoreLiveMission({
  chinese,
  workspace,
  planningModel,
  accountId,
  compact = false,
  onAccepted,
  onViewState,
}: {
  chinese: boolean;
  workspace: AutonomyWorkspaceState;
  planningModel: AutonomyWorkspaceState["mission"]["planningModel"];
  accountId: string | null;
  compact?: boolean;
  onAccepted?: () => void;
  onViewState?: (value: ExecutionView) => void;
}) {
  const [thread, setThread] = useState<Awaited<ReturnType<typeof getBoundAgentCoreThread>>>(null);
  const [runtimeReady, setRuntimeReady] = useState<boolean | null>(null);
  const [runtimeIssue, setRuntimeIssue] = useState<string | null>(null);
  const [executionEvidence, setExecutionEvidence] = useState<AgentCoreExecutionEvidence | null>(null);
  const [working, setWorking] = useState(false);
  const [runtimeMessage, setRuntimeMessage] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [refreshError, setRefreshError] = useState<string | null>(null);
  const callbacks = useRef({ onAccepted, onViewState });
  callbacks.current = { onAccepted, onViewState };
  const startLock = useRef(false);
  const requestGeneration = useRef(0);
  const runtimeSetupLock = useRef(false);
  const [accepted, setAccepted] = useState(false);
  const conversationId = workspace.mission.conversationId;
  const planRevisionId = workspace.mission.planningRunId;
  const contractId = workspace.mission.compiledPlan?.contractId;
  const binding = useMemo(() => ({
    edition: "autonomy" as const,
    accountId,
    conversationId: conversationId || "",
  }), [accountId, conversationId]);

  useEffect(() => {
    setThread(null);
    setRuntimeReady(null);
    setRuntimeIssue(null);
    setRefreshError(null);
    setExecutionEvidence(null);
    setError(null);
    if (!conversationId) return undefined;
    let cancelled = false;
    let refreshing = false;
    let terminalEvidenceKey: string | null = null;
    let restored = false;
    const refresh = async () => {
      if (refreshing || startLock.current) return;
      const generation = requestGeneration.current;
      const stale = () => cancelled || generation !== requestGeneration.current;
      refreshing = true;
      try {
        const nextThread = await getBoundAgentCoreThread(binding);
        if (stale()) return;
        setThread(nextThread);
        if (nextThread?.state === "awaiting_confirmation") {
          const runtime = await getAgentCoreRuntimeStatus();
          if (stale()) return;
          const ready = runtime.runtime_available && runtime.resources_ready && runtime.provisioned;
          setRuntimeReady(ready);
          setRuntimeIssue(runtime.issue);
          if (ready) runtimeSetupLock.current = false;
          if (runtime.runtime_available && runtime.resources_ready && !runtime.provisioned
            && runtime.issue === "RUNTIME_PROVISION_REQUIRED" && !runtimeSetupLock.current) {
            runtimeSetupLock.current = true;
            void startAgentCoreRuntimeSetup().catch(() => {
              runtimeSetupLock.current = false;
            });
          }
        }
        setRefreshError(null);
        if (compact && callbacks.current.onViewState) {
          const view = { accountId, conversationId, planRevisionId, threadId: nextThread?.thread_id ?? null,
            state: nextThread?.state ?? "unbound" };
          callbacks.current.onViewState(view);
          if (nextThread && ["executing", "holding", "landing"].includes(nextThread.state)) {
            const plan = nextThread.messages?.filter(item => item.kind === "plan" && item.role === "assistant").at(-1);
            if (!restored && planRevisionId && plan?.metadata?.plan_revision_id === planRevisionId) {
              restored = true;
              callbacks.current.onAccepted?.();
            }
          }
        }
        if (stale()) return;
        if (nextThread && (["completed", "failed"].includes(nextThread.state)
          || (!compact && nextThread.state === "executing"))) {
          const key = JSON.stringify([nextThread.thread_id, nextThread.updated_at, nextThread.state]);
          if (terminalEvidenceKey === key) return;
          try {
            const evidence = await getAgentCoreExecutionEvidence(nextThread.thread_id);
            if (stale()) return;
            if (evidence.thread_id !== nextThread.thread_id || (contractId && evidence.result && evidence.result.contract_id !== contractId)) {
              throw new Error("EVIDENCE_BINDING_MISMATCH");
            }
            if (evidence.result && nextThread.state !== "executing") terminalEvidenceKey = key;
            setExecutionEvidence(evidence);
          } catch (reason) {
            if (stale()) return;
            setExecutionEvidence(null);
            if (!(reason instanceof AgentCoreRequestError) || reason.status !== 404) {
              setRefreshError(chinese ? "暂时无法核对本次执行记录。" : "Could not verify this run's evidence yet.");
            }
          }
        } else {
          terminalEvidenceKey = null;
          setExecutionEvidence(null);
        }
      } catch (reason) {
        if (!stale()) {
          terminalEvidenceKey = null;
          setRuntimeReady(false);
          setThread(null);
          setExecutionEvidence(null);
          callbacks.current.onViewState?.({ accountId, conversationId, planRevisionId, threadId: null, state: "unavailable" });
          setRefreshError(localizedAutonomyError(reason, chinese, {
            zh: "AGENT Core 暂时不可用。",
            en: "AGENT Core is unavailable.",
          }));
        }
      } finally {
        refreshing = false;
      }
    };
    void refresh();
    const timer = window.setInterval(() => void refresh(), 1_500);
    return () => {
      cancelled = true;
      window.clearInterval(timer);
    };
  }, [accountId, binding, chinese, contractId, conversationId, compact, planRevisionId]);

  const executionInput = {
    ...binding,
    planRevisionId: workspace.mission.planningRunId ?? "",
    accessMode: planningModel.accessMode,
    provider: planningModel.provider,
    model: planningModel.model,
    agentCoreProfileId: planningModel.accessMode === "byok"
      ? planningModel.agentCoreProfileId ?? null
      : null,
    agentCoreSelectionId: planningModel.accessMode === "byok"
      ? planningModel.agentCoreSelectionId ?? null
      : null,
  };
  const start = async () => {
    if (startLock.current || accepted || working || runtimeReady !== true || thread?.state !== "awaiting_confirmation" || !workspace.mission.planningRunId) return;
    startLock.current = true;
    requestGeneration.current++;
    const view = { accountId, conversationId: binding.conversationId, planRevisionId, threadId: thread.thread_id };
    callbacks.current.onViewState?.({ ...view, state: "starting" });
    setWorking(true);
    setError(null);
    try {
      const receipt = await executeBoundAgentCoreMission(executionInput);
      setAccepted(true);
      setThread((current) => current ? { ...current, state: receipt.state } : current);
      callbacks.current.onViewState?.({ ...view, state: receipt.state });
      callbacks.current.onAccepted?.();
    } catch (reason) {
      callbacks.current.onViewState?.({ ...view, state: "unavailable" });
      setError(localizedAutonomyError(reason, chinese, {
        zh: "AGENT Core 执行失败。",
        en: "AGENT Core execution failed.",
      }));
    } finally {
      startLock.current = false;
      setWorking(false);
    }
  };
  const sendRuntimeMessage = async (event: FormEvent) => {
    event.preventDefault();
    const text = runtimeMessage.trim();
    if (!text || working || !conversationId || !planRevisionId || thread?.state !== "executing") return;
    setWorking(true);
    setError(null);
    try {
      await submitRuntimeMessageToBoundAgentCore({ ...binding, text, threadId: thread.thread_id, planRevisionId });
      setRuntimeMessage(draft => draft.trim() === text ? "" : draft);
      setThread(await getBoundAgentCoreThread(binding));
    } catch (reason) {
      setError(localizedAutonomyError(reason, chinese, {
        zh: "AGENT Core 未能处理运行中消息。",
        en: "AGENT Core could not process the runtime message.",
      }));
    } finally {
      setWorking(false);
    }
  };
  const stateLabel = !thread
    ? (chinese ? "没有绑定任务" : "No bound mission")
    : thread.state === "awaiting_confirmation"
      ? (chinese ? "等待确认" : "Awaiting confirmation")
      : thread.state === "executing"
        ? (chinese ? "真实仿真执行中" : "Real simulation running")
        : thread.state === "holding"
          ? (chinese ? "已请求悬停" : "Hold requested")
          : thread.state === "landing"
            ? (chinese ? "安全降落中" : "Landing safely")
            : thread.state === "completed"
              ? (chinese ? "运行已完成" : "Run completed")
              : thread.state === "failed"
                ? (chinese ? "运行失败，请查看下方原因" : "Run failed; see details below")
                : chinese ? "正在准备任务" : "Preparing mission";
  const statusMessages = (thread?.messages ?? [])
    .filter((message) => message.kind === "status" || message.kind === "error")
    .slice(-8);
  const evidenceResult = executionEvidence?.result;
  const evidenceGates = evidenceResult ? Object.values(evidenceResult.gates) : [];
  const passedEvidenceGates = evidenceGates.filter(Boolean).length;
  const observationReviews = evidenceResult?.completion_assessment?.observations ?? [];
  const observationInput = evidenceResult?.observation_input_summary;
  const observationInputIncomplete = Boolean(observationInput
    && observationInput.supplied_capture_count < observationInput.capture_action_count);
  const inflightObservationUnconfirmed = observationInput?.issue_codes.includes("INFLIGHT_OBSERVATION_UNCONFIRMED") === true;
  const goalUnconfirmed = evidenceResult?.mission_outcome?.goal_status === "unconfirmed";
  const compactLabel = !thread && refreshError ? (chinese ? "正在重连" : "Reconnecting")
    : goalUnconfirmed ? (chinese ? "目标未确认" : "Goal unconfirmed")
    : thread?.state === "failed" ? (chinese ? "运行失败" : "Run failed")
    : thread?.state === "completed" ? (chinese ? "飞行已结束" : "Flight ended")
    : thread?.state === "holding" || thread?.state === "landing" ? stateLabel
    : working ? (chinese ? "正在启动" : "Starting")
    : thread?.state === "executing" ? (chinese ? "正在运行" : "Running")
    : accepted ? (chinese ? "正在核对状态" : "Checking status")
    : (chinese ? "开始仿真" : "Start simulation");
  if (compact) return <div className="autonomy-mission-start-controls">
    <button className="btn btn-primary" type="button" disabled={accepted || working || runtimeReady !== true || thread?.state !== "awaiting_confirmation" || !planRevisionId} onClick={() => void start()}><Play aria-hidden="true" />{compactLabel}</button>
    {thread?.state === "failed" || goalUnconfirmed ? <p role="alert">{goalUnconfirmed && evidenceResult?.mission_outcome?.execution_requirements_met
      ? (chinese ? "飞行执行已通过核验，但尚未确认任务目标。" : "Flight verified, but the mission goal remains unconfirmed.")
      : statusMessages.filter((message) => message.kind === "error").at(-1)?.content || (chinese ? "本次运行已结束，未取得成功完成的证据。请保留对话和运行日志以便排查。" : "This run ended without successful completion evidence. Keep the conversation and logs for diagnosis.")}</p> : null}
    {observationReviews.length > 0 && <details>
      <summary>{chinese ? "查看观察结果" : "View observations"}</summary>
      {observationReviews.map(review => <div key={review.record_sha256}>
        <p>{review.findings}</p>
        {review.limitations && <p>{review.limitations}</p>}
      </div>)}
    </details>}
    {thread?.state === "awaiting_confirmation" && !planRevisionId && <p role="alert">{chinese ? "当前计划缺少版本标识，请重新生成计划。" : "Missing plan revision. Generate a new plan."}</p>}
    {thread?.state === "awaiting_confirmation" && runtimeReady === null ? <small>{chinese ? "正在检查运行环境" : "Checking runtime"}</small> : null}
    {thread?.state === "awaiting_confirmation" && runtimeReady === false ? <small>{runtimeIssue === "RUNTIME_PROVISION_REQUIRED" ? (chinese ? "正在自动准备运行环境" : "Preparing the runtime automatically") : localizedAutonomyError(runtimeIssue, chinese, { zh: "运行环境尚未就绪", en: "Runtime not ready" })}</small> : null}
    {error || refreshError ? <p role="alert">{error || refreshError}</p> : null}
  </div>;
  return (
    <section className="agent-core-live-mission" aria-live="polite">
      <header>
        <span><Orbit aria-hidden="true" /></span>
        <div><small>ROS 2 · Gazebo · PX4 SITL</small><h2>{chinese ? "AGENT Core 真实仿真" : "AGENT Core real simulation"}</h2></div>
        <em data-state={thread?.state ?? "unbound"}>{stateLabel}</em>
      </header>
      <div className="agent-core-live-bindings">
        <span><Layers3 aria-hidden="true" /><small>{chinese ? "地图哈希" : "Map hash"}</small><strong>{workspace.mapPack.agentCoreContentSha256?.slice(0, 16) ?? "—"}</strong></span>
        <span><QuadcopterIcon aria-hidden="true" /><small>{chinese ? "无人机哈希" : "Aircraft hash"}</small><strong>{workspace.aircraft.agentCoreContentSha256?.slice(0, 16) ?? "—"}</strong></span>
        <span><Cpu aria-hidden="true" /><small>{chinese ? "模型" : "Model"}</small><strong>{planningModel.provider} · {planningModel.model}</strong></span>
      </div>
      {runtimeReady === false ? <p className="agent-core-live-warning"><ShieldCheck aria-hidden="true" />{runtimeIssue === "RUNTIME_PROVISION_REQUIRED" ? (chinese ? "正在自动准备运行环境，完成后即可开始仿真。" : "Preparing the runtime automatically. Simulation will be available when it finishes.") : localizedAutonomyError(runtimeIssue, chinese, { zh: "运行环境尚未就绪，请检查运行环境。", en: "The runtime is not ready. Check the runtime environment." })}</p> : null}
      {error || refreshError ? <p className="agent-core-live-error">{error || refreshError}</p> : null}
      {thread?.state === "awaiting_confirmation" ? (
        <div className="agent-core-live-confirmation">
          <p>{chinese ? "确认后才会启动真实的 Gazebo 与 PX4 SITL；规划合同、地图和无人机哈希在启动前会再次校验。" : "Gazebo and PX4 SITL start only after confirmation. The mission contract and exact asset hashes are revalidated before launch."}</p>
          <button className="btn btn-primary" type="button" disabled={working || runtimeReady !== true || !workspace.mission.planningRunId} onClick={() => void start()}><Airplay aria-hidden="true" />{working ? (chinese ? "正在启动" : "Starting") : (chinese ? "确认并开始仿真" : "Confirm and start simulation")}</button>
          {!workspace.mission.planningRunId ? <p role="alert">{chinese ? "当前计划缺少版本标识，请返回对话重新生成计划。" : "The plan revision is missing. Return to the conversation and generate a new plan."}</p> : null}
        </div>
      ) : null}
      {thread?.state === "executing" ? (
        <form className="agent-core-runtime-message" onSubmit={(event) => void sendRuntimeMessage(event)}>
          <label htmlFor="agent-core-runtime-message">{chinese ? "执行中指令" : "Runtime instruction"}</label>
          <div><input id="agent-core-runtime-message" value={runtimeMessage} maxLength={1_000} onChange={(event) => setRuntimeMessage(event.target.value)} placeholder={chinese ? "输入后无人机会先进入安全悬停，再解释并执行更改" : "The aircraft enters safe hold before interpreting and applying the change"} /><button className="btn btn-primary" type="submit" disabled={working || !runtimeMessage.trim()}>{chinese ? "发送" : "Send"}</button></div>
        </form>
      ) : null}
      {evidenceResult ? (
        <section className="agent-core-execution-evidence">
          <header>
            <div><small>{chinese ? "闭环验收证据" : "Closed-loop acceptance evidence"}</small><h3>{evidenceResult.status === "verified" ? (chinese ? "已验证" : "Verified") : evidenceResult.mission_outcome?.execution_requirements_met && evidenceResult.mission_outcome.goal_status === "unconfirmed" ? (chinese ? "目标未确认" : "Goal unconfirmed") : (chinese ? "未通过" : "Failed")}</h3></div>
            <strong>{passedEvidenceGates} / {evidenceGates.length} {chinese ? "项门禁通过" : "gates passed"}</strong>
          </header>
          <dl>
            <div><dt>{chinese ? "位姿样本" : "Pose samples"}</dt><dd>{evidenceResult.measurements.pose_sample_count.toLocaleString()}</dd></div>
            <div><dt>{chinese ? "ROS 观测" : "ROS observations"}</dt><dd>{evidenceResult.measurements.ros_observation_rows.toLocaleString()}</dd></div>
            <div><dt>{chinese ? "最小目标距离" : "Minimum goal distance"}</dt><dd>{evidenceResult.measurements.minimum_goal_distance_m === null ? "—" : `${evidenceResult.measurements.minimum_goal_distance_m.toFixed(3)} m`}</dd></div>
            <div><dt>{chinese ? "着陆状态" : "Landing state"}</dt><dd>{evidenceResult.measurements.landing_state ? localizedStructuredTerm(evidenceResult.measurements.landing_state, chinese) : "—"}</dd></div>
            <div><dt>{chinese ? "运行时改道" : "Runtime replans"}</dt><dd>{evidenceResult.runtime_interruption_count}</dd></div>
            <div><dt>{chinese ? "插件回执" : "Plugin receipts"}</dt><dd>{evidenceResult.plugin_hook_receipt_count}</dd></div>
          </dl>
          {observationReviews.length > 0 || observationInputIncomplete || inflightObservationUnconfirmed ? (
            <details open>
              <summary>{chinese ? "画面审阅" : "Image review"}</summary>
              {inflightObservationUnconfirmed ? <p>{chinese
                ? "飞行中的观察未能确认目标；已保留画面和判断记录。"
                : "The in-flight observation could not confirm the target. Images and review records were retained."}</p> : null}
              {observationInputIncomplete ? <p>{observationInput?.issue_codes.includes("COMPLETION_MODEL_IMAGE_INPUT_UNAVAILABLE")
                ? (chinese ? "当前模型未声明图像输入能力，拍摄画面尚未完成审阅。" : "The selected model does not declare image input support. Captured images have not been reviewed.")
                : (chinese ? "部分拍摄画面未能送入审阅，观察目标仍未确认。" : "Some captured images could not be supplied for review. The observation goal remains unconfirmed.")}</p> : null}
              {observationReviews.length > 0 ? (
              <ol>
                {observationReviews.map((observation) => (
                  <li key={`${observation.step_id}:${observation.record_sha256}`}>
                    <strong>{observation.status === "sufficient"
                      ? (chinese ? "画面证据充分" : "Sufficient visual evidence")
                      : observation.status === "insufficient"
                        ? (chinese ? "画面证据不足" : "Insufficient visual evidence")
                        : (chinese ? "仍不确定" : "Uncertain")}</strong>
                    <p>{observation.findings}</p>
                    {observation.limitations ? <p><strong>{chinese ? "尚不能确认：" : "Not established: "}</strong>{observation.limitations}</p> : null}
                  </li>
                ))}
              </ol>
              ) : null}
            </details>
          ) : null}
          <footer>
            <span>{chinese ? "任务合同" : "Contract"}<code>{evidenceResult.contract_id}</code></span>
            <span>{chinese ? "证据链头" : "Evidence chain head"}<code>{evidenceResult.workflow_evidence_chain_head}</code></span>
            <span>{chinese ? "结果哈希" : "Result hash"}<code>{evidenceResult.workflow_result_sha256}</code></span>
          </footer>
        </section>
      ) : null}
      {statusMessages.length ? <ol className="agent-core-runtime-events">{statusMessages.map((message) => <li key={message.message_id} data-kind={message.kind}><time>{new Date(message.created_at).toLocaleTimeString()}</time><span>{localizedAutonomyError(message.metadata?.issue === "TASK_GOAL_UNCONFIRMED" ? "TASK_GOAL_UNCONFIRMED" : message.content, chinese, message.kind === "error" ? { zh: "运行时发生错误，请查看错误码与证据记录。", en: "A runtime error occurred. Review the error code and evidence record." } : { zh: "运行状态已更新。", en: "Runtime status updated." })}</span></li>)}</ol> : null}
    </section>
  );
}

type LiveSource = AgentCoreLiveSource | {
  id: "observer";
  kind: "simulation";
  label: string;
  transport: "observer";
  mode: "simulation";
  ready: true;
} | {
  id: string;
  kind: "camera";
  label: string;
  transport: "media-device";
  mode: "hardware";
  ready: true;
};

function recordingMimeType() {
  return [
    "video/mp4;codecs=avc1",
    "video/mp4",
    "video/webm;codecs=vp9",
    "video/webm;codecs=vp8",
    "video/webm",
  ].find((value) => MediaRecorder.isTypeSupported(value)) ?? "";
}

async function blobBase64(blob: Blob) {
  return new Promise<string>((resolve, reject) => {
    const reader = new FileReader();
    reader.onerror = () => reject(reader.error ?? new Error("RECORDING_READ_FAILED"));
    reader.onload = () => resolve(String(reader.result).split(",", 2)[1] ?? "");
    reader.readAsDataURL(blob);
  });
}

async function persistLiveRecording(blob: Blob, fileName: string) {
  const core = (window as Window & {
    __TAURI__?: { core?: { invoke(command: string, args?: Record<string, unknown>): Promise<unknown> } };
  }).__TAURI__?.core;
  if (core) {
    const value = await core.invoke("save_live_recording", {
      request: { fileName, bodyBase64: await blobBase64(blob) },
    });
    return String((value as { path?: unknown })?.path ?? fileName);
  }
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = fileName;
  anchor.click();
  window.setTimeout(() => URL.revokeObjectURL(url), 2_000);
  return fileName;
}

export function AutonomyLive() {
  const location = useLocation();
  const autoplayedRequest = useRef<string | null>(null);
  const { chinese: interfaceChinese, workspace } = useAutonomyWorkspace();
  const chinese = workspace.mission.messages.length ? conversationUsesChinese(workspace) : interfaceChinese;
  const auth = useOptionalAuth();
  const edition = useEditionTheme().id;
  const conversationId = workspace.mission.conversationId;
  const binding = useMemo(() => ({
    edition,
    accountId: auth?.account?.id ?? null,
    conversationId: conversationId || "",
  }), [auth?.account?.id, conversationId, edition]);
  const [threadId, setThreadId] = useState("");
  const [coreSources, setCoreSources] = useState<AgentCoreLiveSource[]>([]);
  const [deviceSources, setDeviceSources] = useState<LiveSource[]>([]);
  const [sourceId, setSourceId] = useState("");
  const [playing, setPlaying] = useState(false);
  const [stream, setStream] = useState<MediaStream | null>(null);
  const [telemetry, setTelemetry] = useState<AgentCoreLiveTelemetry | null>(null);
  const [recording, setRecording] = useState(false);
  const [recordingStatus, setRecordingStatus] = useState("");
  const videoRef = useRef<HTMLVideoElement>(null);
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const recorderRef = useRef<MediaRecorder | null>(null);
  const recorderStreamRef = useRef<MediaStream | null>(null);
  const observerReady = hasObserver(coreSources);
  const sources = useMemo<LiveSource[]>(() => {
    const list: LiveSource[] = [...coreSources, ...deviceSources];
    if (threadId && (observerReady || (playing && sourceId === "observer"))) {
      list.unshift({ id: "observer", label: chinese ? "飞行视角" : "Flight view",
        kind: "simulation", mode: "simulation", ready: true, transport: "observer" });
    }
    return list;
  }, [chinese, coreSources, deviceSources, observerReady, playing, sourceId, threadId]);

  useEffect(() => {
    if (!conversationId) {
      setThreadId("");
      setCoreSources([]);
      return undefined;
    }
    let cancelled = false;
    const refresh = async () => {
      try {
        const thread = await getBoundAgentCoreThread(binding);
        if (!cancelled) {
          const boundId = thread?.thread_id ?? "";
          setThreadId(boundId);
          if (!boundId) setCoreSources([]);
        }
      } catch {
        if (!cancelled) {
          setThreadId("");
          setCoreSources([]);
        }
      }
    };
    void refresh();
    const timer = window.setInterval(() => void refresh(), 1_500);
    return () => {
      cancelled = true;
      window.clearInterval(timer);
    };
  }, [binding, conversationId]);

  useEffect(() => {
    let cancelled = false;
    const discover = async () => {
      const discovered: LiveSource[] = [];
      try {
        const devices = await navigator.mediaDevices?.enumerateDevices();
        (devices ?? []).filter((device) => device.kind === "videoinput").forEach((device, index) => {
          discovered.push({
            id: `device-${device.deviceId}`,
            label: device.label || `${chinese ? "摄像头" : "Camera"} ${index + 1}`,
            kind: "camera",
            transport: "media-device",
            mode: "hardware",
            ready: true,
          });
        });
      } catch {
        // Simulation and adapter-registered sources remain available without camera permission.
      }
      if (cancelled) return;
      setDeviceSources(discovered);
    };
    void discover();
    navigator.mediaDevices?.addEventListener?.("devicechange", discover);
    return () => {
      cancelled = true;
      navigator.mediaDevices?.removeEventListener?.("devicechange", discover);
    };
  }, [chinese]);

  useEffect(() => {
    if (!threadId) return undefined;
    let cancelled = false;
    const refresh = async () => {
      try {
        const catalog = await getAgentCoreLiveSources(threadId);
        if (!cancelled) setCoreSources(catalog.sources);
      } catch {
        if (!cancelled) setCoreSources([]);
      }
    };
    void refresh();
    const timer = window.setInterval(() => void refresh(), 900);
    return () => {
      cancelled = true;
      window.clearInterval(timer);
    };
  }, [threadId]);

  useEffect(() => {
    if (sources.some(source => source.id === sourceId)) return;
    setPlaying(false);
    setSourceId(sources.find(item => item.ready)?.id ?? sources[0]?.id ?? "");
  }, [sourceId, sources]);

  const stop = useCallback(() => {
    if (recorderRef.current?.state === "recording") recorderRef.current.stop();
    stream?.getTracks().forEach((track) => track.stop());
    setStream(null);
    setTelemetry(null);
    setPlaying(false);
  }, [stream]);

  useEffect(() => () => stream?.getTracks().forEach((track) => track.stop()), [stream]);
  useEffect(() => {
    if (videoRef.current) videoRef.current.srcObject = stream;
  }, [stream]);

  const selectedSource = sources.find((source) => source.id === sourceId) ?? null;
  // 自动播放仅限就绪的仿真位置或相机。用户选择其他来源或停止后保持选择。
  useEffect(() => {
    const query = new URLSearchParams(location.search);
    const requestKey = location.pathname + location.search;
    if (autoplayedRequest.current === requestKey) return;
    const requested = query.get("source");
    if (playing || (requested ? query.get("autoplay") !== "1" : query.has("autoplay"))) return;
    if ((!requested || requested === "observer") && observerReady) {
      autoplayedRequest.current = requestKey;
      setSourceId("observer");
      setPlaying(true);
      return;
    }
    const source = coreSources.find((item) => item.id === requested && item.ready && item.mode === "simulation" && item.transport === "agent-core-frame");
    if (source) { autoplayedRequest.current = requestKey; setSourceId(source.id); setPlaying(true); }
  }, [location.pathname, location.search, coreSources, observerReady, playing]);
  const play = async () => {
    if (!selectedSource) return;
    if (selectedSource.transport === "media-device") {
      try {
        const deviceId = selectedSource.id.slice("device-".length);
        const nextStream = await navigator.mediaDevices.getUserMedia({ video: { deviceId: { exact: deviceId } }, audio: false });
        setStream(nextStream);
      } catch {
        setPlaying(false);
        return;
      }
    }
    setPlaying(true);
  };

  useCameraFrame(threadId, playing && selectedSource?.transport === "agent-core-frame" ? selectedSource.id : null, canvasRef);

  useEffect(() => {
    if (!playing || selectedSource?.kind !== "gps") {
      setTelemetry(null);
      return undefined;
    }
    let cancelled = false;
    const refresh = async () => {
      try {
        const value = selectedSource.transport === "agent-core-telemetry" && threadId
          ? await getAgentCoreLiveTelemetry(threadId)
          : selectedSource.url
            ? await fetch(selectedSource.url, { cache: "no-store" }).then((response) => {
              if (!response.ok) throw new Error("GPS_SOURCE_UNAVAILABLE");
              return response.json() as Promise<AgentCoreLiveTelemetry>;
            })
            : null;
        if (!cancelled) setTelemetry(value);
      } catch {
        if (!cancelled) setTelemetry(null);
      }
    };
    void refresh();
    const timer = window.setInterval(() => void refresh(), 400);
    return () => {
      cancelled = true;
      window.clearInterval(timer);
    };
  }, [playing, selectedSource, threadId]);

  const geographicPosition = useMemo(() => {
    if (!telemetry) return null;
    if (telemetry.coordinate_frame === "wgs84" && typeof telemetry.latitude === "number" && typeof telemetry.longitude === "number") {
      return { latitude: telemetry.latitude, longitude: telemetry.longitude, altitudeM: telemetry.altitude_m ?? null };
    }
    const origin = workspace.mapPack.origin;
    if (typeof origin.latitude !== "number" || typeof origin.longitude !== "number") return null;
    const north = telemetry.north_m ?? 0;
    const east = telemetry.east_m ?? 0;
    const latitude = origin.latitude + north / 111_320;
    const longitude = origin.longitude + east / (111_320 * Math.max(0.01, Math.cos(origin.latitude * Math.PI / 180)));
    return { latitude, longitude, altitudeM: (origin.altitudeM ?? 0) + (telemetry.up_m ?? 0) };
  }, [telemetry, workspace.mapPack.origin]);

  const toggleRecording = async () => {
    if (recording) {
      recorderRef.current?.stop();
      return;
    }
    if (!playing || !selectedSource) return;
    let capture: MediaStream | null = null;
    let ownsCapture = false;
    if (selectedSource.transport === "media-device") capture = stream;
    if (selectedSource.transport === "agent-core-frame" || selectedSource.transport === "observer") {
      capture = canvasRef.current?.captureStream?.(selectedSource.transport === "observer" ? 30 : 15) ?? null;
      ownsCapture = Boolean(capture);
    }
    if (!capture && videoRef.current) {
      capture = (videoRef.current as HTMLVideoElement & { captureStream?: () => MediaStream }).captureStream?.() ?? null;
    }
    if (!capture && selectedSource.transport !== "observer" && navigator.mediaDevices?.getDisplayMedia) {
      capture = await navigator.mediaDevices.getDisplayMedia({ video: true, audio: false });
      ownsCapture = true;
    }
    if (!capture) {
      setRecordingStatus(chinese ? "当前画面无法录制" : "This source cannot be recorded");
      return;
    }
    const mimeType = recordingMimeType();
    const chunks: Blob[] = [];
    const recorder = new MediaRecorder(capture, mimeType ? { mimeType } : undefined);
    recorderRef.current = recorder;
    recorderStreamRef.current = ownsCapture ? capture : null;
    recorder.ondataavailable = (event) => { if (event.data.size) chunks.push(event.data); };
    recorder.onerror = () => setRecordingStatus(chinese ? "录制失败" : "Recording failed");
    recorder.onstop = async () => {
      setRecording(false);
      recorderStreamRef.current?.getTracks().forEach((track) => track.stop());
      recorderStreamRef.current = null;
      const type = recorder.mimeType || mimeType || "video/webm";
      const blob = new Blob(chunks, { type });
      if (!blob.size) return;
      const extension = type.includes("mp4") ? "mp4" : "webm";
      const fileName = `DroneDream-${new Date().toISOString().replace(/[:.]/gu, "-")}.${extension}`;
      try {
        const saved = await persistLiveRecording(blob, fileName);
        setRecordingStatus(`${chinese ? "已保存" : "Saved"}: ${saved}`);
      } catch {
        setRecordingStatus(chinese ? "保存录像失败" : "Unable to save recording");
      }
    };
    recorder.start(1_000);
    setRecordingStatus("");
    setRecording(true);
  };

  useEffect(() => () => recorderStreamRef.current?.getTracks().forEach((track) => track.stop()), []);

  return (
    <section className="autonomy-live-viewer">
      <h1 className="sr-only">{chinese ? "实时画面" : "Live"}</h1>
      <div className="autonomy-live-player">
        <div className="autonomy-live-screen" data-playing={playing}>
          {playing && selectedSource?.transport === "observer" && <FlightView key={threadId}
            threadId={threadId} workspace={workspace} sources={coreSources.filter(item => item.mode === "simulation")}
            chinese={chinese} follow canvasRef={canvasRef} recording={recording} ended={!observerReady} />}
          {playing && selectedSource?.transport === "agent-core-frame" ? <canvas ref={canvasRef} aria-label={selectedSource.label} /> : null}
          {playing && selectedSource?.kind === "gps" ? (
            <div className="autonomy-live-map" data-ready={Boolean(telemetry)}>
              <div className="autonomy-live-map-grid" />
              {telemetry ? <MapPin className="autonomy-live-map-marker" aria-hidden="true" /> : null}
              <div className="autonomy-live-coordinates">
                {geographicPosition
                  ? <><strong>{geographicPosition.latitude.toFixed(6)}, {geographicPosition.longitude.toFixed(6)}</strong><span>{geographicPosition.altitudeM?.toFixed(1) ?? "—"} m</span></>
                  : telemetry
                    ? <><strong>E {(telemetry.east_m ?? 0).toFixed(1)} · N {(telemetry.north_m ?? 0).toFixed(1)}</strong><span>{(telemetry.up_m ?? 0).toFixed(1)} m</span></>
                    : <span>{chinese ? "等待定位" : "Waiting for position"}</span>}
              </div>
            </div>
          ) : null}
          {playing && selectedSource?.transport === "video" && selectedSource.url ? <video ref={videoRef} src={selectedSource.url} autoPlay playsInline muted controls={false} /> : null}
          {playing && selectedSource?.transport === "image" && selectedSource.url ? <img src={selectedSource.url} alt={selectedSource.label} /> : null}
          {playing && selectedSource?.transport === "media-device" ? <video ref={videoRef} autoPlay playsInline muted /> : null}
          {!playing ? <div className="autonomy-live-off"><VideoOff aria-hidden="true" /><span>{chinese ? "无画面" : "No signal"}</span></div> : null}
        </div>
        <div className="autonomy-live-controls">
          <button className="autonomy-live-play" type="button" onClick={() => playing ? stop() : void play()} disabled={!playing && !selectedSource?.ready} aria-label={playing ? (chinese ? "停止" : "Stop") : (chinese ? "播放" : "Play")}>
            {playing ? <Square aria-hidden="true" /> : <Play aria-hidden="true" />}
          </button>
          <button className="autonomy-live-record" type="button" onClick={() => void toggleRecording()} disabled={!playing} data-recording={recording} aria-label={recording ? (chinese ? "停止录制" : "Stop recording") : (chinese ? "开始录制" : "Record")}>
            {recording ? <Square aria-hidden="true" /> : <span className="autonomy-live-record-dot" aria-hidden="true" />}
          </button>
          <select
            value={sourceId}
            disabled={sources.length <= 1}
            aria-label={chinese ? "画面来源" : "Video source"}
            onChange={(event) => {
              autoplayedRequest.current = location.pathname + location.search;
              stop();
              setSourceId(event.target.value);
            }}
          >
            {!sources.length ? <option value="">{chinese ? "无可用画面" : "No source"}</option> : null}
            {sources.map((source) => <option key={source.id} value={source.id}>{source.label}</option>)}
          </select>
        </div>
      </div>
      {recordingStatus ? <p className="autonomy-live-recording-status" aria-live="polite">{recordingStatus}</p> : null}
    </section>
  );
}
