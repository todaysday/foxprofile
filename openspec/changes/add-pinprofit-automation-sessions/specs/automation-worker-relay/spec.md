## Purpose

Передавать одно разрешённое Playwright соединение через Master к persistent browser exact run без TCP bind или Worker listener.

## ADDED Requirements

### Requirement: AR-01 Связывать только существующий persistent context через native pipe

Owner SHALL вызывать Playwright `Browser.bind` только на `context.browser` текущего готового persistent Camoufox run и опускать параметры `host` и `port`. Pinned Playwright создаёт Unix-domain pipe; TCP/abstract-socket fallback запрещён.

#### Scenario: Локальный профиль готов

- **GIVEN** persistent Camoufox context готов для принятого local run
- **WHEN** Foxprofile формирует automation descriptor
- **THEN** runner bind-ит существующий Browser без `host`/`port`, а наружу выдаёт только Master gateway URL

#### Scenario: Pipe endpoint связывается с exact run

- **GIVEN** trusted runner сообщил внутренний namespace path точного owner run
- **WHEN** local gateway или Worker adapter открывает native pipe
- **THEN** endpoint принимается только с `/tmp/` prefix и разрешается от `private_tmp_path` этого owned-run tuple; caller path не используется

#### Scenario: Длинный host path и проверка socket object

- **GIVEN** абсолютный host path длиннее Unix socket address limit
- **WHEN** relay подключается к validated path
- **THEN** он безопасно обходит private directory через dirfd, проверяет basename и `S_ISSOCK`, применяет `/proc/self/fd/<parent_fd>/<basename>`, держит fd до connect и повторно сверяет owner tuple; traversal, symlink или несовпадение отклоняются

#### Scenario: Недоступен native bind или безопасный путь

- **GIVEN** `Browser.bind` без `host`/`port` не создаёт pipe, registry недоступен, endpoint некорректен или procfs alias нельзя проверить
- **WHEN** Foxprofile пытается объявить readiness
- **THEN** session не становится `ready`, exact-run cleanup начинается, а TCP/abstract-socket fallback не применяется

### Requirement: AR-02 Переводить Master WSS relay в Unix pipe

Master SHALL авторизовать WSS клиента; local gateway или Worker adapter SHALL связывать только Unix pipe точного owned run. Relay использует отдельный outbound Worker WSS, не JSON command channel и не RFB.

#### Scenario: Локальный профиль подключается через Master

- **GIVEN** local run готов, service identity и session lease действительны
- **WHEN** client открывает Master session WSS route
- **THEN** gateway подключается к pipe этого exact run и не открывает TCP listener к Playwright

#### Scenario: Worker передаёт подключённому клиенту

- **GIVEN** Worker `W` владеет допущенным run, private pipe доступен в его confinement, а generation-bound grant действителен
- **WHEN** service подключается через Master session WSS route
- **THEN** отдельный Worker outbound WSS relay передаёт сообщения только pipe Worker `W` для этого exact run

#### Scenario: Поток переводится между WebSocket и Unix pipe

- **GIVEN** авторизованное WSS соединение передаёт Playwright Text messages, а socket chunks могут быть разделены или объединены
- **WHEN** relay передаёт данные в любую сторону
- **THEN** каждый WSS Text превращается в UTF-8 JSON bytes с NUL terminator, pipe stream инкрементально делится по NUL и каждый JSON record становится отдельным WSS Text message

#### Scenario: Новая generation отзывает прежний relay

- **GIVEN** relay прежней Worker connection generation ещё открыт
- **WHEN** новое authenticated Worker соединение заменяет generation
- **THEN** старый relay закрывается и не передаёт или возобновляет frames в новой generation

#### Scenario: Pipe или relay отключается

- **GIVEN** current pipe/WSS connection закрывается или теряет подтверждение ownership
- **WHEN** Master/service обнаруживает loss
- **THEN** client route отзывается и инициируется stop exact owned run; одно закрытие pipe client само по себе не считается остановкой browser

### Requirement: AR-03 Ограниченная и упорядоченная передача raw messages

Relay SHALL иметь bounded queue в каждом направлении и maximum WebSocket message size не более 16 MiB. Он SHALL сохранять тип, границы и порядок, применять backpressure, отклонять oversized messages и не логировать payload. Лимит не задаёт семантику JSON command channel.

#### Scenario: Backpressure доходит до отправителя

- **GIVEN** bounded destination queue relay заполнена
- **WHEN** приходит следующее сообщение, допустимое по размеру
- **THEN** передача приостанавливается до освобождения места или завершения session; Foxprofile не переставляет и не удаляет прежние сообщения

#### Scenario: Сообщение превышает установленный лимит

- **GIVEN** raw Playwright message больше объявленного relay limit либо pipe record пересекает лимит до NUL
- **WHEN** gateway проверяет размер
- **THEN** сообщение отклоняется, session получает ясную transport ошибку, а browser не получает частичный frame

#### Scenario: Формат бинарного сообщения недопустим

- **GIVEN** WSS client передаёт binary frame вместо Playwright Text message
- **WHEN** gateway валидирует тип сообщения
- **THEN** поток отклоняется целиком и ни одна частичная запись не поступает в pipe

### Requirement: AR-04 Авторизация службы и приватность endpoint

Master gateway SHALL проверять trusted service bearer и точную session/run при upgrade и передаче. Pipe path, secrets и worker/process details не попадают в descriptor, query, errors или logs; raw Playwright требует широкую trusted service authority.

#### Scenario: Пользователь без service bearer пытается подключиться

- **GIVEN** у пользователя есть personal Foxprofile cookie, но нет trusted service bearer identity
- **WHEN** он открывает automation WSS route
- **THEN** Master отказывает в upgrade и не раскрывает состояние pipe или owner run

#### Scenario: Host process другого UID или другого run пытается открыть pipe

- **GIVEN** socket находится в private `/tmp` parent directory mode `0700` exact run
- **WHEN** unrelated host UID либо другой confined run пытается пройти к нему
- **THEN** доступ к pipe запрещён; same-host-UID service processes и root явно остаются доверенной границей

#### Scenario: Второй service client пытается подключиться

- **GIVEN** один trusted service client уже владеет session stream
- **WHEN** второй connection запрашивает эту session
- **THEN** Master отклоняет только второй connection, сохраняя первый stream

#### Scenario: Данные relay содержат чувствительное содержимое

- **GIVEN** Playwright message содержит браузерное содержимое или credentials
- **WHEN** он передаётся через Master и Worker
- **THEN** relay не добавляет payload в logs, error text, metrics labels или public status

### Requirement: AR-05 Приватный Playwright registry и точечная очистка

Browser process SHALL использовать существующие per-run `HOME=/tmp`, `TMPDIR=/tmp`, private host mount и umask `0077`; отдельный `XDG_CACHE_HOME` не задаётся. Registry descriptor не доступен через Files/status и очищается только для exact run после доказанного завершения.

#### Scenario: Registry не может быть создан с нужными правами

- **GIVEN** Playwright registry path недоступен для записи либо private directory не принадлежит run с mode `0700`
- **WHEN** owner проверяет готовность
- **THEN** session не переходит в `ready` и запускается exact-run cleanup

#### Scenario: Run штатно завершён

- **GIVEN** exact process death и обычное сохранение подтверждены для run session
- **WHEN** owner очищает bind state Playwright
- **THEN** удаляются только descriptor/cache и private temp contents этого run, не GeoIP runtime mount другого назначения

#### Scenario: У другого run есть активный bind descriptor

- **GIVEN** cleanup нацелен на run `R1`, а у run `R2` отдельная registry entry
- **WHEN** Foxprofile очищает ресурсы `R1`
- **THEN** descriptor и cache `R2` сохраняются
