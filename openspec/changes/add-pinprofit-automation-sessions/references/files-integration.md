# Files and automation integration

## Source and scope

This integration combines the reviewed Files branch at
`cde85e700c78fa9521d1820fac578d2753923c1b` with all ten commits from
`codex/add-pinprofit-automation-sessions` through
`01f96f94618e1e21a19edddde117a0fd82cc79b5`, including sequential Myuri typing.
The target is `codex/openspec-multi-user-manual-browser-workflow`; the user
requested a PR merge with conflicts resolved. Both original histories are retained.

The pre-integration Files and automation test/artifact receipts stay attached to
their exact original source commits. They do not certify this combined source.
Current verification is recorded below and in the compatibility register. No new
security-angle review or live deployment is included.

## Integration decisions

- Master schema **9** reconciles the independent Files and automation schemas 7/8.
  Transactional migration recognizes the existing feature family, adds the missing
  schema and preserves run identities, Files reservations/barriers, automation
  leases/grants and launch authority. Original snapshots remain available as
  `deploy/extension/schema-v8.json` (Files) and
  `deploy/extension/schema-automation-v8.json`; the current fresh schema is
  `deploy/extension/schema-v9.json`.
- New automation admission atomically stamps the exact session ID into the Files
  ownership marker. Historical automation rows are backfilled only through their
  matching run/profile/host identity. Authorized Files list/download remain
  available; competing upload/delete are blocked throughout the lease.
- Worker execution schema **2** preserves both additive feature sets, including
  retained Files ownership and revision-aware context invalidation. Deploy matched
  Master/Worker revisions; the old source checkpoints are not interchangeable.
- API composition retains both route families. The reviewed compatibility union
  contains **96 route/method entries, 111 hooks and 42 launch callsites**.
- Shutdown attempts manual/automation shutdown, exact runtime cleanup, Files
  cleanup and automation reconciliation even if a component fails. The local
  watcher waits for Files quiescence, then retains automation save-retry ownership
  until its existing proof allows release. Files retains its ten-second drain cap
  within the caller deadline.
- The Files adapter fixture implements the current Worker registry interface.
  `requirements-dev.txt` explicitly includes pytest-asyncio, required by four
  existing asynchronous Files HTTP tests and clean CI installations.
- Requirements retain Python >=3.11 (initial runtime 3.12), Playwright 1.62.0,
  Camoufox 0.5.10b2 and the pinned Myuri/Cursory inputs. Ordinary text entry keeps
  sequential Myuri typing; automation owner humanization remains disabled for
  the client-owned input contract. Native Downloads and Myuri composition were
  exercised together with real Python adapters and controlled driver doubles.

## Initial combined offline verification

Locked combined runtime source: **`fdc0aba4c0315778521e7bde571e5d33abc8f3b2`**, tree
`73ac9a90ebc240343ce550696066fecea370af6e`. The following evidence commit changes metadata only.

**2168 passed, 67 skipped, 24 deselected, 11 warnings in 361.66s (0:06:01)**. Ruff check/format passes for 312 Python files, all three JavaScript
modules pass syntax checks, both OpenSpec changes pass strict validation, and the
compatibility gate plus all four deliberate-drift rehearsals pass. Independent
storage/runtime selections passed 123/189 tests; corrected adapter/shutdown selection
passed 45. Focused selections overlap the full suite and are not added together.

All **260 runtime payload files** match the exact git archive, wheel,
sdist and isolated installed package. Source date epoch: `1796012042`.

| Distribution | SHA-256 |
|---|---|
| `foxprofile-2.4.1-py3-none-any.whl` | `dd136b712d0befa7d32b8c89cc7dc77840a29d4d4d06c34df5f73fbe06e4309d` |
| `foxprofile-2.4.1.tar.gz` | `180b781d92fbcab3281776d72ced88c49b1412c1c5eeb4b3592ea4ef77b6948b` |

[Structured verification](files-integration-verification.json) records command/log
hashes, environment scope and the separate final metadata check. The [artifact
manifest](../../../../deploy/extension/files-automation-artifacts.json) belongs to
this exact runtime commit. A later revision with packaged metadata is a distinct
artifact input. Previous source checkpoints do not certify the merged source.

The dedicated test environment uses Python 3.12.14, Camoufox 0.5.10b2,
Playwright 1.62.0, Myuri 5.1.0 and Cursory 2.1.0. The Camoufox and Myuri wheels
were verified against `deploy/automation/package-pins.json` before installation.
Other dependencies are observed test inputs; no native browser acceptance is implied.

Final locked metadata/package/UI selection: **44 passed, 3 warnings in 47.37s**. All 50 relative
documentation links resolve. Only receipt fields and documentation changed after
this selection; runtime/test source is unchanged.

## PR CI corrections

The first [PR CI run](https://github.com/todaysday/foxprofile/actions/runs/46352695810)
exercised additional Chromium/native and Windows/macOS cases. Its findings produced
the following corrections after the initial runtime checkpoint above:

- Native cleanup excludes an unreadable namespace symlink only after valid,
  single-entry `NSpid` rows prove that the candidate and service share the current
  namespace, already excluded as the target. Ambiguous, nested or unavailable
  evidence retains uncertain occupancy. Stop rechecks the exact durable CLOSED
  state when its probe races with completed cleanup.
- Windows portable export uses fresh path metadata to retain regular profile
  files. Catalog locking no longer touches another owner's locked byte before
  acquisition. Restore publishes into a rechecked empty destination without
  replacing concurrently created contents.
- Tests use explicit simulated Worker/platform inputs where native filesystem
  behavior is unrelated to their contract. Actual directory-FD and namespace
  cases retain their native prerequisites. UI timestamp setup runs before login;
  noVNC integrity uses portable manifest paths and exact vendored checkout bytes.

The runtime regression passed **136 cases**, plus the exact confined-container
case. The archive/catalog/maintenance regression passed **194 cases**. Independent
correctness and Code Simplifier reviews cover the production corrections. These
focused checks do not relabel the initial full-suite or artifact receipts. The
following evidence checkpoint records the corrected source and distributions;
the PR must pass its complete CI matrix before merge. Live acceptance stays open.

## Corrected source and distributions

The current locked runtime source is **`b613f380d48f7966a763d1fdaad34d71e2d86661`**,
tree `f30942716f2b3287ca79e6812f97e1c3fc9f784b`. All **260 runtime files** match the
exact source archive, wheel, sdist and isolated installation. Source date epoch:
`1796013976`. The following evidence commit changes metadata only.

| Distribution | SHA-256 |
|---|---|
| `foxprofile-2.4.1-py3-none-any.whl` | `e37859676667cbf61be13e8dba4f1faa60fa25fdaa0a4e83a6ab53bbb264e781` |
| `foxprofile-2.4.1.tar.gz` | `73a2da6c1ca62268eb5252e1a9dd85cbf46fef6aa5b799645c4112958bc49317` |

Use the current [artifact manifest](../../../../deploy/extension/files-automation-artifacts.json)
and [verification record](files-integration-verification.json). The initial full
suite and package receipts above are historical; their exact identities are
retained in the structured record and compatibility history. The corrected source
has [its own CI run](https://github.com/todaysday/foxprofile/actions/runs/46355359833);
[PR checks](https://github.com/todaysday/foxprofile/pull/1/checks) identify the final
head and complete platform matrix. These results remain separate from deployed
Camoufox/Myuri and two-host acceptance.

The native default-container CI step provides task-owned read-only resolver files
in a private mount-only namespace, because hosted-runner resolver ownership can
fail the runtime's existing trust prerequisite. All original native/module
selectors remain present once. This CI fixture changes no application code,
confinement policy, host resolver file or locked application artifact.
The first outer user/PID namespace fixture passed locally, but GitHub rejected
the production browser's nested user namespace. The revised setup creates only
a private mount namespace and restores the original runner UID, GID, groups and
home before pytest. The selected Python and its library path are passed explicitly.
Shell syntax, quoting, environment reset and selection were checked locally.
The [GitHub native job](https://github.com/todaysday/foxprofile/actions/runs/46357574366/job/141645145426)
then passed on `bf94d1829589b3c5a917932a20ae9d3024873709`: 113 browser/native/package
cases and the separate confined-container case. This establishes the mount-only
fixture on the hosted runner; the complete final-head matrix remains the PR gate.

The remaining 19 Windows failures in the corrected-source run had fixture causes.
Six Worker lifecycle tests now retain their explicit directory-preparation fixture
after construction; the manual-admission helper models private metadata only for
its exact temporary service directory. Malformed-proof tests consume a completed
future containing the real inventory sample, independently of the 10 ms sampling
deadline. Existing slow-sampler tests retain real asynchronous execution.
The same dependency model reproduced all 19 failures before these edits and passed
all 19 afterward; all 90 tests in the six affected modules passed. An independent
correctness and Code Simplifier review passed. No production code, assertion,
skip or timeout budget changed. Actual Windows results remain recorded in the
final PR checks, separately from this local dependency model.

Final corrected-source metadata/package/UI verification: **44 passed, 3 warnings in 47.88s**.
Only receipt fields and documentation were filled afterward.

## Remaining deployment acceptance

Files task 5.4/slice 9, automation tasks 9.1/9.2, the attachment-target CC26
observation and installed-nginx checks remain with `DEPLOYMENT_AGENT`. The exact
Camoufox package pin is now implemented and checked offline; CC37 still requires
actual owner/client deployment identities, architecture-specific browser hashes
and native behavior. Both OpenSpec changes remain unarchived.

Before live acceptance, select this locked runtime source and its matching
distributions, or rebuild another selected combined revision and record new
hashes. Install matched Master/Worker packages.
Retain application, environment, catalog/profile and schema-9 backups from the
same recovery point. Rollback restores the matched snapshot; an older application
must not open the upgraded schema. Never discard uncertain ownership to permit
an upgrade or rollback.

Use [automation acceptance](../../../../docs/AUTOMATION_ACCEPTANCE.md) and the
[Files native matrix](../../add-profile-file-exchange/references/implementation-handoff.md).
The shared contract is byte-identical in both parent commits and the combined
source: SHA-256 `5139d0f498340c581be0dd3d4b69fd82ef4f0bed80efd52aee84b490b40facf6`.
The existing original-ZIP contract identity remains valid.
