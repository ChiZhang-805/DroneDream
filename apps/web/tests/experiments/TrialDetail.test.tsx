import { describe, expect, it, vi, beforeEach } from "vitest";
import { act, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";

import { TrialDetail } from "../../src/pages/TrialDetail";
import { apiClient } from "../../src/api/client";
import type { Artifact, Trial } from "../../src/types/api";

function makeTrial(overrides: Partial<Trial> = {}): Trial {
  return {
    id: "trial_rc_1",
    job_id: "job_rc_1",
    candidate_id: "cand_rc_1",
    seed: 7,
    scenario_type: "nominal",
    status: "COMPLETED",
    score: 0.42,
    pass_flag: true,
    candidate_label: "opt_v1",
    candidate_source_type: "optimizer",
    candidate_is_baseline: false,
    candidate_is_best: true,
    candidate_generation_index: 1,
    attempt_count: 1,
    worker_id: "worker-1",
    simulator_backend: "real_cli",
    failure_code: null,
    failure_reason: null,
    log_excerpt: null,
    metrics: {
      rmse: 0.3,
      max_error: 0.9,
      overshoot_count: 1,
      completion_time: 32.5,
      crash_flag: false,
      timeout_flag: false,
      score: 0.42,
      final_error: 0.1,
      pass_flag: true,
      instability_flag: false,
    },
    queued_at: "2026-04-22T09:00:00Z",
    started_at: "2026-04-22T09:00:05Z",
    finished_at: "2026-04-22T09:00:40Z",
    ...overrides,
  };
}

function renderTrial(trialId: string) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  const result = render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={[`/trials/${trialId}`]}>
        <Routes>
          <Route path="/trials/:trialId" element={<TrialDetail />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
  return { ...result, client };
}

beforeEach(() => {
  vi.restoreAllMocks();
});

describe("TrialDetail artifacts — Phase 8 polish", () => {
  it("reconciles trial artifacts when an observed active trial becomes terminal", async () => {
    const running = makeTrial({
      status: "RUNNING",
      metrics: null,
      finished_at: null,
    });
    const completed = makeTrial();
    const finalArtifact: Artifact = {
      id: "art_final_telemetry",
      owner_type: "trial",
      owner_id: completed.id,
      artifact_type: "telemetry_json",
      display_name: "Final telemetry",
      storage_path: "/workspace/final-telemetry.json",
      mime_type: "application/json",
      file_size_bytes: 1024,
      created_at: "2026-04-22T09:00:40Z",
    };
    vi.spyOn(apiClient, "getTrial")
      .mockResolvedValueOnce(running)
      .mockResolvedValue(completed);
    const artifactsSpy = vi.spyOn(apiClient, "listJobArtifacts")
      .mockResolvedValueOnce([])
      .mockResolvedValue([finalArtifact]);

    const { client } = renderTrial(running.id);
    expect(await screen.findByText("Running")).toBeInTheDocument();
    await waitFor(() => expect(artifactsSpy).toHaveBeenCalledTimes(1));

    await act(async () => {
      await client.refetchQueries({ queryKey: ["trial", running.id], exact: true });
    });

    expect(await screen.findByText("Final telemetry")).toBeInTheDocument();
    expect(artifactsSpy).toHaveBeenCalledTimes(2);
    expect(screen.getByText("Completed")).toBeInTheDocument();
  });

  it("shows real_cli trial-level artifacts filtered by owner_type+owner_id", async () => {
    const trial = makeTrial();
    const artifacts: Artifact[] = [
      {
        id: "art_trial_traj",
        owner_type: "trial",
        owner_id: trial.id,
        artifact_type: "trajectory_plot",
        display_name: "Trajectory plot",
        storage_path:
          "/home/ubuntu/repos/DroneDream/.artifacts/trial_rc_1/trajectory.png",
        mime_type: "image/png",
        file_size_bytes: 1234,
        created_at: "2026-04-22T09:00:40Z",
      },
      {
        id: "art_trial_telem",
        owner_type: "trial",
        owner_id: trial.id,
        artifact_type: "telemetry_json",
        display_name: "Telemetry",
        storage_path:
          "/home/ubuntu/repos/DroneDream/.artifacts/trial_rc_1/telemetry.json",
        mime_type: "application/json",
        file_size_bytes: 5678,
        created_at: "2026-04-22T09:00:40Z",
      },
      {
        id: "art_other_trial",
        owner_type: "trial",
        owner_id: "trial_other_2",
        artifact_type: "trajectory_plot",
        display_name: "Other trial's trajectory plot",
        storage_path:
          "/home/ubuntu/repos/DroneDream/.artifacts/trial_other_2/trajectory.png",
        mime_type: "image/png",
        file_size_bytes: 2222,
        created_at: "2026-04-22T09:01:00Z",
      },
      {
        id: "art_job_report",
        owner_type: "job",
        owner_id: trial.job_id,
        artifact_type: "pdf_report",
        display_name: "Job report",
        storage_path: "mock://reports/job_rc_1.pdf",
        mime_type: "application/pdf",
        file_size_bytes: 10_000,
        created_at: "2026-04-22T09:01:10Z",
      },
    ];

    vi.spyOn(apiClient, "getTrial").mockResolvedValue(trial);
    vi.spyOn(apiClient, "listJobArtifacts").mockResolvedValue(artifacts);
    vi.spyOn(apiClient, "fetchArtifactJson").mockResolvedValue({
      samples: [
        { t: 0, x: 0, y: 0, z: 3 },
        { t: 1, x: 1, y: 1, z: 3 },
      ],
    });

    renderTrial(trial.id);

    await waitFor(() =>
      expect(screen.getByText("Trajectory plot")).toBeInTheDocument(),
    );
    // Trial-level artifacts for this trial are shown.
    expect(screen.getByText("Telemetry")).toBeInTheDocument();
    // Trial artifacts for other trials are NOT shown here.
    expect(
      screen.queryByText("Other trial's trajectory plot"),
    ).not.toBeInTheDocument();
    // Job-level artifacts are still surfaced under a separate heading.
    expect(screen.getByText("Job report")).toBeInTheDocument();
    expect(screen.getByText("trajectory.png")).toBeInTheDocument();
    expect(screen.getAllByRole("button", { name: /copy path/i }).length).toBeGreaterThan(0);
    // Section headings reflect the new split.
    expect(screen.getByText(/Trial artifacts \(2\)/)).toBeInTheDocument();
    expect(screen.getByText(/Job artifacts \(1\)/)).toBeInTheDocument();
    // Stale "mock-only" wording must be gone for real_cli trials.
    expect(screen.queryByText(/mock-only/i)).not.toBeInTheDocument();
    expect(screen.getByText("Trajectory replay")).toBeInTheDocument();
  });

  it("keeps the mock-simulator note on trials with no real_cli artifacts", async () => {
    const trial = makeTrial({ simulator_backend: "mock" });
    const artifacts: Artifact[] = [
      {
        id: "art_job_only",
        owner_type: "job",
        owner_id: trial.job_id,
        artifact_type: "pdf_report",
        display_name: "Job report",
        storage_path: "mock://reports/job_rc_1.pdf",
        mime_type: "application/pdf",
        file_size_bytes: 10_000,
        created_at: "2026-04-22T09:01:10Z",
      },
    ];

    vi.spyOn(apiClient, "getTrial").mockResolvedValue(trial);
    vi.spyOn(apiClient, "listJobArtifacts").mockResolvedValue(artifacts);
    vi.spyOn(apiClient, "fetchArtifactJson").mockResolvedValue({
      samples: [{ t: 0, x: 0, y: 0, z: 2 }],
    });

    renderTrial(trial.id);

    await waitFor(() =>
      expect(
        screen.getByText(
          /The mock simulator does not produce per-trial artifact files/i,
        ),
      ).toBeInTheDocument(),
    );
    expect(screen.getByText("Job report")).toBeInTheDocument();
  });

  it("shows replay empty state when telemetry/trajectory artifacts are missing", async () => {
    const trial = makeTrial({ simulator_backend: "real_cli" });
    vi.spyOn(apiClient, "getTrial").mockResolvedValue(trial);
    vi.spyOn(apiClient, "listJobArtifacts").mockResolvedValue([]);

    renderTrial(trial.id);

    await waitFor(() =>
      expect(screen.getByText("Trajectory replay")).toBeInTheDocument(),
    );
    expect(screen.getByText("Replay unavailable")).toBeInTheDocument();
  });

  it("reports an artifact API failure instead of presenting it as an empty run", async () => {
    const trial = makeTrial({ simulator_backend: "real_cli" });
    vi.spyOn(apiClient, "getTrial").mockResolvedValue(trial);
    vi.spyOn(apiClient, "listJobArtifacts").mockRejectedValue(
      new Error("artifact service unavailable"),
    );

    renderTrial(trial.id);

    await waitFor(() =>
      expect(
        screen.getAllByText("Unable to load artifacts").length,
      ).toBeGreaterThanOrEqual(2),
    );
    expect(screen.queryByText("Replay unavailable")).not.toBeInTheDocument();
    expect(screen.queryByText("No artifacts yet")).not.toBeInTheDocument();
  });
});
