<p align="center">
  <img src="shared/brand/icons/universal-lockup.png" alt="DroneDream" width="560" />
</p>

## Introduction

DroneDream is a unified workspace for natural-language drone missions and PX4 parameter tuning. Its five software editions share one product source while providing the maps, aircraft, Runtime, simulation, evidence, and operational capabilities appropriate to each environment.

## Flight Agent

The Flight Agent interprets a natural-language command, builds the task, and lets the LLM select one to four route-planning algorithms that are actually available for the current map, aircraft, geometry, risk, and time budget. Dijkstra, A*, Weighted A*, Bidirectional Dijkstra, 3D A*, and 3D Theta* produce candidates; deterministic clearance, collision, trajectory, and execution gates retain final veto authority before mandatory PX4 and Gazebo simulation or flight. [Explore the six Helsinki maps.](docs/product/map-import.md#available-maps)

<p align="center">
  <img src="shared/brand/readme/flight-agent.png" alt="DroneDream Flight Agent framework" width="100%" />
</p>

## Parameter Tuning

Parameter Tuning turns an objective and bounded PX4 parameter space into an evidence-driven search. The LLM Harness selects eligible optimizer tools, each candidate runs through PX4 and Gazebo, telemetry is scored against tracking, speed, smoothness, and robustness objectives, and the resulting evidence updates the search until a profile satisfies the validation contract.

<p align="center">
  <img src="shared/brand/readme/parameter-tuning.png" alt="DroneDream Parameter Tuning framework" width="100%" />
</p>

## Source map

| Feature | Entry points |
| --- | --- |
| Workbench | [React entry](apps/web/src/main.tsx) → [routes](apps/web/src/router.tsx) → [pages and feature modules](apps/web/README.md) |
| Mission | [Task page](apps/web/src/pages/AutonomyPlatform.tsx) → [plan and confirm](apps/web/src/features/autonomy/corePlanning.ts) → [Core client](apps/web/src/features/autonomy/agentCore.ts) → [Tauri bridge](apps/desktop/src/src/agent_core.rs). Follow the request into [Core](core/README.md) and the [mission service](core/src/dronedream_agent_app/mission_service.py). |
| Autonomous flight | [Planning](core/src/dronedream_agent_core/orchestrator.py) → [execution](core/src/dronedream_agent_core/execution.py) → [PX4 checkpoints](core/scripts/checkpoints.py) · [perception](core/scripts/perception.py) · [ROS 2](core/ros_ws/) |
| Models | [Training](core/training/) · [native sensors](core/native/) · [model contracts](core/schemas/) · [tests](core/tests/) |
| Tuning | [Experiment page](apps/web/src/pages/NewJob.tsx) → [experiment options](apps/web/src/features/experiment/) → [API](server/api/app/main.py) → [jobs](server/api/app/routers/jobs.py) → [worker](server/worker/drone_dream_worker/main.py) |
| Assets | [Aircraft](tools/aircraft/) · [city maps](tools/maps/) · [photo reconstruction](tools/photos/) · [Haining campus](tools/haining/) · [simulation tools](tools/simulators/) |
| Desktop | [Executable](apps/desktop/src/src/main.rs) → [command registration](apps/desktop/src/src/lib.rs) · [Runtime manager](apps/desktop/src/src/runtime_installer.rs) · [Runtime image](runtime/installer/README.md) · [edition profiles](release/desktop/config/editions/) · [names, colors and icons](shared/brand/README.md) |
| Website | [Page entry](apps/web/src/site/main.tsx) → [site app](apps/web/src/site/SiteApp.tsx) · [build and distribution](apps/website/README.md) |

See the [development guide](docs/development/development.md) for setup. From the repository root, use
`bash tools/dev.sh frontend`, `bash tools/dev.sh backend` or `bash tools/dev.sh worker`.
Run `bash tools/check.sh all` for the product checks or `bash tools/check.sh repository` for the source check alone.
