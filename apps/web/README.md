# DroneDream Frontend

The [workbench](src/main.tsx) and [public website](src/site/main.tsx) have separate
Vite entries. The browser console and the desktop WebView share the workbench.
[Routes](src/router.tsx) select the edition and load each page on demand.

## Application routes

- `/` opens the edition landing page in a browser. The desktop router first
  selects `/desktop/setup`, which handles prerequisites and Runtime readiness.
- `/assistant` opens the experiment assistant or redirects to `/autonomy` for AGENT.
- `/autonomy` and `/autonomy/conversations/:conversationId` host the
  [mission page](src/pages/AutonomyPlatform.tsx). Follow `submitMission` into
  [planning and confirmation](src/features/autonomy/corePlanning.ts) and
  [Core requests](src/features/autonomy/agentCore.ts). The `live` child shows
  execution. Aircraft, maps and plugins are sibling routes under `/autonomy`.
- `/dashboard`, `/jobs/new` and `/jobs/:jobId` cover experiment overview,
  [setup](src/pages/NewJob.tsx), progress and results. Use `/trials/:trialId`
  for a single run, or `/history` and `/compare` for previous results.
- `/lab` and `/field` load [lab](src/lab/) and [field](src/field/) workspaces
  in editions that include them.

Browser builds use history routing. The desktop uses hash routing for bundled
files. Retired batch pages redirect to `/dashboard`.

## Source layout

- `src/pages/` — route-level product pages.
- `src/features/experiment/` — wizard capabilities, draft persistence,
  parameter catalog, trial planning, and optimizer labels.
- `src/components/` — shared UI, trajectory replay/editor, Gazebo view, and the
  3D drone launch scene.
- `src/desktop/` — typed Tauri bridge, prerequisites, readiness, and access
  gating.
- `src/site/` and `site.html` — independent public download/marketing website.
- `src/i18n/` — full-page English/Simplified Chinese copy. Mixed-language
  controls are treated as defects.
- `src/api/` and `src/types/` — strict API envelope client and schema mirrors.

The 3D scene uses adaptive frame-rate and internal-resolution control. It keeps
the visual design while pausing when out of view and lowering render cost on
slower devices. Reduced-motion preferences disable nonessential animation.

## Local setup

```bash
npm ci
npm run dev          # application: http://localhost:5173
npm run site:dev     # public site (see package.json for the selected port)
```

## Quality checks

```bash
npm run typecheck
npm run lint
npm run build
npm run site:build
npm test
npm run test:watch
```

The Vitest/React Testing Library suite covers the wizard and draft contract,
desktop/runtime access, bilingual copy, API envelopes, route redirects,
trajectory editing/replay, 3D performance control, job/trial/history views, and
the public site. JSDOM tests do not replace clean-browser, clean-Windows, or
real PX4/Gazebo acceptance tests.
