<p align="center">
  <img src="shared/brand/icons/universal-lockup.png" alt="DroneDream" width="560" />
</p>

## Introduction

DroneDream is a unified workspace for natural-language drone missions and PX4 parameter tuning. Its five software editions share one product source while providing the maps, aircraft, Runtime, simulation, evidence, and operational capabilities appropriate to each environment.

## Updates

- **Dec 18, 2026** — Updated the shared Runtime for all five editions.
- **Dec 17, 2026** — Added four flight views. Give Orbit a spin!
- **Dec 17, 2026** — Open-sourced the flight engine.
- **Nov 13, 2026** — Runtime upgrades now keep your experiments and files.
- **Oct 12, 2026** — Added follow-up questions for unclear missions.
- **Sep 28, 2026** — Added filters for compatible maps and aircraft.
- **Aug 26, 2026** — Put all five editions on one download page.
- **Jul 12, 2026** — Added the Runtime setup wizard for Windows.
- **May 2026** — Tested PX4 tuning across nine scenarios for UIUC’s ECE498BH course.

<a href="https://getdronedream.com/" title="Visit the DroneDream website"><img src="shared/brand/icons/website-favicon-64.png" alt="" width="32" height="32" align="middle" />&nbsp; Click to visit our website!</a>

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
