# Change: сеансы автоматизации PinProfit

## Why

PinProfit нужен поддерживаемый способ запускать существующие Playwright workflows против постоянного браузерного профиля, которым владеет Foxprofile. В выбранной версии Foxprofile уже есть защищённые идентификаторы профилей, допуск по capacity, supervision процессов, сохранение данных и выполнение на Worker. Но для управления браузером доступны только именованные действия `PageController`: это не соединение Playwright, и оно не закрепляет задание за браузером от конкурирующей автоматизации. Сам по себе Playwright bind не защищён авторизацией и допускает любое число клиентов. При текущем protected runtime browser и host используют общее loopback пространство, поэтому host-local процесс мог бы обойти авторизацию Master через сырой порт. Native Unix pipe за private run mount и общий durable lease дают локальную границу; доступ сервиса идёт только через Master.

Исходная база — `todaysday/foxprofile`, branch `codex/openspec-multi-user-manual-browser-workflow`, commit `caccfb674760bc2de1169ca57751c5296f8e8bb8`. Более старый snapshot `e8a9c204fce7e8fb50b5827977e0567f196cdfaf` исторический; выбранная версия уже содержит Master/Worker исполнение, поэтому нужно расширить её механизмы, а не создавать их заново.

## What changes

- Добавляется API automation sessions с авторизацией по существующей service bearer identity Master. API получает долговременное эксклюзивное владение и запускает только остановленный Camoufox профиль через существующие runtime, capacity и save пути.
- Persistent Playwright browser связывается через `Browser.bind` без `host`/`port`, чтобы pinned runtime использовал Unix pipe. Master gateway переводит authenticated WSS Text messages в NUL-delimited stream; Worker run использует отдельный outbound relay к private pipe точного owner tuple `(profile_id, run_id, worker_id, worker_boot_id, connection_generation)`. TCP fallback и Worker listener запрещены.
- Используется единственный существующий persistent context и текущий Camoufox humanization adapter. Owner и service client используют одну проверенную версию Playwright; версии Camoufox, Myuri и browser записываются раздельно.
- Service session отделён от личного пользовательского и noVNC-сеанса. Один общий lease gate отклоняет конфликтующие операции из REST, MCP, direct-service, UI, PageController, manual/noVNC, stopped-profile helpers, config/data changes и competing sync/recovery. Список/status доступны; существующий authorized exact-run Stop и scoped owner cleanup/save остаются доступными.

## Scope boundaries

Гарантии этого change относятся к защищённому Linux runtime Master/Worker на x86-64 и ARM64. `identity_os` обозначает сохранённую личность профиля, но не расширяет набор поддерживаемых host-платформ. Общие проверки приложения на других платформах остаются, однако этот change не объявляет для них runtime acceptance.

Change не добавляет в Foxprofile модель аккаунтов Pinterest, доступ к Google Sheets, пользовательский API, второй profile manager, новую БД-службу, Worker daemon, общий broker, публичный Worker browser listener, live reconnect или автоматический noVNC handoff. Mapping аккаунтов и client job serialization относятся к PinProfit change; ручной Files exchange — к отдельному Foxprofile change.

## Success criteria

1. Trusted service создаёт идемпотентный сеанс для одного остановленного Camoufox профиля, подключается через Master к тому же persistent context и завершает ровно принадлежащий ему run через штатные stop/save механизмы.
2. Локальные и удалённые запросы подчиняются долговременному общему lease gate на всех REST/MCP/direct-service/UI/PageController/manual/helper/config/data/sync entry points; параллельные операции не получают управление, а read-only и существующий authorized exact-run Stop сохраняются.
3. Stale Worker generations, истёкший lease, WebSocket loss, explicit Stop и рестарт Master не передают browser другому владельцу и не освобождают профиль до подтверждения смерти процесса и нужного сохранения.
4. Новые service/Worker credentials, raw Unix path, Playwright registry и browser launch environment не выдаются обычному пользователю и не попадают в логи. Существующая передача profile proxy строкой в browser argv остаётся отдельным открытым TODO и не закрывается этим change.
5. Версии зафиксированы; определены source-level и offline проверки. Binary hashes, native browser attach, две архитектуры и два host остаются отдельной приёмкой.

## Impact and acceptance boundary

Затрагиваются только API/DAO и защищённый lifecycle в `foxprofile_ext`, общий profile-operation gate, exact-run WSS/Unix pipe relay в `foxprofile_ext/workers` и узкая композиция runtime/runner. Текущие browser launcher, catalog, cookie/session data и manual relay сохраняют роль владельца. Это proposal: реализация, тесты, запуск браузера, действие Pinterest и deployment не выполнялись. См. [design.md](design.md), [reuse.md](reuse.md), [tasks.md](tasks.md) и [реестры источников](references/original-sources.md), [изученных реализаций](references/referenced-sources.md), [внешнего поиска](references/external-discovery.md). Общий контракт с PinProfit находится в [Foxprofile ↔ PinProfit contract v1](../../contracts/foxprofile-pinprofit-v1.md).
