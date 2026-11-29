## Purpose

Предоставить доверенному PinProfit service эксклюзивный и восстанавливаемый lease на один Foxprofile-owned Camoufox run через существующие Master admission, authorization, stop и save границы.

## ADDED Requirements

### Requirement: AS-01 Долговременное эксклюзивное владение автоматизацией

Master SHALL атомарно хранить один automation lease в существующей extension database вместе с profile run/capacity reservation. Lease SHALL быть привязан к `(profile_id, run_id)` и, при Worker исполнении, к точной owner generation. Запуск разрешён только для остановленного Camoufox profile без конкурирующего использования или неизвестного recovery; process-local lock и adoption существующего browser запрещены.

#### Scenario: Два клиента одновременно запрашивают остановленный профиль

- **GIVEN** два authenticated service request используют разные request ID для одного остановленного Camoufox profile
- **WHEN** оба request одновременно резервируют session
- **THEN** резервируются ровно один session и один run; второй request получает busy/capacity conflict без второго browser side effect

#### Scenario: Уже работает ручной browser

- **GIVEN** у профиля есть пользовательский run или активный manual helper
- **WHEN** service запрашивает для него automation session
- **THEN** Foxprofile отклоняет запрос как busy и не присоединяется, не останавливает и не меняет существующий run

#### Scenario: Состояние профиля неизвестно из-за recovery

- **GIVEN** последний run или Worker liveness профиля помечен uncertain, syncing или recovering
- **WHEN** service запрашивает новый automation session
- **THEN** Foxprofile отклоняет запрос и сохраняет существующий run/capacity claim до разрешения через exact-owner recovery

### Requirement: AS-02 Авторитетом остаётся существующий Master lifecycle

Master SHALL авторизовать service identity и направлять все внешние profile операции через общий durable lease gate на protected application/runtime admission границе. Worker остаётся execution-only узлом без пользовательского catalog или самостоятельного browser start API.

#### Scenario: Сервис запускает удалённый профиль

- **GIVEN** остановленный Camoufox profile разрешён, Master принял run и выбрал healthy Worker
- **WHEN** Master запускает automation session
- **THEN** Worker исполняет только выданный Master run, а каждый relay/save action связан с зарезервированным owner tuple

#### Scenario: Устаревшая Worker generation сообщает ready

- **GIVEN** сессия выдана Worker connection generation, которую уже заменили
- **WHEN** старая generation сообщает readiness, передаёт relay frames или stop result
- **THEN** Master отклоняет это событие и сохраняет текущее владение session/run без изменений

#### Scenario: Существующая точка входа конфликтует с automation lease

- **GIVEN** профиль занят automation session
- **WHEN** обычный start/control приходит через direct service, REST API, MCP или UI, либо PageController, manual/noVNC input/acquisition или конкурентный helper запускает конфликтующую операцию
- **THEN** общая gate отклоняет операцию независимо от точки входа, а чтение списка и status остаётся доступно

#### Scenario: Конфликтует изменение данных или конфигурации профиля

- **GIVEN** automation lease принадлежит точному активному run профиля
- **WHEN** внешний путь меняет config/data, использует stopped-profile cookie/fingerprint helper или начинает конкурирующий sync/recovery
- **THEN** общая gate отклоняет конфликт; код не обходит gate через прямой DAO, MCP, API или UI path

#### Scenario: Владелец сохраняет данные при завершении

- **GIVEN** session отозвана и принадлежит проверенному `(profile_id, run_id, worker_id, worker_boot_id, connection_generation)`
- **WHEN** доверенный внутренний lifecycle выполняет exact-run stop, cleanup и canonical save/sync
- **THEN** только эта session получает scoped доступ к своему cleanup; внешний gate не держится как mutex во время stop/save и другие операции остаются заблокированы до подтверждения

#### Scenario: Principal с существующим Stop правом завершает automation run

- **GIVEN** текущая service identity или другой principal имеет существующее profile access и Stop permission для профиля
- **WHEN** он вызывает существующий explicit Stop
- **THEN** останавливается только принадлежащий session run, его lease/relay отзываются, а capacity остаётся занятой до завершения exact cleanup и штатного save/recovery

### Requirement: AS-03 API сеанса, descriptor, состояние и идемпотентность

Master SHALL предоставить четыре service-authenticated endpoint из O-01 §5: create, read, renew и delete. POST idempotency key — `(service identity, request_id)` плюс `profile_id`; reuse для другого profile SHALL конфликтовать, terminal record хранится 24 часа. Descriptor и его version metadata SHALL точно соответствовать O-01 §5; private endpoint, Worker data и credentials запрещены.

#### Scenario: Повтор запроса после потерянного ответа

- **GIVEN** service POST создал session `S` для request ID `R` и profile `P`, но ответ потерялся
- **WHEN** та же service identity повторяет `R` для `P`
- **THEN** Foxprofile возвращает `S` и его текущее состояние без создания другого run

#### Scenario: Request ID повторно используют для другого профиля

- **GIVEN** request ID `R` уже связан с profile `P`
- **WHEN** та же service identity использует `R` для profile `Q`
- **THEN** Foxprofile возвращает conflict и не меняет session либо состояние run `P`/`Q`

#### Scenario: Descriptor читают до готовности

- **GIVEN** допущенный browser ещё запускается
- **WHEN** service запрашивает session
- **THEN** возвращается public starting state без `ws_url` и private endpoint данных

#### Scenario: Descriptor читают после готовности

- **GIVEN** owner browser и Master gateway готовы
- **WHEN** service читает session
- **THEN** возвращаются обязательные `runtime`/`identity_os`, Master WSS URL и действующий deadline без Worker host, port, credential или raw pipe endpoint

#### Scenario: Допуск отозван

- **GIVEN** session перешла в `stopping`, `recovering` или terminal state
- **WHEN** service читает её descriptor
- **THEN** Foxprofile не возвращает действующий `ws_url` и не трактует отсутствие URL как доказательство завершения процесса

### Requirement: AS-04 Сроки lease, stop и recovery

Состояния и deadlines SHALL следовать O-01 §5. Потеря attach/renew или transport запускает stop точного run; cleanup/save/recovery SHALL сохранять ownership при неопределённости. Timestamp, disconnect и restart сами по себе не освобождают profile/capacity. Автоматические reconnect, resume и handoff запрещены.

#### Scenario: Клиент не подключился в срок

- **GIVEN** session находится в `ready`, но attached client отсутствует
- **WHEN** проходят 60 секунд без attach
- **THEN** начинается обычный stop/save точного run, а ownership сохраняется до подтверждения cleanup

#### Scenario: Renew достигает границы срока действия

- **GIVEN** attached session не была успешно продлена
- **WHEN** истекают 30 секунд её lease
- **THEN** gateway отзывает дальнейший traffic и начинает exact-run cleanup; timestamp сам по себе не освобождает capacity

#### Scenario: WebSocket отключается во время действия

- **GIVEN** client connection оборвалась во время незавершённого action
- **WHEN** Foxprofile видит disconnect
- **THEN** дальнейшие frames отклоняются, session отзывается, cleanup применяется к точному owner tuple и старый протокольный поток не восстанавливается

#### Scenario: Worker или Master перезапущен при неопределённом run

- **GIVEN** durable session активна, но после restart неизвестен исход процесса либо save receipt
- **WHEN** recovery сверяет run
- **THEN** session остаётся `recovering`/занятой до existing exact-process proof или доверенного Worker stop/save evidence
