# OpenSpec TODO

- [ ] Recheck the original Viewer latency comparison with the actual click-at route verified on each trial. Desktop automation can send drag gestures even when asked to click.
- [x] Review the 16 core files changed from 3b0bf87 through 6fd7ab3. Extract Viewer assets, WebP, capture, clipboard, Auto and uBlock policy into foxprofile_ext. Keep native CLI flags, API routes, schema fields, desktop widgets and engine imports in their host modules.
- [x] Add Viewer tab closing with a stale-list check and keep the last tab open.
- [ ] Evaluate stable tab identifiers for concurrent control. The index-based API cannot distinguish identical tabs or changes between validation and deletion.

- [ ] Separate cold click dispatch, capture and display time on Datalix. Repeat noVNC measurements with matched CPU load and a longer sample before claiming a gain.
- [x] Compare direct, Tailscale and relay routes and verify live noVNC parameters on test-windows.

- [x] Resolve Camoufox Auto to a concrete size on creation and pin existing Auto profiles from saved screens. Verified test-windows on Datalix at 1280x720 without rewriting fingerprint files.
- [ ] Diagnose the 30-second Page.screenshot timeout during tab restoration. Track browser readiness and bound screenshot retries so Viewer recovers promptly.
- [x] Measure Viewer click-to-frame latency with a combined input and frame response, replacing the fixed 80 ms wait with frame readiness. Preserve input order and session checks.
- [ ] Compare direct Mac-to-region RTT and browser-to-destination latency before proposing a closer host. Measure noVNC frame delivery separately from screenshot polling.

- [x] Verify browser 159.0-beta.51 on Datalix x86_64, including new fingerprint resolution and Firefox version, persistent reopen and the three PinProfit clients.
- [x] Deploy Camoucat 0.5.12 and Camoucore 0.8.3 with telemetry disabled. Verify private Xvfb, native reopen and PinProfit contracts on Datalix.

- [x] Add the noVNC text clipboard sidebar and enable bidirectional CLIPBOARD transfer without syncing PRIMARY selections.
- [x] Verify Unicode through Chromium, the bundled noVNC client, the pinned helper and an isolated GTK clipboard on Xvfb.
- [x] Verify the standard left noVNC control bar and Unicode clipboard in both directions on the production QA profile.

- [x] Isolate the Master DNS stub in the systemd template and verify the live resolver after updates.
- [ ] At the next Datalix Master deployment, migrate the two resolver drop-ins to the updated unit and run the documented live resolver and profile checks.

- [x] Add an enabled-by-default uBlock Origin switch to Camoufox profile creation and editing. Verify persistence and add-on exclusion at launch.
- [ ] Confirm loaded extension state independently from launch configuration in a disposable Camoufox profile. The browser support page stalled during verification.

- [x] Show pending, successful and failed clicks in the ordinary Viewer. Verify separate queued results and clear feedback when the viewer closes.

- [ ] IND008: verify full TLS Worker round trip for ordinary Viewer direct typing, paste, keyboard navigation, wheel and drag-release controls with scaled coordinates. Verify native OS clipboard paste separately; the isolated Chromium fixture used synthetic Unicode paste and a local route adapter.

- [x] Viewer dropdowns (2026-12-17). Align screenshot pixels with click coordinates, handle native single selects and verify domain switching in the ordinary Viewer on Datalix.

## Camoufox Beta text input (2026-11-30)

- [x] Use `fill("")` only to clear selector fields, then type text through `press_sequentially` without overriding Myuri timing; preserve focused `keyboard.type`, REST/MCP parameters, submit ordering and Viewer behavior.
- [x] Verify the pinned Camoufox adapter invokes the real Myuri planner and timed keyboard dispatch for ordinary launches: six integration cases cover both controller actions, three identity OSes and existing/new tabs with real Playwright API objects and a virtual clock. Keep `humanize=False` for client-driven automation sessions. Focused input/route tests: 46 passed; runtime/compatibility tests: 75 passed. Three native/browser prerequisite checks skipped; see `completion.review`.
- [ ] DEPLOYMENT_AGENT: on an isolated ordinary Camoufox Beta profile, verify Viewer, REST selector/focused input and MCP against a local input/textarea/contenteditable fixture. Record individual input/key events, timing gaps, exact final Unicode text, replacement/append/empty clearing and Enter order. Repeat on local and Worker runs; no external account operations are needed.
- [ ] Separate follow-up: define long-text cancellation/deadline and overlapping-control behavior. Existing control transports cap requests at 60 seconds; local controls can overlap and move focus during paced typing. Current scope preserves these contracts and documents sequential bounded input; timeout does not prove typing stopped.

## `add-multi-user-manual-browser-workflow`

- [x] Clarify upstream provenance, fork additions, basic versus protected setup and current support limits in the English and Vietnamese READMEs; verify local navigation and documented shell examples.
- [x] Complete implementation and offline verification slices 1–8. Immutable candidate `d20bf661a7fff42211dff0d62fe21c88746393e5`: 1049 passed, 24 browser tests deselected; release artifacts and installed distributions verified.
- [x] Hand off to a separate deployment agent. IND901 accepted the verified offline delivery; independent UI correction review passed six Chromium cases.
- [ ] Complete slice 9 on the selected ARM64/x86-64 hosts, in user-selected order: x86-64 first, then ARM64. Bounded fork authorization/noVNC checks ran on both hosts; ARM synchronized last-slot admission and native file-read boundaries were verified. x86 non-root confinement, ARM native save/process-environment checks and remaining manual-failure assertions stay open. Keep actual host/access/configuration details outside Git.
- [ ] Keep live acceptance open and do not archive this change until required acceptance is complete.
- [x] Finish compatibility/startup gates, protected gateway composition, web/Flet integration, distribution verification and the offline deployment handoff.
- [x] Verify CI dependency installation and separate Linux native contracts from portable checks. Fresh-environment categories passed (163 passed, 18 opt-in skips); the native selection passed 89 without skips. Windows/macOS and Python 3.10 execution remains unverified locally.
- [x] Close the maintenance review findings: exclusive temporary files preserve the catalog and external bytes; descriptor-validated locking rejects planted links before chmod. Independent targeted review verified 113 passing tests within the trusted service-owned directory boundary.
- [x] Pin personal web/Flet actions, modals, Viewer and selection to immutable profile IDs. Explicit ID locators never fall back to names; canonical batch fields accept IDs only. Rename, deletion and UUID-as-name replacement regressions passed.
- [x] Deliver packaged staging account/profile fixtures, a controlled native-input page and explicit-target API smoke commands. Fifteen fixture/real-local-HTTP checks passed; actual target/browser acceptance remains NOT RUN.
- [x] Verify the private VNC backend with real Xvfb/x11vnc, including private RFB transport, helper watchdog, held-input release and browser-preserving cleanup; actual browser and live-host acceptance remain open.
- [x] Require authoritative RUNNING state before manual backend startup; verify RESERVED/STARTING/STOPPING requests create no helper and do not stop the browser.
- [x] Make fresh development timezone-alias tests reproducible with tzdata; preserve the existing probe algorithm and runtime dependency policy.

## Review follow-ups

- [x] Add package-required `reuse.md` with inspected source revisions, symbols, license, evidence, adaptations, and custom-work gaps; regenerate and verify `MANIFEST.sha256`.
- [x] Make MB-06/MB-07 and X05 require the selected gateway-only private VNC channel, deny untrusted-local direct access, and verify no backend credential reaches the client.
- [x] Set MB-11/N06 to a 60-second end-to-end cleanup maximum for tab closure, network loss, session expiry/timeout, and gateway failure, including detection and reconnect grace. The user selected this bound on 2026-11-05; a live helper or unconfirmed exit keeps the lease occupied and reports blocked recovery.
- [x] Restore the provided source-grounded OpenSpec skill byte-for-byte at `.agents/skills/source-grounded-openspec/SKILL.md`.
- [x] Make N10/S03 record display, browser-window, and page-visible geometry before/during/after noVNC, and check full-window fit on ARM64 and x86-64.
- [x] Install the complete supplied source-grounded skill archive, including its `agents/openai.yaml` metadata and `references/research-workflow.md`; confirm its `SKILL.md` is byte-identical to the earlier supplied document.
- [x] Close independent post-fix Stage 5 source-fidelity review: MB-11/N06 now cover tab closure, network loss, session expiry/timeout, and gateway failure under the 60-second bound, with fail-closed handling for an unconfirmed helper exit; see `completion.review`.
- [x] Close independent Stage 6 simplicity/reuse review by a reviewer who did not perform Stage 5, covering `reuse.md` and the changed MB-06/MB-07, MB-11, N06/N10/S03, and X05 criteria; see `completion.review`. Source tests were inspected but not run, and runtime/live acceptance remains NOT RUN.

- [x] Resolve the concurrent profile-transfer regression in `tests/test_transfer.py::test_import_extracts_normal_archive` before catalog-package acceptance.
- [x] Close catalog review follow-ups for overwrite recovery grants, pending profile-ID resolution, locked export/download authorization, and reentrant cross-process catalog locking; see `completion.review`.

## Fork review follow-ups (2026-11-07)

- [x] Complete the uncapped `xhigh --fix` review, independent gap sweep and regression checks. All 51 original subagent reports recovered; reviewed source `2e42a93` passed 1110 tests with native fixtures and isolated Chromium, 24 real-engine cases deselected. Corrections and failed/superseding evidence are recorded in `completion.review`.
- [ ] During slice 9, audit ownership, permissions and traversable parent directories of migrated profile data. The supplied service uses `UMask=0077` for new files; existing data is not retroactively made private by migration.
- [ ] Resolve the deployment policy for authenticated import disk consumption, including staging copies, expanded data and concurrent requests. Streaming extraction bounds member memory, but does not impose a total archive or disk quota; supported large imports must remain consistent across API and proxy.
- [ ] Resolve whether the intended tenant trust model needs network egress isolation. Ordinary profile navigation currently retains host-reachable HTTP(S), including private destinations; no new URL-denial policy was selected in this review.
- [ ] If a future pinned VNC server advertises extended mouse buttons, verify their reachability through the bundled viewer and add matching device-aware disconnect cleanup before enabling that input path. The currently pinned path does not forward those buttons.
- [ ] Execute native Windows lock-contention and portable-platform CI checks for the revised candidate; mocked Windows primitive checks on Linux do not establish native Windows execution.
- [ ] Measure the retained single authorized fingerprint-stat scan per 120 ms desktop poll on the intended catalog sizes before selecting any further optimization; a lighter snapshot must preserve session, assignment and lifecycle reconciliation.
- [ ] Verify resolver-file ownership and modes during deployment preflight: the confinement contract accepts only root/service-owned resolver files without group/other write permission. Local namespace-fixture success does not establish that a target's resolver satisfies this contract.
- [ ] Finish the two-host deployment handoff and operational release inputs before production deployment. Runtime-source a37cd81 and later metadata release ea2cc12 are separately rebuilt and verified; the canonical handoff records their distinct digests. Earlier d20bf66 artifact hashes remain historical and must not be assigned to revised source.

- [x] Correct health-check URLs in both deployment guides and CLAUDE.md to `/api/v1/health` and `/api/v1/info`; actual x86 staging responses and source route decorators confirm the prefix.
- [x] Pin and preload the supported fpgen model assets before protected browser launch; the first real x86 attempt exposed installation into the read-only dependency environment. Camoufox-pinned model inputs were verified separately from the rejected raw bootstrap; a cold disposable x86 profile generated its fingerprint, reached browser readiness and completed page control with dependency mounts read-only.
- [x] Expose the fixed `/bin` system alias in default protected runtime composition; native default-container regression reproduces missing `/bin/sh` before the fix and passes afterward. Actual cold x86 launch and page control subsequently passed.
- [ ] During the next pinned Camoufox dependency review, verify upstream VirtualDisplay startup-error formatting: Xvfb failure currently becomes an AttributeError after the process reference is cleared. Keep underlying operator diagnostics private; do not add a compatibility shim to the application.
- [x] Map the prepared GeoIP leaf read-only below each run's private writable XDG cache; preserve private fontconfig writes and prevent writes to the shared cache. Native regression reproduces the old EROFS failure and verifies readonly GeoIP plus private fontconfig after correction. Actual cold x86 launch, page control and manual input subsequently passed.

- [x] Correct and revalidate the protected supervisor control-header contract against the actual core controller. Candidate ad2f101 completed real disposable x86 navigation/snapshot/click/stop and owned-process cleanup. Its separate manual-status defect remains tracked below; ARM sequencing is unchanged.
- [ ] Complete the 24 actual Chromium-engine pytest cases with a supported sandbox on x86-64. Root launch was refused; a disposable unprivileged retry reached the host user-namespace restriction. Investigate the pinned build's private setuid sandbox installation without disabling Chromium sandboxing or changing global host security; preserve explicit blocked outcomes if unavailable.
- [x] Correct the stale manual-control status after successful Return to Viewer. Final UI candidate a37cd81 passed real x86 return-label, same-run status, ordinary click and lease/helper/browser cleanup checks; error preservation and stale-generation guards remain covered by focused/native regressions.
- [x] Preserve client-side noVNC connection/security errors across successful cleanup. A securityfailure DOM regression reproduced the initial overwrite; only explicit successful Back now changes the completion label. Final a37cd81 immutable suite passed 1113 tests; its successful Back was independently repeated live on x86. Live induced-security-failure coverage remains part of the open manual-boundary matrix.
- [ ] Establish the actual renderer/compositor backend on both targets using native diagnostics; browser-visible WebGL strings can be spoofed and do not prove software rendering. The x86 stage kept DRM devices outside confinement, but its actual backend remains unverified.
- [ ] Complete independent native VNC contract validation for each target's actual binary/version/hash. The earlier x86 0.9.17 fixture is historical evidence, not a requirement to install that exact version on all hosts; current x86 manual input used independently identified 0.9.16.
- [ ] Complete the live manual-failure boundary matrix, including induced connection/security failures, revocation/disconnect/timeout cleanup, and native dialog/environment canary isolation; focused/native fixtures and successful Back do not establish all target-host cases. The bounded x86 gateway/revocation attempt could not create a lease because PA closed after a starting response; retain that stage failure and restore a supported owned test fixture before those triggers. True expiry needs an authorized test arrangement for the existing twelve-hour session lifetime; do not forge database timestamps or change host time.
- [ ] Complete the remaining actual capacity-setting/restart, last-slot concurrent admission and lifecycle-recovery cases; the observed ten-profile occupancy and eleventh denial do not establish the full Access matrix.
- [ ] Resolve the production service/installation identity, data/restore locations, production credential ownership and ingress/TLS mapping before production rollout or operational backup/restore acceptance; none is inferred from disposable staging.
- [ ] Complete the remaining actual A01–A20 authentication, ownership, management, session and transfer assertions with synthetic users/data; bounded A/B list isolation and selected foreign-ID denials do not close the whole Access matrix.
- [ ] Execute controlled cookie/login and fingerprint persistence across restart plus measured display/window/page geometry for S02/S03 on both targets. Synthetic owned cookies are sufficient for controlled persistence; real account access is not an automatic prerequisite. The user supplied an authorized test HTTP proxy; execute S01 egress/WebRTC checks on both targets with credentials retained only in private operator inputs.
- [ ] Verify remaining matched backup/restore and fail-closed activation boundaries on owned staging copies, retaining the distinction between those synthetic operational checks and any later production-data backup/migration acceptance.
- [x] Provision and independently verify ARM native VNC shared-library prerequisites in a trusted read-only standard-library view. Actual native input/Back passed, global host files stayed unchanged, and no new application private-library configuration hook was added.
- [x] Replace only the ARM test stage's incompatible browser input with the compatible package-pinned 158 beta.41 in a private cache; verified actual ready/control/native input and cleanup. Existing 135 beta.24 stayed untouched; supervisor liveness alone received no readiness credit.
- [x] Prepare ARM staging under a dedicated stable task-only numeric service identity and verify actual browser/manual operation without a global account change. The earlier shared-login-UID UNKNOWN installation remains preserved; no forced release, proc-policy mutation or in-place database owner change occurred. Full remaining acceptance/recovery is still tracked above.
- [ ] Select a supported ARM production compiler/runtime prerequisite for the compatible browser. A verified stage-only read-only compiler-library view may support isolated tests, but does not establish the untouched host's production readiness.
- [ ] Remove authenticated proxy credentials from browser child-process arguments: the current runner command serializes the profile proxy into argv. Verify replacement transport and process-list confidentiality with synthetic credentials. S01 through a private loopback forwarder tests egress/WebRTC only and does not close this credential-handling issue.
- [ ] Complete remaining A23 target/entry-point coverage. The bounded ARM retest verified limit ten, nine running rows, one synchronized winner (202), one capacity denial (409), and immediate durable occupancy ten including the reserved winner. A test filter initially omitted `reserved`; its immutable raw receipt and correction are retained. The earlier eleven-run observation had an unproven effective limit and remains inconclusive; no atomic-ledger source defect was reproduced.
- [ ] Resolve the x86 non-root confinement prerequisite, then complete X08 under a dedicated stable staging identity. The required Bubblewrap user/PID namespace probe under an unused UID failed at uid-map setup; the installed binary is not setuid and host policy was not changed. Earlier x86 browser processes used host UID/GID zero; retain their workflow evidence with that limitation and do not infer the service-identity isolation contract from a separate mount namespace. Preserve that stage, use a separate fresh fixture/database on a supported target, and restrict native canaries to exclusively created synthetic data.
- [x] Complete S01 on the selected external HTTPS diagnostic on both targets. BrowserLeaks IP/WebRTC results followed proxy egress without exposing observed server public/interface addresses. ARM fresh-profile readiness/control and normal cleanup were verified. Earlier loopback-origin observations and ARM profile launch failures remain separate evidence; they do not justify silently disabling WebRTC. Native authenticated-proxy argument confidentiality remains tracked separately.
- [ ] Complete ARM native save/outside-write and synthetic process-environment assertions after restoring supported task-owned desktop control. Native config/state/sibling read denials and own-profile positive control passed; the save target was never submitted because desktop transport closed and dialog input failed. Retain partial status and unchanged synthetic targets; directory-name visibility alone is not proof of protected content access.

## add-distributed-browser-workers (implementation added 2026-11-23)

Initial implementation evidence: `openspec/changes/add-distributed-browser-workers/references/implementation-evidence.md`, source checkpoint `1b58eb746e20bae2d11f777891fba28fe05c9a76`. The subsequent xhigh review and corrected-source evidence are recorded in `references/code-review-cc.md` within that change. Code and offline checks do not close deployed-host acceptance; keep this change unarchived.

- [x] Implement Worker-only execution storage/service, enrollment/rotation/revocation, manifest/native-evidence validation, fresh telemetry, outbound WSS/HTTPS and an independent process-death watchdog. Native runtime evidence is required at activation and is not generated as a synthetic PASS.
- [x] Extend Master SQLite admission with exact Worker placement, per-host RAM reservations and all transfer/recovery phases while preserving global active-profile exclusivity, authorization and the single manual lease.
- [x] Implement revisioned canonical snapshot/return, bounded safe archives, immutable fingerprint identity, recoverable filesystem promotion and idempotent upload receipts. Recover a durable commit before releasing its exact run after Master restart.
- [x] Route existing PageController and supported Camoufox manual noVNC through Master to the exact Worker run, with a gated outbound private relay and no public Worker listener. Surface authorized placement/state and admin drain controls.
- [x] Retain uncertain claims after lost acknowledgments; allow exact-current explicit Stop, accept late clean stop proof, and require verified host fence or exact death proof for quarantine. Send terminal cleanup acknowledgment only after Master durably closes the run; unacknowledged data/proof remains recoverable.
- [x] Complete xhigh `code-review-cc -fix`: 18 first-pass finders, 13 independent verification batches and one fresh gap sweep; 74 confirmed findings fixed, one plausible provisioning risk retained below. Integrated verification is recorded in `references/code-review-cc.md`.
- [x] Lock reviewed runtime-source checkpoint `6ce14e0ed9a821ce4cb59383f0a7f1cb56a488fe` and matching wheel/sdist evidence, and publish the user-authorized changes to the existing branch. Artifact hashes and verification limits are in `references/code-review-cc.md`.
- [ ] Verify native evidence on each exact deployed host and on replacement/restore. The selected design trusts the external provisioner to keep each host's report local; automatic host attestation is not implemented (review CC19, plausible provisioning risk).
- [ ] Recover any pre-change interrupted journal offline before activating this revision: preserve old journal data and prepared intents without a verified wire/content binding, inspect the exact run and canonical/backup state, and retain matching backups. A first direct local completion may conservatively advance a legacy revision whose content mapping is absent.
- [ ] Exercise operator recovery of a clean stopped Worker copy retained after temporary archive-space failure followed by connection replacement. Same-connection save retry is supported; the replacement generation must not automatically reauthorize or merge the older copy.
- [ ] Complete native browser and DOM tests on supported prerequisites, including real same-profile cookies/storage/tabs across hosts, Viewer/MCP control, native noVNC input release/Back, and helper/browser confinement. Offline runtime fixtures do not prove native behavior.
- [ ] Test real network partition, main-agent SIGKILL, Master restart, Worker reboot, unavailable helper proof, verified host fence and abnormal unsaved sessions on isolated two-host fixtures; prove no duplicate live profile and measure actual watchdog/cleanup deadlines.
- [ ] Measure 1/5/10-browser RAM/RSS and safe headroom on intended Ubuntu 24.04 hosts; pin each architecture's renderer/backend/fonts/Xvfb/engine equivalence. Same OS alone does not establish browser-visible identity equivalence.
- [ ] Verify service/secret ownership, staging-disk limits, matched Master database/catalog/profile backup and restore, rotation, drain, removal and recovery. Retain isolated data on unavailable/rebooted Workers until exact terminal reconciliation or independently verified host cleanup; never auto-merge orphaned data. Previous change slice 09 remains independently open.


## Upstream 2.4.1 integration (2026-11-23)

- [x] Merge `chienbm98/foxprofile:main` at `8b5c49dca4b18c13cb6989654daa86e849459bc9`, preserve fork changes and upstream ancestry, resolve changelog/development dependency conflicts, and complete offline compatibility checks. Evidence: `openspec/changes/add-distributed-browser-workers/references/upstream-update-2.4.1.md`.
- [x] Lock merged source `3fc7d3e06be2cff59b229d348fe42920eae39c09`, matching 2.4.1 wheel/sdist hashes and publish to the existing user-authorized feature branch. Keep prior source/artifact receipts historical.

Native deployment, supported-host and two-host acceptance remain covered by the existing open items above; this source update does not close them.

## Profile file exchange (2026-11-30)

- [x] Complete Files backend slices 1–4: local/Worker storage and API, exact ownership, bounded transfers, cancellation, stop barriers and proof-based restart recovery. Focused offline evidence is in `openspec/changes/add-profile-file-exchange/references/implementation-handoff.md`.
- [x] Complete native-download implementation and offline launch contracts (5.1–5.3): protected Camoufox/Chromium Downloads preferences and exact Playwright 1.62.0 launch seam. Actual deployed browser identities/native behavior in 5.4 remain assigned to slice 9.
- [x] Update maintenance backup/migration/restore admission for schema 8; retained Files operations, including zero-byte actions and anonymous stages, block maintenance until ownership is reconciled.
- [x] Complete shared Files UI slice 6 with EN/VI text, raw personal-CSRF upload, attachment links, explicit refresh, confirmed delete and view-generation cancellation.
- [x] Align existing migration/native-runner/Worker recovery regressions with schema 8, protected native Downloads launch and exact Files quiescence proof; preserve metadata/control readiness ordering and owner identity checks.
- [x] Complete whole-candidate verification and the exact source/artifact handoff in slices 7–8: source `11b7d695314d2cda5b10b4bbcf5bf733c26be3b3` passed 1510 tests, with 64 prerequisite skips and 24 real-engine cases deselected. All 250 runtime files match wheel/sdist/isolated installation. The shared v1 contract matches both input ZIPs byte-for-byte. Final locked metadata, packaging and expanded UI drop checks passed 44 tests; separate native/live gates remain open.
- [ ] The separate deployment agent must complete slice 9 on protected Linux Master/Worker x86-64 and ARM64: native Camoufox/Chromium filenames and Downloads UI, ordinary file picker, both UI entry points, cross-host hashes, clean return/reopen, full disk, Worker loss and failed snapshots. Never treat offline fixtures as these live results.
- [x] Integrate `add-pinprofit-automation-sessions`: atomically stamp `browser_runs.automation_session_id` at trusted admission and retain it through cleanup; preserve Files read-only access and reject competing mutations.
- [x] Implement retained-stage recovery after Master crash using exact host/process proof and additional Worker quiescence proof for remote legs. Reconcile reclaimed local runs without resetting current Worker generations. The deployment failure matrix must still establish actual crash/reboot outcomes; a timeout or service restart alone never frees an unproven Worker write.

- [x] Complete the first independently verified Files xhigh fix batch (CC01/02/05/07/08): filename/partial consistency, disappearing entries, failed-entry FD cleanup and stage/profile namespace separation. Focused offline selection: 87 passed. Evidence: `openspec/changes/add-profile-file-exchange/references/code-review-cc.md`.
- [x] Complete non-security `code-review-cc -xhigh -fix`: 58 canonical candidates, 12 independent batches, one fresh sweep; 55 confirmed fixed, 2 plausible deployment gates retained, 1 refuted. Reviewed source `fd62da3394277c3206abafb6f99df80398f15f5a` verification: 1754 passed, 64 skipped, 24 deselected, 11 warnings in 319.27s (0:05:19); all 251 runtime files match wheel/sdist/isolated installation. Current receipts: `openspec/changes/add-profile-file-exchange/references/offline-verification.json`.

- [x] Complete independently verified Files cancellation/cleanup fixes (CC04/11/12/13): cancellable mutation locks and scans, last-moment publication check and joined-owner cleanup retry via drain/shutdown. Focused Files selection: 147 passed; final whole-candidate verification is recorded in the completed review receipt.

- [x] Complete independently verified transport fixes (CC09/10/14/15): control executor progress, repeated-cancel cleanup ownership, AnyIO cancellation join and final-byte HTTP validation. Focused agent/Files selection: 103 passed; all 12 new regressions pass.

- [x] Complete verified local readiness/recovery/maintenance fixes (CC16/17/18/19): exact local owner checks, normalized configured root, post-Files recovery readiness and matching closed descriptor history. Focused selection: 134 passed, 1 prerequisite skip.

- [x] Correct physical admission accounting (CC03) for known owned Master/Worker stage allocation while retaining full logical and opaque-owner reservations. Focused transfer/Worker regression selection: 68 passed; real disk-failure acceptance stays open.

- [x] Complete verified Worker protocol corrections (CC20/21/22): fragmented response parsing, original source-error/status propagation through aiohttp, and compatible asyncio timeout handling. Focused protocol/Worker/review selection: 55 passed.

- [x] Complete verified late-exit reconciliation (CC29/30/34) and CC31 executor saturation proof. Actual Files closure resumes the retained exact Worker/local completion owner; receipts precede release and unknown ownership remains occupied. Focused lifecycle selection: 25 passed.

- [x] Correct Files test fixture portability (CC06) without changing production initialization: native fixture guards plus explicit unrelated Container doubles. Affected Linux modules passed 226 tests; integrated absence model passed 30 with 3 expected skips.

- [x] Correct native Preferences integration and descriptor lifetime (CC24/28): one native Downloads/WebRTC merge, bounded regular-file read before launch, and exactly one FD owner. Native/Chromium offline selection: 45 passed; deployed browser acceptance stays open.

- [x] Correct Files UI error/recovery/localization behavior (CC23/25/27/39/42), using shared mappings and translator. Both iframe/request paths and EN/VI pass offline UI/API contracts: 32 tests.
- [ ] Deployment agent: resolve plausible CC26 by clicking two distinct Downloads attachments before delayed first-response headers arrive, on supported browsers. Observe cancellation and delivered bytes; compare independent targets. If shared-target navigation cancels the first transfer, implement verified per-request targets or visible preparation serialization while preserving bounded ownership and error handling.

- [x] Complete adapter cancellation and transfer-state fixes (CC40/41/45/49): prompt joined private waits and metadata cancellation, one authoritative check per boundary, derived capability result. Focused Files adapter/protocol/HTTP/Worker selection: 101 passed.

- [x] Complete Worker queue/heartbeat corrections (CC32/33/38): fair retained inventories, bounded retryable readiness and malformed-proof isolation. Focused channel/agent/telemetry/late-exit selection: 107 passed. Deploy matched Master/Worker revisions for running_runs retries.

- [x] Complete verified storage reuse/performance fixes (CC43/44/47/48/53/54): one final publication path, shared native stat/flags, removal of unused state, constant root traversals and one fast-link quota scan. Focused selection: 115 passed; final affected selection: 24 passed. Preserve historical named-stage recovery (CC46 refuted).

- [x] Complete Files rendering efficiency/design fixes (CC52/55): one formatter per active locale and established numeric data typography for all limits. Five Files UI tests pass with measured 250-row construction counts.

- [x] Correct the local Stop budget (CC56): cancellation, concurrent browser stop/Files drain and final readiness share one deadline without renewing time or releasing uncertain occupancy. Focused integration: 21 passed.

- [x] Complete exact-target validation efficiency fixes (CC50/51): one profile load per Master boundary and revision-checked Worker context decoding, with live authority/owner checks and cross-writer invalidation preserved. Integrated affected selection: 133 passed.

- [x] Correct nginx Files ingress contracts (CC35/36): stream request bodies to admission and allow metadata plus the full transfer deadline before response headers. Five config/application contract tests pass; bilingual deployment instructions updated.
- [ ] Deployment agent: run `nginx -t` on the installed template and verify real streaming admission for personal upload and Worker POST, plus a progressing remote download with delayed personal GET headers beyond the old 90-second limit. Observe physical proxy staging and cleanup; offline config checks do not establish this.
- [ ] Deployment agent: resolve plausible CC37 before selected-runtime activation. Validate Python 3.12 (selected dependency floor 3.11), exact Playwright Python/driver 1.62.0 and Camoufox Python 0.5.10b2 with the shared contract's source/wheel identities, then record architecture-specific browser binary hashes and native results. The historical Camoufox 0.5.9 snapshot is not selected-matrix acceptance. The merged requirements now pin 0.5.10b2; installed host/browser validation remains required.

- [x] Complete the single fresh non-security gap sweep and independent batched verification. Correct both confirmed gaps: CC57 late commit versus prepared Worker cleanup (39 affected tests pass), and CC58 repeated companion discovery with unchanged directory identity (127 affected tests pass). Preserve cancellation, source/partial checks and joined ownership; final whole-source receipt is recorded in the completed review.

- [x] Preserve CC56's independent 10-second Files drain cap inside the shared caller deadline, including the normal 30-second Stop request. Final affected selection: 23 passed; the corrected checkpoint supersedes the interrupted intermediate whole-source/artifact attempt.

- [x] Bind final reviewed source, independent verdicts, per-fix commits and distribution hashes; retain all older receipts as historical. Native task 5.4/slice 9, CC26/37 and installed-nginx acceptance stay assigned to the separate deployment agent.

- [x] Verify the final locked metadata, compatibility contracts, distribution payload/rebuild/isolated install and Files UI: 44 passed, 3 warnings in 45.41s. Only receipt fields were filled afterward; runtime/test source and hook contracts are unchanged.


## `add-pinprofit-automation-sessions` (2026-11-30)

- [x] Import the supplied change and shared contract v1 from Foxprofile_OpenSpec.zip onto a feature branch based on caccfb674760bc2de1169ca57751c5296f8e8bb8; preserve existing changes and review history.
- [x] Complete implementation slices 1–8: pinned runtime, durable admission/session DAO, API/lifecycle, shared gate, owner bind, local/Worker relay, offline regressions and deployment handoff.
- [ ] DEPLOYMENT_AGENT: complete task 9.1 on Linux x86-64 and ARM64; record accepted browser hashes, native bind/attach, private registry/path/UID isolation and exact stop/save evidence. Keep automation fail-closed until its accepted manifest is installed.
- [ ] DEPLOYMENT_AGENT: complete task 9.2 on isolated Master/Worker hosts, including generation fencing, loss/restart recovery and save acknowledgement. No Pinterest account action is part of this change.
- [ ] Preserve the separate existing profile-proxy-in-argv follow-up; new automation transport does not close it.
- [x] Add schema v7, session/idempotency DAO and hashed one-use grants; verify atomic capacity callbacks, duplicate/race handling, save-proof retention and the existing storage/placement contracts (106 passed).
- [x] Implement the service API/lifecycle, shared gate, owner bind/private registry, local/Worker relay and current-generation fencing; complete the integrated offline regression (1570 passed, 67 prerequisite skips, 24 real-browser cases deselected). Exact source artifacts and final handoff are recorded in deploy/automation/application-artifacts.json and docs/AUTOMATION_ACCEPTANCE.md; native acceptance remains with DEPLOYMENT_AGENT.

- [x] Lock automation source checkpoint `d275ec07c02d82185f5b5b98a4013cccdcd55117`; verify 248 source payload files in wheel/sdist and isolated installation, and hand off the 31-case native/local/Worker matrix with task 9 evidence still pending.

## Automation xhigh review corrections (2026-11-30)

- [x] AP08/AP17: normalize automation authentication/body parsing errors and reuse the target-specific read-only run-status query; focused API coverage passes.
- [x] AP24: advertise accepted automation readiness in current-generation telemetry, select only eligible local/Worker hosts and recheck the executing Worker before staging and launch; retain uncertain placement without failover.
- [x] AP22: share a bounded executable digest cache across unchanged admissions/preparations while reopening and rechecking file identity and all acceptance metadata; six loader/preparation checks measure the same synthetic executable once.
- [x] Apply the independently verified lifecycle, runtime, transport and cleanup corrections; preserve exact owner/save proof, current personal launch authority and schema-v8 migration. Focused source regressions are recorded in the review audit.
- [ ] DEPLOYMENT_AGENT: include the review regressions in [live handoff section 6](../docs/AUTOMATION_ACCEPTANCE.md#6-review-regression-checks-on-the-live-fixture), using the final selected source/artifact receipt and matched schema-v9 backup. Native tasks 9.1/9.2 remain open.
- [x] Complete all 25 confirmed review corrections and the definitive offline regression (1747 passed, 67 prerequisite skips, 24 real-browser cases deselected); lock source `f86560253e530335da29f1747c783424a7cd055f` and byte-verified wheel/sdist/isolated installation. The ranked report and all 26 verdicts are in `changes/add-pinprofit-automation-sessions/references/code-review-cc.md`. Native tasks 9.1/9.2 remain with DEPLOYMENT_AGENT.
- [x] Integrate the separate Files implementation with automation: preserve its native-download helper and exact Worker capabilities, combine the selected runtime pins and durable lease restrictions. Live local/Worker UI and file acceptance remain in the existing Files slice 9 tasks.

## Files and automation PR integration (2026-11-30)

- [x] Resolve both branches together: unified Master schema 9, retained Worker Files/automation state, combined API/container/shutdown composition and both route/hook inventories. Preserve original source ancestry and historical review receipts.
- [x] Complete combined offline verification and prepare the integration branch for the authorized PR merge into `codex/openspec-multi-user-manual-browser-workflow`. Evidence: `changes/add-pinprofit-automation-sessions/references/files-integration.md`.
- [ ] DEPLOYMENT_AGENT: accept the selected combined source on both supported architectures with matched Master/Worker revisions; rebuild its distributions and record their hashes. Existing Files 5.4/slice 9, automation 9.1/9.2 and nginx gates stay open.

- [x] Lock merged runtime source `fdc0aba4c0315778521e7bde571e5d33abc8f3b2` and its 260-file wheel/sdist/isolated-install receipt; full combined offline result: 2168 passed, 67 skipped, 24 deselected, 11 warnings in 361.66s (0:06:01). Parent receipts remain historical.

- [x] Verify final integration metadata, compatibility, package/rebuild/isolated installation and Files UI: 44 passed, 3 warnings in 47.37s. Native acceptance remains open.

- [x] Correct PR CI findings in bounded batches: exact namespace-equality proof and concurrent CLOSED Stop state, Windows portable export/catalog locking/restore, and isolated platform-specific fixtures. Native runtime regression: 136 passed plus the exact confined-container case; archive/catalog/maintenance regression: 194 passed. Preserve uncertain occupancy, archive identity checks and unsupported-host rejection. New exact-source artifacts and the PR's complete CI matrix supersede the initial integration checkpoint only when separately recorded.

- [x] Lock corrected PR runtime source `b613f380d48f7966a763d1fdaad34d71e2d86661` and verify all 260 runtime files in its source, wheel, sdist and isolated installation. Preserve the initial integration checkpoint as historical; final PR checks and deployed acceptance retain separate evidence.

- [x] Verify corrected-source compatibility metadata, package payload/rebuild/isolated installation and Files UI: 44 passed, 3 warnings in 47.88s. Exact final-head CI remains recorded on the integration PR.

- [x] Supply the native default-container CI case with trusted task-owned resolver files in a private mount namespace. All seven original native/module selectors remain present once; the exact extracted step passes locally and cleans up on success or failure. Runtime policy, host resolver files and locked application artifacts are unchanged.

- [x] Replace the native fixture's outer user/PID namespace after GitHub rejected a nested browser namespace. Use a private mount-only namespace and restore the runner identity before pytest; preserve all selectors and the locked runtime source. Syntax, argument boundaries, environment reset and cleanup pass locally. Actual privileged execution remains required in the final PR CI.

- [x] Verify the mount-only fixture on GitHub: 113 browser/native/package tests and the separate confined-container case pass on `bf94d18`. Keep the complete final-head PR matrix as the merge gate.
- [x] Correct the remaining Windows fixture boundaries without production changes: lifetime-scoped Worker directory preparation, exact-path manual service metadata and completed real heartbeat samples. The same dependency model changes from 19 failed to 19 passed; all 90 affected tests and independent correctness/Code Simplifier review pass. Native Windows confirmation remains in final PR CI.

## Camoufox persistent SOCKS5 (2026-12-17)

- [x] Reproduce the missing context credentials, supply them before restoring tabs and verify the patched helper with an isolated persistent browser on Datalix.
- [ ] Roll out the new FoxProfile revision through the normal release process and recheck a manual profile after restart. Preserve any active manual work.

## Viewer OS screen tiers

- [x] Group supported Camoufox screens by width alone and offer Small by default on Windows, Linux and macOS. Keep the selected width and height together.

- [ ] On each fpgen update, verify the stopped-profile exact-size pools still match pinned fpgen data (Windows 44, Linux 21, macOS 19), and update the documented counts only with evidence.
- [ ] Verify PageUp/PageDown in live Chrome Viewer; current verification covers isolated Camoufox only.

- [x] Merge upstream FoxProfile 2.6.0 (801fa63) with the protected panel and native download path.

- [x] Add profile-to-device text copying in the standard Viewer and verify private X11 clipboard reads, selection, CSRF, access revocation and preview cleanup.

- [x] Verify new Linux, Windows and macOS profiles on Datalix across two launches each, including saved file stability and page-visible version, platform and dimensions.

- [x] Verify native Viewer page scrolling and shared Myuri pointer coordinates across tab switches, wheel input and Page Down.

- [x] Add per-profile reverse vertical scrolling for Viewer wheel and trackpad input while keeping scrollbar dragging unchanged.

- [x] Return a frame with personal Camoufox scrollbar actions and verify visible recovery after screenshot timeouts.

- [x] Keep tab selection responsive during delayed frame capture, protect stale frames from clicks and compare direct WebP capture.

- [x] Capture Viewer images directly as WebP at quality 90 and preserve the ordinary PNG screenshot API.

- [x] Verify Camoufox double, middle and right clicks, native context menu actions and stationary pointer during trackpad scrolling.

- [x] Keep noVNC open after mouse and keyboard input for both manual and context menu sessions. Return via the explicit button.
- [x] Keep live noVNC connections during transient polling errors and retry an interrupted connection up to three times with fresh sessions. Cancel on manual return.

- [x] Enable the built-in Camoucat startup check for Widevine and OpenH264 in protected profiles and verify installation on a fresh Linux profile without visiting a media site.
- [x] Seed fresh Camoucat profiles from a build-local read-only media cache and verify independent offline startup and restart.
