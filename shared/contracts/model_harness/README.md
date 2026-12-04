# Model + Harness contracts

These Draft 2020-12 JSON Schemas are the public, edition-neutral contract for
the Model + Harness control-plane receipt, its structured input/output
envelopes, and product-managed plugin manifests. Responsibility `domain`
values, rather than product edition names, define isolation and reuse.

`schema.json` groups the receipt, input, output and plugin schemas under `$defs`.
Each member retains its stable schema identifier and local definitions; consumers
select `receipt`, `input`, `output` or `plugin` instead of loading separate files.

`policy.json` is the language-neutral policy contract shared by the
Python control plane and the managed Supabase planner. It binds all ten task
types to their domain, hard and managed-adapter budgets, readable/writable
memory namespaces, and complete plugin-slot policy. Cross-language parity
tests fail when a runtime table drifts from this checked-in contract.

The schemas are generated from the strict runtime Pydantic models by:

```powershell
python server/api/scripts/contracts.py
python server/api/scripts/contracts.py --check
```

A receipt selects content-bound plugins and immutable/effective budgets. It
does not grant physical execution authority: the current contract explicitly
reports execution-authorization enforcement as `not_integrated`.
