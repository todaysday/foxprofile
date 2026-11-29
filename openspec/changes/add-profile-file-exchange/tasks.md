# Задачи реализации

`reuse.md` фиксирует выбранные reuse boundaries и pinned Playwright seam. Ниже — один dependency-ordered план. Чекбоксы отражают реализацию и offline-проверки; отдельные native/live результаты записывает DEPLOYMENT_AGENT. Слайсы 1–8 выполняет `IMPLEMENTATION_AGENT` с offline/CI проверкой; слайс 9 выполняет отдельный `DEPLOYMENT_AGENT`.

## Slice 1 — Путь Files и lifecycle профиля (`PFE-001`, `PFE-008`)

- [x] 1.1 Добавить server-side resolver единственного `Downloads` под действительным local profile root и Worker run root. Resolver берёт пути из текущего canonical profile/run/mount descriptor, не принимает путь или mount alias клиента и использует фактический mounted basename для `/profile/<basename>/Downloads`.
- [x] 1.2 Создавать и открывать root/leaf без symlink-following; ограничить доступ обычными файлами. Не вводить новый browser mount, Downloads sidecar, скрытую миграцию или persistent temp.
- [x] 1.3 Сохранить существующую profile snapshot/return selection и её 512 MiB compressed, 2 GiB expanded, 100 000 member guards, включая обычное сохранение native `.part`/`.crdownload` partial state по текущим правилам. Фильтровать распознанные partial/companion entries только в Files list/get/delete внутри `Downloads`; не удалять их и не добавлять snapshot cleanup. Private Files staging остаётся вне `Downloads` и очищается после подтверждённого close/unlink. Если stop не доказал quiescence за 10 seconds, оставить run `recovering`/занятым и не начинать snapshot.
- [x] 1.4 Добавить focused local/Worker fixture checks для root mapping, profile-name/run-id различия, symlinked root/leaf, неизменной snapshot selection с partial state и reopen после clean receipt. Проверка: C1, C2, C4, C9, C17.

## Slice 2 — Авторизованный Files API и bounded metadata (`PFE-002`, `PFE-003`, `PFE-004`)

- [x] 2.1 Подключить routes `/api/v1/ext/profiles/{profile_id}/files` к существующим personal principal, profile auth, exact-origin/session CSRF и current active-run lookup. Запретить service principal. Сохранять разрешённые list/download и busy upload/delete при automation lease.
- [x] 2.2 Initial scope-free list выдаёт opaque stateless SHA-256 `run_scope` exact server-owned tuple и повторно проверяет tuple после чтения. Каждый later list/action требует scope: refresh query; upload/delete `X-Foxprofile-Run-Scope`; download GET query `run_scope` + `entry_version`. Scope не auth/capability; personal cookie и profile ACL обязательны на каждом запросе.
- [x] 2.3 Реализовать плоский list с `name`, `size_bytes`, UTC `modified_at`, `entry_version` bound к `(run_scope, device, inode, size, mtime_ns, ctime_ns)`, плюс `{run_scope, items, limits}`. Проверить UTF-8 basename, control/separator/reserved partial rejection, regular file only, no-follow descriptors, revalidation до/после effects, 16 MiB bound и `413 folder_too_large` без truncation.
- [x] 2.4 Проверить delayed action после same-profile stop/restart при неизменённом stat, remote generation change, post-async stale rejection, CSRF/auth/profile isolation/lease, invalid-name, symlink/special-file, partial entry и large list. Old scope даёт `409 stale_run`; no automatic refresh/retry. Проверка: C2–C5, C12, C13.

## Slice 3 — Локальный raw upload/download/delete (`PFE-005`, `PFE-006`, `PFE-009`)

- [x] 3.1 Реализовать raw `application/octet-stream` upload с incremental byte count и временным файлом `0600` в приватной per-run/staging area `0700`, не видимым и не считающимся опубликованным entry в `Downloads`. На подтверждённый stop/abort/error закрывать поток и удалять private temp; native browser partials не очищать.
- [x] 3.2 Опубликовать завершённый upload атомарно и no-clobber. `409 file_exists`; не применять `os.replace` для финального пользовательского имени и не генерировать скрытое новое имя.
- [x] 3.3 Реализовать attachment download из safe-open FD (`no-store`, octet-stream, safe Content-Disposition) с query `run_scope` + `entry_version`; delete принимает scope header + `If-Match` и делает descriptor-relative unlink/version recheck. Local download отдаёт исходный FD. Не заявлять CAS против independent browser writer.
- [x] 3.4 Ввести 100 MiB/upload, 256 MiB folder admission, 1 upload/profile, 2 GiB per download, 2 GiB Master-wide staging reservation и четыре logical transfer permits. Atomically резервировать expected bytes до body/source; unknown upload reserves 100 MiB; hard-count bytes. Удерживать bytes для active/completed-undelivered stages до close+unlink; использовать `413` cap, `429` budget/concurrency, `507` storage errors.
- [x] 3.5 Добавить focused checks для collision/no-clobber, hash roundtrip, stale scope/entry, abort cleanup, cancel immediately after final commit but before `201` (committed file remains complete; retry cannot overwrite), unknown-length cap, 256 MiB folder, 2 GiB download rejection, parallel stage budget, logical permit reuse, ENOSPC и held reservation пока handles/temp не удалены. Проверка: C4–C7, C13–C16.

## Slice 4 — Worker file operations и exact capability (`PFE-007`, `PFE-008`, `PFE-009`)

- [x] 4.1 Добавить bounded Worker metadata/control operations к существующим MasterWorkerHub/WorkerAgent с проверкой точного `(profile_id, run_id, worker_id, worker_boot_id, connection_generation)`. Не менять operation scope profile-sync grant.
- [x] 4.2 Передавать байты только через существующий Master HTTPS service и outbound Worker GET/POST. Создать отдельный короткоживущий hash-only one-use file capability, bound к actor/profile/run/worker/boot/generation/action/filename/expected length+digest, если известны. Worker listener, binary WSS/RFB, base64 и generic job broker запрещены.
- [x] 4.3 Поддержать Worker-pulled upload из Master private staging; Worker partial ≤100 MiB, disk preflight до GET. Для download не создавать Worker temp copy: открыть safe source FD, проверить expected entry/scope, вычислить length+digest с того же FD, rewind и POST напрямую в Master reserved private staging. Recheck source после чтения; Master сверяет hard cap/count/digest/scope до client headers, затем отдаёт из stage FD. Изменённый source — `412`, без delivery и path reopen.
- [x] 4.4 Сделать четыре permits логическими: одна user operation владеет permit/reservation для последовательных client/Worker legs; legs наследуют deadline/byte state и не захватывают второй permit. Defaults: first-claim 300s; connect 10s, idle 30s, total 900s; timeout отменяет обе стороны, budget release ждёт quiescence. Scope/authority проверяется до commit/delivery.
- [x] 4.5 Stop coordinator закрывает Files admission, отменяет transfers и одновременно начинает existing exact browser stop; drain grace 10s, no DB locks. Если handles/writes не quiescent — keep run `recovering`/occupied, no snapshot/cleanup claim до proof. Сохранить run ownership и исходные Worker data при failed return.
- [x] 4.6 Добавить focused Worker/Master checks для actor/profile/run, capability replay/expiry, stale scope/generation, changed digest, direct-FD streaming, Worker temp cap, aggregate reservations, logical permits, deadlines/abort budget release, lost ACK и 10-second blocked stop. Проверка: C2, C5–C9, C13–C17.

## Slice 5 — Native downloads для persistent profiles (`NPD-001`, `NPD-002`)

- [x] 5.1 Настроить Firefox/Camoufox prefs и Chromium `download.default_directory` на browser-visible confined path `/profile/<actual-mounted-profile-basename>/Downloads`; никогда не передавать host path. Для Chromium merge-ить existing `Preferences` без потери user/persona values.
- [x] 5.2 Добавить один local exact-version-guarded helper для Playwright Python/driver `1.62.0`: использовать `_browser_type.py:107-175` `launch_persistent_context` и `:299-330` preparation, выполнить штатную подготовку и до protocol launch менять только prepared `acceptDownloads` на `internal-browser-default`. Сохранить Camoufox options, fingerprint/proxy/env и return wiring. Без monkeypatch, fork, listener, `save_as`, watcher или `downloads_path` managed artifacts.
- [x] 5.3 Добавить offline launch-contract tests для обеих engine config, merge existing Chromium prefs, enum shape, version mismatch fail-closed и сохранённых launch options. Проверка: C1, C10.
- [ ] 5.4 Зафиксировать native binary version/hash и подготовить живую проверку suggested filename, обычного browser Downloads UI, передачи тех же байтов в Files, обычного prompt behavior и clean stop/reopen. Не отмечать этот acceptance выполненным без реального бинарного прогона отдельного deployment slice. Проверка: C10.

**5.4:** Offline preparation and package/driver identities are complete. Actual deployed browser binary versions/hashes and native execution remain assigned to slice 9.1–9.2, as requested by the user; this checkbox stays open.

## Slice 6 — Общая панель Browser UI/noVNC (`PFUI-001`, `PFUI-002`, `PFUI-003`)

- [ ] 6.1 Создать одну небольшую `panel-files.js` и нужные styles, подключённые к существующему Browser UI extension и Foxprofile noVNC wrapper. Подключить raw-body `application/octet-stream` seam через существующий personal cookie/CSRF request closure; не менять существующие JSON requests.
- [ ] 6.2 Показывать имя/размер/дату и ручной Refresh, Upload/drop-to-panel, Download и Delete confirmation; показывать limits. Закреплять view `run_scope`: refresh query, upload/delete scope header, delete `If-Match`, download anchor query (не JS Blob). Выводить basename как untrusted через `textContent`/escaping и URL-encode отдельного path segment.
- [ ] 6.3 Сохранить обычный picker через текущий Camoufox noVNC dialog. Не расширять Chrome noVNC, не автоматизировать picker и не отправлять drop на сайт. Close/switch увеличивает view-generation, отменяет requests, очищает view; поздние ответы discard. `409 stale_run` очищает list/scope и требует явного close/open; no auto-refresh/retry. Files не меняют Downloads.
- [ ] 6.4 Добавить и проверить все Files labels/messages на английском и вьетнамском, обновить соответствующие bilingual changelog sections. Не добавлять file polling/watcher/WebSocket/notification.
- [ ] 6.5 Добавить UI contract checks для shared endpoint, scope query/headers, manual refresh, limits, empty/error state, confirm delete, drop scope, close/switch generation discard, stale_run и markup-like filename escaping. Проверка: C3, C11, C13, C17.

## Slice 7 — Интеграционная offline-проверка (`PFE-001`–`PFE-009`, `NPD-001`–`NPD-002`, `PFUI-001`–`PFUI-003`)

- [ ] 7.1 Пройти traceability table в `design.md`; проверить local и Worker path, два пользователя/два профиля, все HTTP error bounds, native prefs seams, UI parity, partial filters, stop/reopen и noVNC non-interference. Сохранить focused regression output и выполнить проектные lint/pytest/check commands, разрешённые базовой инструкцией.
- [ ] 7.2 Выполнить проектный OpenSpec strict validation командой, соответствующей текущему `OPENSPEC_PACKAGE_README.md`, и проверить ссылки внутри пакета/общий контракт. Не включать в report несделанные browser/live acceptance как pass.
- [ ] 7.3 Сверить package artifacts с фактическим candidate commit, записать dependency/binary hashes, результаты тестов и ясный список остающихся native/live gates. Ни одна Files capability не объявляется реализованной только по структуре OpenSpec.

## Slice 8 — Handoff для приёмки

- [ ] 8.1 Подготовить `IMPLEMENTATION_AGENT` handoff с изменёнными source paths, exact commit/dependencies, offline test commands/results, release artifact identity, open snapshot/recovery limitations и отдельной native test matrix.
- [ ] 8.2 Проверить, что общий контракт и его версия совпадают между ZIP; выделить бинарные/двуххостовые проверки, требующие собственника целевого окружения. Оставить slice 9 unchecked.

## Slice 9 — DEPLOYMENT_AGENT: native и live acceptance

- [ ] 9.1 На выбранных действующих protected Linux Master/Worker x86-64 и ARM64 проверить точные runtime/browser/driver versions и hashes, worker routing и file grants; ограничить данные теста synthetic files/users/profiles.
- [ ] 9.2 Реальным Camoufox и существующим Chromium binary проверить оба направления, natural file picker, обычный browser download name/UI, хэш байтов, manual refresh, clean stop/reopen, two-user/profile isolation, UI in Browser UI/noVNC, transfer abort/collision/quota и отказ старого owner после Worker change.
- [ ] 9.3 Проверить отказ и восстановление при полном диске, Worker loss и failed profile snapshot; сохранить только фактически наблюдавшиеся результаты и не обещать возврат неподтверждённых байтов. Сверить release/source hashes и оставить все неизвестные эффекты в общей repo-level TODO перед live acceptance.

## Фокус проверок

Эти IDs используются в `design.md` traceability matrix; все новые checks должны быть написаны в соответствующих task slices и остаются **NOT RUN** на этапе предложения.

| ID | Проверка |
|---|---|
| C1 | Local and Worker browser mount resolves to the same Files folder, including native picker read of uploaded file; root names differ correctly from profile ID/run alias. |
| C2 | Two users/profiles and local/Worker owners cannot cross-read, cross-write, retarget old run, or access another actor's path. |
| C3 | Personal cookie auth, exact-origin/session CSRF, status while automation lease is held, and busy mutations. |
| C4 | Invalid UTF-8/path names, traversal/separator, symlink/special file, browser partial suffix, private temp visibility and cleanup. |
| C5 | List-version revalidation for stale get/delete; observable changes return stale without outside-root access; known partial refuses list/get/delete. |
| C6 | Upload collision returns `409` with no overwrite; complete stream hash; interrupted pre-commit upload never publishes; cancellation after commit but before `201` leaves the complete entry and retry cannot overwrite it. |
| C7 | 100 MiB upload, 256 MiB aggregate admission, one upload/profile, four transfer/Master, explicit 413/429/507 and temp cleanup. |
| C8 | Worker-bound one-use capability covers actor/profile/run/worker/boot/generation/operation/name/size/digest; replay/old generation/lost ACK never retarget or overwrite. |
| C9 | Stop cancels/drains Files operations before snapshot; existing profile selection preserves regular native partial state; clean return/reopen includes committed Files; failed save/lost Worker retains existing uncertainty and makes no recovery claim. |
| C10 | Native browser launch for both engines uses same folder, ordinary filename/Downloads UI is retained, no app-side interception occurs, and the file remains available after panel close and clean stop/reopen. |
| C11 | One panel works in Browser UI and current Camoufox noVNC view, uses manual refresh and only Files drop, has EN/VI labels, and profile switch cancels stale view without deleting files. |
| C12 | Metadata over the existing 16 MiB limit returns explicit `folder_too_large`, never silent partial list or unbounded JSON. |
| C13 | Delayed action after same-profile stop/restart with unchanged stat and old remote generation return `409 stale_run`; no operation auto-retargets; attachment link uses scope/version query and cookie auth. |
| C14 | Download over 2 GiB is rejected before source read; parallel reservations stay within 2 GiB Master budget; retained stages remain charged until close/unlink; busy returns `429`, disk error `507`. |
| C15 | Worker hashes and streams from the same safe source FD to Master staging without Worker copy; changed source/digest returns `412` before delivery; client response uses verified stage FD. |
| C16 | Four permits count logical operations across sequential legs; claim TTL 300s, connect 10s, idle 30s and total 900s deadlines cancel both legs and hold budgets until confirmed cleanup. |
| C17 | Stop starts exact browser stop while Files drains for 10s without DB locks; unresolved handles keep run occupied with no snapshot/cleanup claim; UI discards old views and safely renders markup-like names. |
