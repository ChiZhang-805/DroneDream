# CoCo website consultation

The floating website assistant uses public project knowledge, without a login or personal managed-model grant. No transcript is stored by this function. The browser keeps up to 20 turns in memory and sends the last 3; refreshing clears them. Provider/infrastructure processing still follows their retention policies.

`knowledge.ts` is a reviewed, bilingual-searchable index of the public Manual, product/account flows, CLI, privacy and CoCo behavior. Update facts, source links and review dates when the product changes. Do not index private workspaces, credentials or internal documents. `core.ts` retrieves four relevant chunks and requires concise JSON answers with selected source IDs, 1–2 bold phrases and 2–3 follow-up questions. Unknown facts must remain unknown. The website cannot execute flights or inspect accounts.

Deploy `20261204010000_coco_consultation.sql`, then this function with JWT verification disabled. It accepts public website origins but does not treat CORS as authentication. Set the server secret `DEEPSEEK_API_KEY_DroneDream` from the existing DroneDream-purpose credential. No personal-provider fallback is permitted. Supabase supplies the service-role database credential; it never reaches the browser.

The database atomically reserves usage before each provider call: 6 per network address/minute, 40/day and 400 across the service/day. The daily global cap applies even if callers spoof headers or change networks. Failed/cancelled attempts still count. Requests are limited to 18 KB, question length 1200 characters, three prior turns and 650 output tokens; the provider call times out after 35 seconds and is never automatically retried. These are request/token ceilings, not a guaranteed currency budget. Tune limits in the migration deliberately, after reviewing usage and provider pricing.

Network addresses are keyed-hashed with the service credential plus UTC day; only hashes/counts are stored. Old rows are pruned after two days on the next request. RLS and RPC grants restrict counters to service-role use. Database/model failures fail closed with an honest error and preserved browser draft. No fabricated answer fallback.

Validation: `node --test server/database/functions/coco-consult/core.test.ts` and frontend `CocoEntry.test.tsx`. Deployment packages belong under the workspace Build directory, not a second source checkout.
