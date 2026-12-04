import { afterEach, describe, expect, it, vi } from "vitest";
import { apiClient } from "../../api/client";
import * as corePlanning from "./corePlanning";
import { defaultAutonomyWorkspace } from "./workspaceStore";
import { autonomyHarnessRequest, localAutonomyHarnessInspection } from "./missionHarness";

import {
  autonomyExecutionAuthority,
  requiresAgentCoreRuntime,
  planAutonomyMission,
} from "./autonomyPlanning";

afterEach(() => vi.restoreAllMocks());

describe("AGENT planning and execution authority", () => {
  it.each(["universal", "sim", "lab", "field", "autonomy"] as const)(
    "%s preserves Core failures without calling a second compiler", async (edition) => {
      const workspace = defaultAutonomyWorkspace();
      const inspection = await localAutonomyHarnessInspection(
        autonomyHarnessRequest(edition, workspace, "看看礼堂再回来"),
      );
      vi.spyOn(corePlanning, "inspectAgentCoreAssetBindings").mockResolvedValue(inspection);
      const core = vi.spyOn(corePlanning, "planWithAgentCore")
        .mockRejectedValue(new Error("Core unavailable"));
      const workflow = vi.spyOn(apiClient, "compileTaskWorkflow");
      const compiler = vi.spyOn(apiClient, "compileAutonomyMission");
      await expect(planAutonomyMission({
        edition, workspace, intent: "看看礼堂再回来",
        instruction: "看看礼堂再回来", conversationId: "test-conversation", turnId: "test-turn",
        chinese: true, accountId: null, publicDemo: false, requestPurpose: "initial_plan",
        selectedModel: { accessMode: "platform", provider: "openai", model: "test-model" },
      })).rejects.toThrow("Core unavailable");
      expect(core).toHaveBeenCalledOnce();
      expect(workflow).not.toHaveBeenCalled();
      expect(compiler).not.toHaveBeenCalled();
    },
  );

  it("requires the private Core for every installed edition and keeps public demos local", () => {
    for (const edition of ["universal", "sim", "lab", "field", "autonomy"] as const) {
      expect(requiresAgentCoreRuntime(edition, false)).toBe(true);
      expect(requiresAgentCoreRuntime(edition, true)).toBe(false);
    }
  });

  it("does not allow AGENT contracts to fall back to the public runtime", () => {
    expect(autonomyExecutionAuthority("autonomy", "agent-core")).toBe("agent-core");
    expect(autonomyExecutionAuthority("autonomy", "backend")).toBe("blocked");
    expect(autonomyExecutionAuthority("autonomy", "local-preview")).toBe("blocked");
    expect(autonomyExecutionAuthority("autonomy", null)).toBe("blocked");
  });

  it("keeps the shared public runtime available to the other editions", () => {
    expect(autonomyExecutionAuthority("sim", "backend")).toBe("public-runtime");
    expect(autonomyExecutionAuthority("lab", "local-preview")).toBe("public-runtime");
    expect(autonomyExecutionAuthority("field", null)).toBe("public-runtime");
  });
});
