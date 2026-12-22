import type { BrandEditionId } from "../../brand/tokens";
import type { InterfaceLocale } from "../../i18n/I18nProvider";

export type AssistantTaskType =
  | "control_tuning"
  | "mission_autonomy"
  | "asset_import_qualification"
  | "simulation_experiment"
  | "cross_edition_workflow"
  | "hardware_validation"
  | "calibration"
  | "sim_to_real"
  | "real_to_sim"
  | "field_task";

export interface AssistantTaskOption {
  id: AssistantTaskType;
  label: string;
  description: string;
}

const TASKS_BY_EDITION: Readonly<Record<BrandEditionId, readonly AssistantTaskType[]>> = {
  universal: ["control_tuning", "mission_autonomy"],
  sim: ["control_tuning"],
  lab: ["control_tuning", "mission_autonomy"],
  field: ["control_tuning", "mission_autonomy"],
  autonomy: ["mission_autonomy"],
};

const EN: Record<AssistantTaskType, Omit<AssistantTaskOption, "id">> = {
  control_tuning: { label: "Parameter Optimization", description: "Tune PX4 parameters against bounded evidence." },
  mission_autonomy: { label: "Agent Mission", description: "Plan, simulate, monitor, and safely replan a route." },
  asset_import_qualification: { label: "Asset import & qualification", description: "Normalize an external map, world, or aircraft package and plan its ROS 2, Gazebo, and PX4 qualification." },
  simulation_experiment: { label: "Simulation study", description: "Build a repeatable PX4 and Gazebo experiment." },
  cross_edition_workflow: { label: "Cross-edition workflow", description: "Connect SIM, LAB, and FIELD with qualification gates." },
  hardware_validation: { label: "Hardware validation", description: "Prepare a bounded bench or captured-vehicle validation." },
  calibration: { label: "Calibration", description: "Diagnose mismatch and prepare a traceable calibration flow." },
  sim_to_real: { label: "Sim-to-Real", description: "Qualify a simulation result for hardware handoff." },
  real_to_sim: { label: "Real-to-Sim", description: "Use captured evidence to update the simulation model." },
  field_task: { label: "Field task", description: "Prepare a reviewed task plan with abort and rollback limits." },
};

const ZH: Record<AssistantTaskType, Omit<AssistantTaskOption, "id">> = {
  control_tuning: { label: "参数优化", description: "依据受约束证据调优 PX4 参数。" },
  mission_autonomy: { label: "智能体任务", description: "规划、仿真、监控并安全地实时重规划航线。" },
  asset_import_qualification: { label: "资产导入与资格认证", description: "规范化外部地图、世界或无人机资产，并规划 ROS 2、Gazebo 与 PX4 资格认证。" },
  simulation_experiment: { label: "仿真实验", description: "创建可复现的 PX4 与 Gazebo 实验。" },
  cross_edition_workflow: { label: "跨版本工作流", description: "通过资格门连接 SIM、LAB 与 FIELD。" },
  hardware_validation: { label: "真机验证", description: "准备受约束的台架或实测数据验证流程。" },
  calibration: { label: "标定校准", description: "诊断偏差并建立可追溯校准流程。" },
  sim_to_real: { label: "仿真到真机", description: "将仿真结果经过资格验证后移交真机。" },
  real_to_sim: { label: "真机到仿真", description: "用采集证据更新仿真模型。" },
  field_task: { label: "现场任务", description: "准备包含中止与回滚边界的现场计划。" },
};

export function assistantTaskOptions(
  edition: BrandEditionId,
  locale: InterfaceLocale,
): AssistantTaskOption[] {
  const copy = locale === "zh-CN" ? ZH : EN;
  return TASKS_BY_EDITION[edition].map((id) => ({ id, ...copy[id] }));
}

export function assistantTaskIsAllowed(
  edition: BrandEditionId,
  taskType: AssistantTaskType,
): boolean {
  return TASKS_BY_EDITION[edition].includes(taskType);
}

const AUTONOMY_HANDOFF_KEY = "dronedream.tuning-chat.autonomy-handoff.v1";

export function storeAutonomyHandoff(intent: string): void {
  sessionStorage.setItem(AUTONOMY_HANDOFF_KEY, intent.trim().slice(0, 2_000));
}

export function consumeAutonomyHandoff(): string | null {
  const intent = sessionStorage.getItem(AUTONOMY_HANDOFF_KEY)?.trim() ?? "";
  sessionStorage.removeItem(AUTONOMY_HANDOFF_KEY);
  return intent || null;
}

export function loadAutonomyHandoff(): string | null {
  const intent = sessionStorage.getItem(AUTONOMY_HANDOFF_KEY)?.trim() ?? "";
  return intent || null;
}

// Only the objective crosses from Free Flight. Game gains, flight records
// and unreviewed free text stay out of PX4 experiments.
const flightObjectives = {
  balanced: ["平衡航时、能耗和稳定性", "balance flight time, energy use and stability"],
  turn: ["减少转弯时的加速度突变", "reduce jerk in turns"],
  speed: ["缩短航程用时并保持净空", "reduce travel time while preserving clearance"],
  smooth: ["减少飞行抖动", "reduce jerk in flight"],
  hover: ["减少悬停漂移", "reduce hover drift"],
  landing: ["减小接地速度", "reduce touchdown speed"],
  energy: ["降低单位航程能耗", "reduce energy use per metre"],
  braking: ["平滑制动且不增加停车距离", "smooth braking without increasing stopping distance"],
} as const;

export function flightExperiment(objective: unknown, edition: BrandEditionId, chinese: boolean) {
  if ((edition !== "sim" && edition !== "universal")
    || typeof objective !== "string" || !Object.hasOwn(flightObjectives, objective)) return "";
  const [zh, en] = flightObjectives[objective as keyof typeof flightObjectives];
  return chinese
    ? `请起草 PX4 和 Gazebo 仿真调优实验，目标是${zh}。对比默认参数，保留安全限制，并用独立航线验证。仅使用仿真。`
    : `Draft a simulation-only PX4 and Gazebo experiment to ${en}. Compare against default gains, retain safety limits and validate on a separate route.`;
}

export const assistantTaskTypesByEdition = TASKS_BY_EDITION;
