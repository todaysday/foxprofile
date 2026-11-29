## Purpose

Сохранить browser identity Foxprofile и обеспечить согласованный runtime/descriptor между владельцем persistent Camoufox context и PinProfit service client.

## ADDED Requirements

### Requirement: BR-01 Сохранить persistent browser identity владельца

Automation backend SHALL запускать существующий Foxprofile persistent profile с сохранёнными cookies, fingerprint, proxy и tabs, не создавая второй browser/context и не меняя profile identity. Правило подключения к единственному существующему context задано O-01 §6; его client реализация находится в PinProfit ZIP.

#### Scenario: Автоматический run запускается для существующего профиля

- **GIVEN** stopped profile имеет сохранённые browser данные и Camoufox engine
- **WHEN** Master допускает automation run
- **THEN** существующий runner открывает именно этот persistent profile с его cookie, fingerprint, proxy и tabs

#### Scenario: Профиль использует неподдержанный движок

- **GIVEN** profile не использует Camoufox
- **WHEN** service просит automation session
- **THEN** Foxprofile отказывает до запуска процесса и не заменяет engine автоматически

### Requirement: BR-02 Humanization владельца и контракт клиентского ввода

Foxprofile SHALL запускать Camoufox automation run с `humanize=False` и выдавать `identity_os` профиля плюс `input_mode=client_myuri`. Клиентский attach один раз через Camoufox adapter, `mistake_multiplier=0` и ограничения Unicode заданы O-01 §7; их реализация относится к PinProfit ZIP. Не обещать undetectability или физические keydown для Unicode fallback.

#### Scenario: Foxprofile готовит automation runner

- **GIVEN** профиль запускается с automation lease
- **WHEN** runner формирует Camoufox launch options и descriptor
- **THEN** owner-side `humanize` выключен, а descriptor содержит сохранённый profile OS и `input_mode=client_myuri`

#### Scenario: OS профиля отличается от OS узла Worker

- **GIVEN** saved profile identity равна `windows`, а Worker host — Linux
- **WHEN** Foxprofile формирует descriptor
- **THEN** поле `identity_os` равно `windows`; значение не выводится из Worker host

#### Scenario: Обычный запуск не относится к автоматизации

- **GIVEN** создаётся обычный Foxprofile run без automation lease
- **WHEN** runner формирует его текущие launch options
- **THEN** обычная настройка humanization сохраняет существующую семантику

### Requirement: BR-03 Зафиксировать общий runtime и Linux scope узла

Foxprofile SHALL использовать Python `>=3.11`, `playwright==1.62.0`/driver `1.62.0` и Camoufox Python `0.5.10b2`; общая матрица также закрепляет Myuri source commit и Cursory 2.1.0 из O-01 §2. Runtime object SHALL соответствовать O-01 §5. Для Linux x86-64 и ARM64 нужны отдельные принятые browser hashes; без manifest backend fail closed. Scope — защищённый Linux Master/Worker; `identity_os` профиля не задаёт host OS.

#### Scenario: Нет принятого hash для целевой архитектуры

- **GIVEN** у Linux architecture есть только кандидатная browser version без принятого SHA-256
- **WHEN** Foxprofile пытается активировать automation backend
- **THEN** backend не объявляется accepted и не допускает run на неподтверждённой browser сборке

#### Scenario: Общие версии owner/client переданы в descriptor

- **GIVEN** runtime manifest содержит выбранные owner metadata и принятый browser hash
- **WHEN** session становится `ready`
- **THEN** descriptor отдельно сообщает Playwright package/driver, Camoufox wrapper, browser build/hash, Myuri source/build и Cursory version согласно общему контракту

#### Scenario: Профильная identity использует другую OS

- **GIVEN** profile identity OS не совпадает с host Linux
- **WHEN** automation run допускается на поддерживаемом Linux Worker
- **THEN** host scope остаётся Linux x86-64/ARM64, а `identity_os` отдельно сообщает профильную OS без обещания поддержки нового host OS
