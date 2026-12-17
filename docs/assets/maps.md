# Map resource catalog

The current built-in catalog contains six Helsinki maps. Its single data source
is `src/dronedream_agent_app/maps.json`, included in the Python package;
`assets/maps.py` exposes detached records and resolves resource identifiers.
`assets/pairs.py` separately lists 78 possible combinations with 13 declared
aircraft resources: the current bundled index qualifies 29 combinations involving
six aircraft. Catalog compatibility and an actual qualification are distinct.

Build-time `refresh_map_catalog` selects each map's indexed default-aircraft pair,
verifies the archive, content, source and qualification-receipt hashes, and reads
geometry counts and metre bounds from that archive. `scripts/maps/build-assets.py` and
`scripts/maps/build-helsinki.py` update an explicitly supplied `--catalog` path; staging a new
asset directory alone never changes the source catalog. Tests compare all six
records with their selected packages and reject damaged bindings.

The current School Map archive is `2b278990058bc46cb133b7afe4b5de2c8a346b5e7c58334152bb363e9a104160`:
42 buildings, 44 collision objects, 43 visual objects and 500 × 500 × 35 metre
bounds. The former hard-coded 85-building / 562.5-metre description belonged to a
different archive. Updating the projection does not change package bytes,
licenses or historical qualification receipts, or establish natural-language
mission acceptance.

## Historical RMF import catalog

The following pinned RMF source review is retained for import provenance. These
seven sources are not the current six-map built-in catalog. Conversion and
qualification remain separate steps.

- Repository: `open-rmf/rmf_demos`
- Commit: `7851a5792d19a037833292a3e2a823b0f9e0c111`
- License: Apache-2.0
- Acquisition: isolated HTTPS Git fetch from an immutable commit, restricted to
  one reviewed map directory, with an exact SHA-256 for the deterministic ZIP
  containing its `.building.yaml` and companion floor-plan images
- Execution boundary: source files remain declarative data; imported repository
  code is never executed

| Resource | Levels | Doors | Lifts | Models | Lanes | Walls |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Airport Terminal | 1 | 5 | 0 | 282 | 223 | 464 |
| Clinic | 2 | 132 | 4 | 706 | 169 | 619 |
| Hotel | 3 | 19 | 2 | 175 | 122 | 254 |
| Office | 1 | 3 | 0 | 79 | 30 | 33 |
| Campus | 1 | 0 | 0 | 1 | 154 | 0 |
| Open Test Arena | 1 | 0 | 0 | 0 | 20 | 32 |
| Triple-H Corridor Test | 1 | 0 | 0 | 0 | 22 | 28 |

The structural values are deterministic data extracted from the pinned RMF
building maps. They do not require a model API. An LLM may later enrich semantic
place names, task affordances, and preferred UAV airspace after conversion, but
its output stays advisory and content-hash-bound.

## Installation and readiness states

1. `preparsed`: metadata is available immediately in the map repository.
2. `conversion_required`: RMF Traffic Editor must convert the building source in
   an isolated local boundary and Gazebo dependencies must resolve.
3. `simulation_ready`: the normalized world loads and its declared dependencies
   are available. This state is not granted by the catalog.
4. `flight qualified`: the exact map content hash and aircraft content hash pass
   recorded PX4/Gazebo qualification. This state is never inferred from a
   repository license or model interpretation.

RMF navigation lanes are ground-robot traffic lanes. They may inform topology,
but they are not UAV corridors and are never copied directly into flight control.

## Reviewed but excluded from the default catalog

- DARPA SubT practice world: the repository is Apache-2.0, but the selected SDF
  references multiple separately hosted Fuel models. It remains excluded until
  every transitive model license, immutable revision, and current Gazebo
  compatibility are closed.
- HSSD, HM3D, and GRScenes: non-commercial or academic-use terms do not meet the
  default commercial-product requirement.
- Paid marketplace scenes and assets requiring an account grant: these remain
  user-supplied optional imports and are never purchased or redistributed by the
  product without a separate authorization and license record.
- Archived or unmaintained sample worlds: archival source is not sufficient
  evidence of current Runtime compatibility.
