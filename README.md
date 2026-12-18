<p align="center">
  <img src="shared/brand/icons/universal-lockup.png" alt="DroneDream" width="560" />
</p>

## Introduction

DroneDream is a unified workspace for natural-language drone missions and PX4 parameter tuning. Its five software editions share one product source while providing the maps, aircraft, Runtime, simulation, evidence, and operational capabilities appropriate to each environment.

## News

- **Dec 18, 2026** — All five Windows editions now use the updated simulation Runtime.
- **Dec 17, 2026** — You can switch between Follow, Perception, Orbit, and Top views during a simulated flight.
- **Dec 17, 2026** — The flight engine is now open source alongside the desktop apps and Runtime.
- **Nov 13, 2026** — Runtime upgrades now preserve experiment data and workspace files.
- **Oct 12, 2026** — The Flight Agent now asks for missing mission details in plain language.
- **Sep 28, 2026** — The mission planner now shows which aircraft and maps work together.
- **Aug 26, 2026** — Universal, SIM, LAB, FIELD, and AGENT became available from one download page.
- **Jul 12, 2026** — The Windows closed beta introduced a setup wizard for the simulation Runtime.
- **May 2026** — Our project for UIUC’s ECE498BH course, *LLM Reasoning for Engineering*, compared PX4 tuning methods across nine simulated scenarios.

<a href="https://getdronedream.com/" title="Visit the DroneDream website"><img src="shared/brand/icons/website-favicon-64.png" alt="DroneDream website" width="32" height="32" /></a>

## Flight Agent

The Flight Agent interprets a natural-language command, builds the task, and lets the LLM select one to four route-planning algorithms that are actually available for the current map, aircraft, geometry, risk, and time budget. Dijkstra, A*, Weighted A*, Bidirectional Dijkstra, 3D A*, and 3D Theta* produce candidates; deterministic clearance, collision, trajectory, and execution gates retain final veto authority before mandatory PX4 and Gazebo simulation or flight.

<p align="center">
  <img src="shared/brand/readme/flight-agent.png" alt="DroneDream Flight Agent framework" width="100%" />
</p>

## Parameter Tuning

Parameter Tuning turns an objective and bounded PX4 parameter space into an evidence-driven search. The LLM Harness selects eligible optimizer tools, each candidate runs through PX4 and Gazebo, telemetry is scored against tracking, speed, smoothness, and robustness objectives, and the resulting evidence updates the search until a profile satisfies the validation contract.

<p align="center">
  <img src="shared/brand/readme/parameter-tuning.png" alt="DroneDream Parameter Tuning framework" width="100%" />
</p>
