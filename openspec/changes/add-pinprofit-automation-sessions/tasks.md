# Tasks: сеансы автоматизации PinProfit

**Изменение:** `add-pinprofit-automation-sessions`  
**База:** `todaysday/foxprofile`, `codex/openspec-multi-user-manual-browser-workflow`, `caccfb674760bc2de1169ca57751c5296f8e8bb8`  
**Область:** только изменения Foxprofile; изменения client adapter в PinProfit выполняются в отдельном PinProfit ZIP.  
**Состояние:** только спецификация; реализация не начата, проверки не запускались.  
**Общий контракт:** [Foxprofile ↔ PinProfit contract v1](../../contracts/foxprofile-pinprofit-v1.md).  
**Переиспользование:** [reuse.md](reuse.md). Все проверки ниже предложены и **NOT RUN**.

## Срез 1 — Фиксация runtime и миграция extension DB

- [ ] 1.1 Обновить Foxprofile `pyproject.toml`, runtime requirements, CI Python matrix и deployment images для Python `>=3.11` (первый общий runtime 3.12), `playwright==1.62.0` и driver `1.62.0`. Зафиксировать owner-side Camoufox/Myuri/Cursory/browser pins; client-side package pin задаётся только общим контрактом и PinProfit ZIP. Offline проверить package metadata и отказ при несовместимом owner manifest. (BR-03)
- [ ] 1.2 Добавить versioned migration и конкретный DAO в существующий `ExtensionDatabase` для session/idempotency записей и внутренних одноразовых relay grants. Секреты хранить только в виде hash; активные/uncertain owners не удалять по возрасту. Проверить миграцию с текущей схемы, ограничения, отсутствие открытых grants, duplicate request ID и 24-hour retention для terminal state. (AS-01, AS-03, AR-02)

## Срез 2 — Durable lease и допуск точного run

- [ ] 2.1 Расширить текущий Master admission так, чтобы claim `(service identity, request_id, profile_id)` и существующая capacity/run reservation фиксировались атомарно до любого browser/process/Worker эффекта. Отклонять не-Camoufox, активный run, manual/helper use, sync/recovery, unknown liveness и изменившуюся profile identity. Проверить гонку двух независимых API callers: максимум один session/run; сбой до spawn освобождает только неclaimed reservation. (AS-01, AS-02)
- [ ] 2.2 Подключить создание/чтение/renew/stop session к `ProtectedApplication`, `RuntimeCoordinator`, `DistributedCoordinator`, `RuntimeSupervisor`, `CapacityLedger` и существующему Worker clean-save/recovery. На всех переходах проверять точную run и owner tuple. Проверить, что timeout, restart, unknown liveness, stale generation и неуспешный save сохраняют ownership; возраст записи не разблокирует профиль. (AS-02, AS-04)

## Срез 3 — Master service API и переходы состояний

- [ ] 3.1 Добавить четыре route контракта: idempotent POST, read-only GET, owner renew и exact-session DELETE. Требовать текущую service bearer authentication; не выдавать private owner endpoint, Worker metadata или credentials. Проверить retention, request/profile mismatch conflict, запрет без auth, privacy filtering и то, что повторный DELETE не останавливает более новый run. (AS-03)
- [ ] 3.2 Реализовать `starting → ready → attached → stopping → closed`, `recovering` для неопределённого владения и `failed` только до живого процесса или после подтверждённой очистки. Соблюдать 60-секундное окно первого attach, renew каждые 10 секунд, TTL 30 секунд, отсутствие reconnect/handoff, обычный exact-run cleanup/save. Проверить управляемыми часами каждый boundary и варианты сбоя до/после spawn. (AS-03, AS-04)
- [ ] 3.3 Установить один durable lease gate на общей `ProtectedApplication`/runtime admission границе для всех конфликтующих входов: normal/direct-service, REST API, MCP и UI start/control; `PageController`; manual/noVNC acquisition и input; stopped-profile cookie/fingerprint helpers; config/data mutation; competing sync/recovery. Оставить read-only list/status, Stop principal с текущим profile access/Stop permission и exact-owner внутренние cleanup/save/sync по повторно проверенному tuple. Не держать внешний admission lock во время owned cleanup. Офлайн-проверить representative routes и гонки каждого класса. (AS-02)

## Срез 4 — Persistent browser bind на стороне владельца

- [ ] 4.1 Добавить узкий runner hook, который вызывает `context.browser.bind` только для существующего persistent context после готовности run и опускает параметры `host`/`port`, чтобы pinned Playwright выбрал Unix pipe. Endpoint передавать только trusted owner channel с точной привязкой run; не создавать дополнительный context/browser и не копировать cookies. Offline unit/source check фиксирует bind kwargs пустыми, ready-gate и fail-closed path validation; native identity остаётся task 9.1. (AR-01)
- [ ] 4.2 Сохранить существующие `HOME=/tmp`, `TMPDIR=/tmp`, точный per-run private host mount и XDG GeoIP mapping; не назначать произвольный `XDG_CACHE_HOME`. Задать umask `0077`, проверить readiness доступность writable registry `/tmp/.cache/ms-playwright/b` и private mount mode/ownership `0700`, очистить только descriptor и private temp contents exact run после proof. Не показывать данные в API/UI/Files/logs. Offline path/privacy fixtures, registry runtime check — task 9.1. (AR-05)

## Срез 5 — Master gateway и relay с владельцем на Worker

- [ ] 5.1 Добавить Master WSS gateway для `session_id` с проверкой service authority, lease и exact run перед upgrade и во время передачи. Для local run подключать только owner pipe внутри точного `private_tmp_path`; для Worker принимать только generation-bound outbound relay. Проверять доверенно сообщённый `/tmp/` path через dirfd walk с `O_DIRECTORY|O_NOFOLLOW`, `S_ISSOCK`, короткий `/proc/self/fd/<fd>/<basename>` alias и owner tuple recheck; при невозможности fail closed без TCP fallback. Запретить path/secret leakage, проверить офлайн auth, single client, revoke и traversal/symlink cases. (AR-01, AR-02, AR-04)
- [ ] 5.2 Расширить Worker agent отдельным outbound WSS data relay для Playwright Text messages к Unix pipe run. Не использовать JSON command dispatch или RFB/manual relay. Привязать к exact owner tuple и hash one-use grant; переводить WSS Text в UTF-8 JSON bytes+NUL, pipe stream инкрементально разбирать по NUL и возвращать по одному Text на record. Поддержать fragmentation/coalescing, bounded frame/queues, backpressure, oversized rejection, no payload logs и fail closed на binary/malformed data; проверить stale generation/disconnect без public Worker listener. (AR-02, AR-03)
- [ ] 5.3 Проверить offline local flow через тот же Master session contract без Worker relay: descriptor и API transitions совпадают с удалённым случаем, gateway соединяет только pipe exact run, disconnect инициирует его stop и ресурсы другого run не затрагиваются. Native socket/runtime attach оставить исключительно task 9.1. (AR-01, AR-02, AR-03)

## Срез 6 — Foxprofile fixtures клиентского контракта

- [ ] 6.1 Настроить только owner-side automation runner: передавать Camoufox `humanize=False` в automation run, не менять default для обычных run. Дескриптор должен выдавать saved `identity_os`, `input_mode=client_myuri` и поля версий, требуемые общим контрактом. Офлайн-тестами проверить launch options и безопасный descriptor; код `camoufox.humanize.attach` и его вызовы остаются в PinProfit ZIP. (BR-01, BR-02, BR-03)
- [ ] 6.2 Добавить Foxprofile-side contract fixtures для запроса, descriptor, состояний, ошибок, heartbeat/renew и API paths. Проверить fixture against contract v1 и ограничение Linux x86-64/ARM64. Эти fixtures определяют межпакетную границу; в этом change не редактировать PinProfit adapters/consumers и не запускать connected-client smoke. (AS-03, BR-02, BR-03)

## Срез 7 — Offline regression и проверки пакета

- [ ] 7.1 Добавить focused offline проверки API/DAO/capacity, shared gate через REST/MCP/direct/UI/PageController/manual/helper/config/data/sync entry points, exact Stop/owner cleanup, lifecycle, mocked bind без `host`/`port`, path parsing/dirfd contract, WSS-to-NUL pipe framing (fragmented/coalesced), bounds/privacy/stale-generation/cleanup/recovery. Выполнить их с extension/runtime regression suites и записать команды/результаты; execution-policy socket denial отмечать `BLOCKED/NOT RUN`, не подменять TCP тестом. Не обозначать source-inspected tests как пройденные. (AS-01–AS-04, AR-01–AR-05)
- [ ] 7.2 Выполнить существующие offline checks для manual-session, cookie/helper, profile persistence, `PageController` и Chrome engine против обновлённых packages. Подтвердить отсутствие регрессии в REST/MCP/status, stopped-profile helpers и обычном Chrome/Camoufox launch; tests, требующие browser binaries, отметить как пропущенные. (AS-02, AR-05, BR-03)
- [ ] 7.3 Собрать package из выбранных source pins и офлайн-проверить metadata/driver version, зависимые версии, встроенные лицензии/NOTICE и reproducible artifact manifest. На этом этапе не проверять live browser, архитектурные binary hashes или связность Worker. (BR-03)

## Срез 8 — Подготовка передачи без live runtime

- [ ] 8.1 Подготовить acceptance matrix и пустые evidence fields для Linux x86-64/ARM64: Python/wheel hashes, Playwright driver, Camoufox browser SHA-256, Myuri source-build digest, Cursory digest, native pipe bind/attach, long host path, symlink/substitution rejection, unrelated-UID denial, connected persistent-context identity и stop/save outcome. До DEPLOYMENT_AGENT только проверить форму/instructions; runtime checks остаются pending. Если `AF_UNIX` блокируется execution policy, записать `BLOCKED/NOT RUN`, без TCP fallback. (AR-01, AR-04, AR-05, BR-03)
- [ ] 8.2 Подготовить deployment-agent handoff с exact Master/Worker image revisions, runbook, dirfd/procfs native pipe path checks, owner tuple checks, recovery/rollback notes, credential handling и live acceptance cases. Offline проверить ссылки на актуальный контракт и task 9; не применять конфигурацию и не обращаться к целевым host. (AS-04, AR-01, AR-04, AR-05, BR-03)

## Срез 9 — Только live acceptance через DEPLOYMENT_AGENT

- [ ] 9.1 **DEPLOYMENT_AGENT:** на каждой поддерживаемой Linux architecture x86-64 и ARM64 применить только разрешённый тестовый runtime и выполнить реальный Camoufox beta запуск/`Browser.bind` с опущенными `host`/`port`/connected-client attach. Проверить persistent identity/cookies, Myuri client behavior по общему контракту, service-token privacy, частный writable registry, `/tmp` socket ownership, доступность длинного host path через dirfd/procfs, symlink/path substitution denial, unrelated-UID/другой-run denial, отсутствие TCP listener, stop/save и точечную cleanup. Записать hashes/версии/результаты; `EPERM`/нет procfs — `BLOCKED/NOT RUN`, без fallback. Без browser hash или несовпадения backend не принимать. (AR-01, AR-04, AR-05, BR-01–BR-03)
- [ ] 9.2 **DEPLOYMENT_AGENT:** на изолированных Master и Worker выполнить live direct attach через отдельный outbound Worker WSS-to-pipe relay, generation fencing, fragmented/coalesced pipe reads, link/pipe loss с exact-run stop, 30-секундный lease expiry, Stop разрешённым profile-access principal, save acknowledgment, Master restart и unknown-liveness recovery. Подтвердить отсутствие второго browser/run и удержание профиля до exact proof. Зафиксировать owner tuple, latency/memory и host evidence; offline suites не заменяют эту приёмку. Не выполнять публикацию в Pinterest или иной внешний account action. (AS-01–AS-04, AR-02–AR-05)
