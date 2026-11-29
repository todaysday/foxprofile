# Profile Files implementation handoff

## Ownership and acceptance boundary

Implementation: `IMPLEMENTATION_AGENT`, branch `codex/openspec-multi-user-manual-browser-workflow` in `todaysday/foxprofile`. The user authorized commits and pushes for each completed logical part. Final native browser and deployed Master/Worker acceptance belong to a separate `DEPLOYMENT_AGENT`; they are **NOT RUN** here. This change stays unarchived until its acceptance is actually recorded.

Source: the approved `add-profile-file-exchange` package and shared `foxprofile-pinprofit-v1.md` contract from `Foxprofile_OpenSpec.zip`. The separate `add-pinprofit-automation-sessions` feature is not part of this implementation. Files checks its durable automation owner marker; that future admission flow must populate it.

## Implemented surfaces

- `foxprofile_ext/files/contracts.py`, `transfers.py`: exact-run fingerprints, per-operation durable admission, shared byte and transfer limits, private anonymous staging, handle ownership, cancellation and proven-dead recovery.
- `foxprofile_ext/files/storage.py`: pinned no-follow profile/Downloads descriptors; flat regular-file metadata, version checks, partial filtering, serialized API mutations and atomic no-clobber publication.
- `foxprofile_ext/files/service.py`, `src/api/routes/ext_files.py`: personal authorization, canonical profile/run resolution, raw upload, FD attachment delivery, confirmed/versioned delete, bounded metadata and cancellation-aware response ownership.
- `foxprofile_ext/files/remote.py`, `worker_http.py`, `foxprofile_ext/workers/files.py`: separate exact-bound one-use file grants and outbound Worker HTTPS legs; the WSS control channel carries JSON metadata only.
- `foxprofile_ext/storage/database.py`, `capacity.py`, `runtime/coordinator.py`, `runtime/supervisor.py`, `workers/coordinator.py`, `workers/execution.py`, `workers/agent.py`, `workers/channel.py`, `src/core/container.py`: stop/recovery barriers and composition. Schema 8 records the Master host/process owner of retained file operations.
- `foxprofile_ext/files/native.py`, `src/services/browser/runner.py`, `chrome_engine/engine.py`, `chrome_engine/runner.py`, `requirements.txt`: protected native download preferences and the exact Playwright 1.62.0 persistent-launch adapter. Legacy launch behavior stays on its existing path.
- `foxprofile_ext/assets/panel-files.js`, `panel.js`, `panel.css`, `src/web/index.html`: one shared personal Files panel in the existing Viewer/noVNC wrapper, raw-body CSRF transport, EN/VI labels, explicit refresh, confirmed delete, browser attachment links and view-generation cancellation. A closed file picker cannot submit into a newly selected profile. The same-origin attachment iframe observes bounded JSON errors without fetching file bytes into a JS Blob.

## HTTP contract

All public routes live under `/api/v1/ext/profiles/{profile_id}/files` and require a currently authorized personal account. A service token cannot use Files. The path identifier is the canonical profile ID, while disk access uses the server-resolved actual profile directory name.

| Operation | Preconditions and body | Result |
|---|---|---|
| Initial `GET /files` | Personal cookie | `{run_scope, items, limits}` |
| Later `GET /files` | `?run_scope=...` | Same pinned run, or `409 stale_run` |
| `POST /files/{basename}` | Exact Origin + session CSRF, `X-Foxprofile-Run-Scope`, raw `application/octet-stream` | `201` metadata after complete no-clobber commit |
| `GET /files/{basename}` | `?run_scope=...&entry_version=...` | Attachment from the owned safe FD; no-store |
| `DELETE /files/{basename}` | Exact Origin + session CSRF, scope header and `If-Match` entry version | `204` after version/authority recheck |

`run_scope` is a stateless fingerprint, not an authorization token. Local scope binds profile/run; remote scope also binds Worker, boot and connection generation. `entry_version` binds that scope to device, inode, size, mtime and ctime. A stale view must close/reopen explicitly. No automatic owner retargeting or file refresh is performed.

Limits: 100 MiB per upload; 256 MiB observed folder admission; one upload per profile; 2 GiB per download; 2 GiB Master staging reservations; four logical transfers. Unknown-length uploads reserve the full upload cap. Metadata is bounded by 16 MiB. Claim/connect/idle/total/stop-drain defaults are 300/10/30/900/10 seconds. Reservations remain held until all owned legs and handles have closed. Native browser downloads do not pass through Files upload admission.

## Data and recovery semantics

Uploaded bytes become visible only at final no-clobber publication. A lost response after publication leaves the complete file in place; retry cannot overwrite it. Native `.part`/`.crdownload` entries and recognized companions are hidden from Files without deleting them. Existing snapshot selection remains responsible for regular browser partial state.

Local downloads use their original safe source FD. A Worker download hashes, rewinds and sends that same FD to verified Master staging, without a Worker download copy. The Master validates count/digest and current authority before attachment delivery.

Stop closes file admission and starts exact browser termination concurrently with Files drain. Unconfirmed handles retain the run and its reservations, and cannot authorize snapshot/cleanup. Dead-Master recovery requires the original host/boot and PID-start identity to be proven dead; a retained Worker leg additionally requires exact Worker quiescence or host-fence proof. Service restart, elapsed time and lost acknowledgments alone are insufficient.

Snapshot limits remain 512 MiB compressed, 2 GiB expanded and 100,000 members. Native downloads can exceed those bounds. A successful Files upload/download is not proof that a later full profile snapshot will fit; failed return keeps the existing unsaved/recovery behavior.

## Offline verification record

The foundation commit is `183e2dd66911905904477f0854aef6fe1226fb77`; the personal API/Worker backend commit is `99754929a727b8a36d85eee2dff28546bad8b788`. Native launch is `6c766c3ad05f703a873c428400f86c53dff7f62b`; maintenance integration is `c3ed821fe7c6b19c2a49b0742905306d4f9c8027`.

Observed environment: Linux x86-64, Python 3.12.14, Playwright Python/driver 1.62.0 and Camoufox Python 0.5.9. `references/dependency-identities.json` records package/driver source hashes, the input archive hash and unchanged v1 shared-contract hash. `deploy/extension/dependencies-files-py312-linux.txt` records resolved installed versions, without source locations or credentials. These are offline package identities, not live browser executable receipts.

The integrated Files/storage/auth/capacity/Worker/runtime selection passed **197 tests, with 1 prerequisite skip**, before the final WSS event-drain correction. This is an intermediate receipt; the definitive whole-candidate commands, source checkpoint, dependency identities and artifact hashes will replace this paragraph after completion.

## DEPLOYMENT_AGENT: required live matrix

Use synthetic users, profiles and bytes only, on the intended supported protected Linux hosts. Record source and distribution hashes, architecture, Python package/driver versions, the actual Camoufox and Chromium executable paths, reported versions and SHA-256 hashes before testing. No live executable receipt is available from this implementation environment.

| Gate | Required observations | Status |
|---|---|---|
| x86-64 and ARM64, both engines | Browser-visible Downloads path uses the actual mounted basename; native suggested filename and ordinary Downloads UI; normal prompt behavior | NOT RUN |
| Local Master and remote Worker | Upload known bytes, select them through the ordinary native file picker, compare hashes; download native browser output through Files | NOT RUN |
| Browser UI and existing Camoufox noVNC | Same panel, manual refresh, upload/drop confined to panel, delete confirmation, language switch, close/switch and stale-view behavior; noVNC input/Back still work | NOT RUN |
| Personal isolation and automation marker | Two users/two profiles; denied cross-profile/service access; reads allowed and mutations busy during the trusted automation-owned run | NOT RUN |
| Clean stop, return and reopen | Committed Downloads and ordinary partial browser state survive the existing snapshot/receipt path on both hosts | NOT RUN |
| Failure and recovery | Actual full disk, client abort, Worker loss/partition/reboot, Master crash, lost ACK and failed snapshot; no premature reservation release or recovery claim | NOT RUN |
| Resource limits | Concurrent 100 MiB uploads/2 GiB downloads and aggregate budget; physical disk use, process/FD cleanup and measured drain/deadline behavior | NOT RUN |

Keep slice 9 unchecked until each result has evidence. Retain unresolved native/save/recovery observations in the repository-level `openspec/TODO.md`; do not remove uncertain Worker data or infer clean return from a timeout.
