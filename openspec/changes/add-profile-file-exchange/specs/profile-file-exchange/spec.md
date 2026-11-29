# Profile File Exchange

## Purpose

Задать безопасный ручной API для файлов одной активной сессии Foxprofile, общей папки браузерных и пользовательских файлов, точного Worker routing и правил сохранения/восстановления.

## ADDED Requirements

### Requirement: PFE-001 — Единая папка внутри фактического profile root

Files SHALL использовать одну `Downloads` папку внутри trusted root активного local или Worker run. Master derives путь и browser mount basename из current descriptor; клиент не задаёт их. Root и entries используют Linux rooted no-follow доступ в protected runtime x86-64/ARM64.

#### Scenario: Локальный путь использует каталог профиля, а не ID

- **WHEN** пользователь открывает Files для локального профиля, у которого отображаемое имя отличается от canonical profile ID
- **THEN** Master разрешает только `data_dir/<validated-profile-name>/Downloads`
- **AND** браузер обращается к соответствующему mounted `/profile/<actual-basename>/Downloads`
- **AND** ни имя из клиентского запроса, ни canonical ID не заменяет проверенный host path.

#### Scenario: Worker path использует run ID только как локальный alias

- **WHEN** тот же профиль запущен на Worker с `run_id`, отличным от `profile_id`
- **THEN** Master адресует Files operation Worker, назначенному этому точному run
- **AND** Worker разрешает `state_dir/profiles/<run_id>/Downloads` и browser-visible mount `/profile/<actual-mounted-profile-basename>/Downloads`
- **AND** пользователь видит тот же логический Files каталог без отправки Worker filesystem path клиенту.

#### Scenario: Символическая ссылка на корне

- **WHEN** профильная папка или leaf `Downloads` заменена на symlink
- **THEN** Files operation отказывает безопасным файловым кодом
- **AND** target symlink не читается, не изменяется и не попадает в snapshot как Files.

### Requirement: PFE-002 — Персональная авторизация и pinned run scope

Каждый Files request SHALL требовать действующую personal session, право на profile и текущий run scope. Mutations используют существующую CSRF защиту; service principal запрещён. Во время automation lease разрешены list/download, upload/delete возвращают `409 profile_busy`.

#### Scenario: Неавторизованный или чужой пользователь

- **WHEN** запрос пришёл без текущей personal session, service credential, или пользователь не имеет права на профиль
- **THEN** Master отклоняет запрос существующими auth/authorization статусами
- **AND** операция не раскрывает имя, размер, Worker ID или содержимое чужих файлов.

#### Scenario: Mutation без CSRF

- **WHEN** cookie-authenticated client вызывает upload или delete без валидного session-bound CSRF token и точного Origin
- **THEN** Master отклоняет mutation до filesystem side effect.

#### Scenario: Automation lease разрешает только чтение

- **WHEN** у текущего профиля активен automation lease
- **THEN** авторизованный пользователь может list и download текущего профиля
- **AND** upload/delete получают `409 profile_busy`
- **AND** никакой Files action не отзывает lease и не меняет её владельца.

#### Scenario: Отложенное действие после stop/restart того же профиля

- **WHEN** действие из старого Files view приходит после stop/restart того же профиля, даже если pathname и stat файла не изменились
- **THEN** Master сравнивает переданный `run_scope` с текущей server-owned tuple до side effect и после async результата
- **AND** возвращает `409 stale_run`, не применяет действие к новому run и не обновляет scope автоматически.

#### Scenario: Удалённый Worker сменил generation

- **WHEN** run остаётся тем же, но remote connection generation, Worker boot или exact owner tuple изменилась после открытия списка
- **THEN** любое действие со старым `run_scope` получает `409 stale_run`
- **AND** операция не reroute-ится на новую generation; пользователь должен явно заново открыть Files.

#### Scenario: Worker owner неизвестен или профиль не запущен

- **WHEN** текущий run остановлен, находится в recovery/неопределённом состоянии или его Worker ownership устарел
- **THEN** Files API не перенаправляет запрос на другой run
- **AND** возвращает ограниченную недоступность текущей сессии без открытия старого или нового host path.

### Requirement: PFE-003 — Плоский и ограниченный metadata list

List SHALL возвращать готовые flat files, их `entry_version` и opaque `run_scope`. Initial open не передаёт scope; refresh передаёт его как query. Ответ ограничен 16 MiB и ручным обновлением.

#### Scenario: Начальное открытие и последующий refresh

- **WHEN** пользователь открывает Files без предыдущего view
- **THEN** initial `GET` без `run_scope` разрешает текущий RUNNING run и возвращает `{run_scope, items, limits}` после повторной проверки exact owner tuple
- **AND** каждый ручной refresh передаёт выданный scope как `?run_scope=<fingerprint>` и сохраняет его только при совпадении.

#### Scenario: Список содержит только разрешённые файлы

- **WHEN** авторизованный пользователь открывает Files текущего run
- **THEN** каждый item содержит UTF-8 `name`, `size_bytes`, UTC `modified_at` и `entry_version`
- **AND** список не содержит подпапок, symlink, special files или распознанных browser partials.

#### Scenario: List limits отражает текущую политику

- **WHEN** list успешно завершён
- **THEN** `limits` содержит текущие `max_upload_bytes`, `max_profile_upload_bytes`, `max_download_bytes`, upload concurrency и доступные Files transfer/staging limits для UI
- **AND** response metadata включает `run_scope` и укладывается в 16 MiB.

#### Scenario: Слишком большой список

- **WHEN** serialized metadata для папки превышает 16 MiB
- **THEN** Files API отвечает явным `413 folder_too_large`
- **AND** не возвращает частичный список и не строит неограниченный JSON object.

#### Scenario: Refresh со старым scope

- **WHEN** ручной refresh со старым `run_scope` приходит после stop/restart или смены remote generation
- **THEN** API отвечает `409 stale_run`
- **AND** API и UI не получают новую scope автоматически; требуется явное повторное открытие.

### Requirement: PFE-004 — Безопасные имена, корень и observed entry version

Имена SHALL быть UTF-8 basenames; операции используют rooted no-follow descriptors и только regular files. `entry_version` связан с `run_scope` и stat identity; download передаёт версию в query, delete — через `If-Match`.

#### Scenario: Traversal или специальное имя

- **WHEN** клиент указывает `../secret`, `/etc/passwd`, percent-decoded separator, управляющий символ или зарезервированное partial имя
- **THEN** API отклоняет basename до открытия file entry
- **AND** не читает и не изменяет объект за пределами Downloads.

#### Scenario: Symlink или специальный entry внутри папки

- **WHEN** в Downloads есть symlink, FIFO, socket, device или entry с невалидным именем
- **THEN** list не выдаёт его как готовый файл, а get/delete отказывают без следования link или открытия special object.

#### Scenario: Entry изменён после list

- **WHEN** размер/mtime/ctime/inode entry отличается от `entry_version`, полученной клиентом
- **THEN** GET с `entry_version` query или DELETE с `If-Match` возвращает `412 stale_entry`
- **AND** UI просит вручную обновить список и не повторяет операцию автоматически.

#### Scenario: Browser оставил известную частичную загрузку

- **WHEN** папка `Downloads` содержит Firefox `.part`, Chromium `.crdownload` или распознаваемый companion entry незаконченного download
- **THEN** list/get/delete не представляет его как готовый файл
- **AND** фильтр действует только в Files API внутри `Downloads`; existing profile snapshot selection остаётся неизменной и может сохранить эти regular-file partial states по обычным правилам
- **AND** Files не удаляет native partial/companion entries и не добавляет для них snapshot cleanup policy.

#### Scenario: Browser меняет файл во время обслуживания Files

- **WHEN** browser process меняет regular file независимо от Files API между проверками
- **THEN** Files API сообщает об изменении, если оно замечено следующей проверкой
- **AND** API locks не объявляются глобальной блокировкой browser writer или атомарной CAS-гарантией.

### Requirement: PFE-005 — Потоковая публикация upload без перезаписи

Upload SHALL принимать raw octet stream в private `0700`/`0600` staging и публиковать no-clobber. Defaults: 100 MiB/file, 256 MiB folder admission, один upload/profile. Master reserves bytes before admission; limits and cleanup apply across client and Worker legs.

#### Scenario: Полная загрузка создаёт файл

- **WHEN** личный авторизованный пользователь отправляет raw body в допустимую новую UTF-8 basename с текущим `X-Foxprofile-Run-Scope`
- **THEN** API резервирует длину до приёма, считает фактические байты во время stream и проверяет scope перед публикацией
- **AND** атомарно создаёт полностью записанный regular file с исходным именем и возвращает `201` с метаданными.

#### Scenario: Неизвестная длина upload

- **WHEN** upload не содержит валидного `Content-Length`
- **THEN** Master резервирует максимум 100 MiB до body и применяет hard byte-count cap
- **AND** оставшаяся ёмкость уменьшается только после удаления staging и закрытия принадлежащих ему handles.

#### Scenario: Имя уже занято

- **WHEN** конечное имя уже есть в Downloads к моменту публикации
- **THEN** API возвращает `409 file_exists`
- **AND** оставляет существующее содержимое байт-в-байт нетронутым и очищает private temp до освобождения его reservation.

#### Scenario: Клиент отменяет запрос после commit до ответа 201

- **WHEN** no-clobber публикация завершена, но клиент отменяет запрос до получения `201`
- **THEN** полностью опубликованный файл остаётся готовым entry; cleanup не удаляет его и не представляет как partial
- **AND** следующий ручной list показывает entry, а повторный upload не перезаписывает его и получает `409 file_exists`.

#### Scenario: Тело превышает upload cap или folder admission

- **WHEN** body больше 100 MiB либо observed regular file bytes плюс upload превышает 256 MiB при commit-check
- **THEN** API возвращает `413 upload_too_large` или `413 folder_quota`
- **AND** не публикует имя, закрывает handles и удаляет незавершённый staging file.

#### Scenario: Клиент прервал передачу или закончилось место

- **WHEN** stream оборвался, deadline истёк или storage отказал до финального commit
- **THEN** API возвращает transport/`504 transfer_timeout`/`507 insufficient_storage` до headers либо обрывает response после headers
- **AND** очищает private Files staging отдельно от `Downloads`; temp не становится готовым Files entry, а reservation/permit остаются заняты до подтверждённых unlink и handle closure.

#### Scenario: Устаревший upload после async Worker leg

- **WHEN** scope или actor authority меняется, пока Worker читает private staged upload
- **THEN** Master отменяет Worker leg и повторно проверяет current authority перед публикацией
- **AND** не публикует файл в новом run и не переназначает старое действие.

### Requirement: PFE-006 — Проверяемый open-file download и подтверждённый delete

Download SHALL принимать `run_scope` и `entry_version` в query и отдавать safe-open FD. Local response использует исходный FD; remote response — проверенный Master staging FD без path reopen. Delete принимает scope header, `If-Match` и UI confirmation.

#### Scenario: Пользователь скачивает local запись

- **WHEN** `<a href>` содержит текущие `run_scope` и `entry_version` query values
- **THEN** API проверяет оба precondition и отдаёт local stream из одного pinned regular-file FD
- **AND** ответ содержит `no-store`, octet-stream и безопасное исходное filename без JS Blob загрузки.

#### Scenario: Worker download проверяет тот же исходный FD

- **WHEN** текущая запись расположена на Worker и не превышает Files download cap
- **THEN** Worker открывает safe FD, проверяет entry, вычисляет длину и digest с этого FD, затем rewind-ит и передаёт его через outbound HTTPS POST в private Master staging
- **AND** Worker повторно проверяет запись после чтения; Master сверяет длину/digest и снова проверяет scope перед доставкой клиенту из staging FD.

#### Scenario: Worker source изменилась во время чтения

- **WHEN** после Worker read version больше не совпадает с отправленным `entry_version`
- **THEN** Master удаляет stage и возвращает `412 stale_entry` до client response headers
- **AND** ни Worker path, ни Master path не открывается повторно для завершения старого действия.

#### Scenario: Path меняется после safe open

- **WHEN** другое действие заменяет pathname после того, как Files API безопасно открыл исходный FD
- **THEN** local download продолжает читать только этот FD или завершается наблюдаемой ошибкой
- **AND** remote download использует только проверенный Master staging FD, без повторного открытия исходного pathname.

#### Scenario: Пользователь подтвердил удаление

- **WHEN** пользователь подтверждает Delete для текущего имени/версии
- **THEN** UI отправляет `DELETE` с `X-Foxprofile-Run-Scope` и `If-Match: <entry_version>`
- **AND** API удаляет только наблюдаемый regular entry относительно pinned Downloads directory после повторных scope/version checks.

#### Scenario: Native file превышает download cap

- **WHEN** native browser file имеет размер больше 2 GiB
- **THEN** GET отвечает `413 download_too_large` до чтения source FD или client response headers
- **AND** лимит Files response не утверждает, что native browser download ограничен или восстановим snapshot-ом.

### Requirement: PFE-007 — Worker operations и одноразовый точный file capability

Master SHALL адресовать Worker только точному owner tuple и передавать bytes через Master HTTPS и outbound Worker GET/POST. Каждый file stream имеет одноразовый hashed capability и проверяет scope; archive sync grant, WSS JSON, RFB и public Worker listener не переиспользуются.

#### Scenario: Transfer для точного активного Worker

- **WHEN** профиль запущен на Worker `W` в run `R` и личный пользователь делает Files upload/download
- **THEN** Master адресует metadata и байтовый stream только owner tuple текущего `R/W/boot/generation`
- **AND** Worker использует свой `state_dir/profiles/<run_id>/Downloads` и получает ограниченную capability для одной точной операции.

#### Scenario: Capability ограничена actor и действием

- **WHEN** Worker claim-ит file operation
- **THEN** capability привязана к actor/profile/run/worker/boot/generation/action/name/expected length и digest если известны
- **AND** atomic one-use claim фиксирует operation, не становится пользовательской authorization и не расширяет фазу profile-sync grant.

#### Scenario: Worker потерян или owner сменён во время stream

- **WHEN** connection generation, Worker boot, run owner или Worker connection стал stale до commit/delivery
- **THEN** Master и Worker отменяют действие и закрывают/очищают свой private staging
- **AND** старый stream не может писать в следующий run, а новый Worker не получает старое действие.

#### Scenario: Capability повторно предъявлен

- **WHEN** expired, used, replayed или неверно привязанный file capability предъявлен снова
- **THEN** HTTPS file endpoint отклоняет операцию
- **AND** retry требует нового явного пользовательского действия после list; старый capability не продлевается и не перевыпускается.

#### Scenario: Upload acknowledgment потерян после публикации

- **WHEN** Worker создал полный файл, но Master не получил подтверждение завершения, и клиент повторяет upload с тем же именем
- **THEN** повторная попытка сверяет scope и state exact run до commit
- **AND** не перезаписывает завершённый файл; collision/receipt обрабатывается существующей recovery логикой.

### Requirement: PFE-008 — Clean stop, snapshot и ограничения восстановления

Stop SHALL закрыть Files admission, отменить/осушить file operations и инициировать существующий exact browser stop до snapshot. Неquiescent resources сохраняют run в recovering/occupied; failed receipt не обещает unsaved bytes.

#### Scenario: Закрытие Files-панели

- **WHEN** пользователь закрывает панель Files, не останавливая профиль
- **THEN** завершаются только UI request/view handles
- **AND** `Downloads` и его готовые файлы остаются нетронутыми.

#### Scenario: Stop во время передачи

- **WHEN** владелец останавливает текущий run во время upload/download
- **THEN** coordinator немедленно запрещает новые Files actions, отменяет текущие legs и одновременно запускает существующий stop exact browser run
- **AND** Files drain получает 10 seconds grace без удержания SQLite/ledger locks; snapshot ждёт доказанной quiescence.

#### Scenario: Drain не доказал quiescence за grace

- **WHEN** после 10 seconds owned file handles или writes не подтверждены закрытыми/удалёнными
- **THEN** run остаётся `recovering`/занятым, snapshot и заявление о завершённой cleanup запрещены до proof
- **AND** browser-owned stop остаётся начатым, а reservation не освобождается только по timeout.

#### Scenario: Clean return и повторный запуск

- **WHEN** run завершён, а текущий profile snapshot/return получил durable success receipt
- **THEN** следующая сессия того же профиля видит завершённые Files в том же логическом `Downloads`
- **AND** не запускается отдельная миграция Worker-to-Master.

#### Scenario: Failed save или Worker loss

- **WHEN** snapshot не помещается в существующие archive limits, возврат не подтверждён или Worker потерян до commit
- **THEN** система сохраняет существующее uncertain/recovering ownership и последнюю canonical data версию
- **AND** не обещает восстановить незакоммиченный файл и не освобождает профиль на новый run только по timeout.

### Requirement: PFE-009 — Bounded transfers, reservation и deadlines

Files SHALL enforce explicit byte, staging, concurrency and time bounds. Defaults: 2 GiB per download, 2 GiB Master staging reservation, four logical transfers/Master, 300-second claim TTL, 10-second connect, 30-second idle, 900-second total and 10-second stop drain.

#### Scenario: Aggregate Master staging budget reached

- **WHEN** concurrent accepted or retained Files staging would exceed 2 GiB reserved bytes on Master
- **THEN** a new operation returns `429 staging_budget` before reading a source or accepting its body
- **AND** bytes in retained, completed-undelivered and active stages remain reserved until their handles close and files are removed.

#### Scenario: Four logical transfer permits

- **WHEN** Master already has four logical upload/download operations
- **THEN** a fifth is rejected with `429 transfer_limit`
- **AND** each operation's sequential browser and Worker legs inherit one permit and the same reservation, never acquire a second permit.

#### Scenario: Worker upload staging bound

- **WHEN** a Worker receives an upload for staging
- **THEN** its private partial is capped at 100 MiB per logical operation and disk preflight runs before GET
- **AND** four concurrent operations cannot reserve more than 400 MiB of Worker upload staging; original Downloads files are not counted as staging.

#### Scenario: Deadline boundary and stalled peer

- **WHEN** a file claim is not taken within 300 seconds, HTTP connect exceeds 10 seconds, no byte chunk succeeds for 30 seconds, or total time exceeds 900 seconds from admission
- **THEN** claim expiry/replay cannot start a new stream, successful chunks reset only idle time, and later legs receive only remaining total time
- **AND** before response headers timeout returns `504 transfer_timeout`; after headers it aborts the stream without success.

#### Scenario: Cancellation and reservation release

- **WHEN** timeout or user cancellation stops either transfer leg
- **THEN** Master cancels both legs and closes owned FDs, removes private temps and checks current authority/scope
- **AND** reservations and permits remain held until writes stop, handles close and temp removal are confirmed.

#### Scenario: Native download exceeds Files admission

- **WHEN** browser saves a native file larger than 2 GiB directly into Downloads
- **THEN** native download remains outside Files API admission, but list may show it and GET returns `413 download_too_large`
- **AND** the cap does not claim to limit browser output or make snapshot save succeed.
