# Архитектура Requester

> Связанные документы: [`DATA_MODEL.md`](DATA_MODEL.md) (модели и файлы), [`UI_SPEC.md`](UI_SPEC.md) (интерфейс), [`SCRIPTING.md`](SCRIPTING.md) (скрипты), [`DECISIONS.md`](DECISIONS.md) (почему так).

## 1. Слои

```
+--------------------------------------------------------------------+
| ui  (PySide6 QtWidgets/QtGui)                                      |
|  MainWindow, Sidebar, Workbench(tabs), RequestEditor,               |
|  ResponseViewer, Console, Runner, Dialogs, widgets                  |
+----------------------------^-------------------------+-------------+
                             | Qt-сигналы (queued)     | вызовы сервисов
+----------------------------+-------------------------v-------------+
| app  (только PySide6.QtCore)                                       |
|  AppContext, сервисы (Workspace/Request/Environment/History/...),   |
|  AsyncLoopThread + ExecutorBridge + Job, TabState, SessionState     |
+----------------------------^-------------------------+-------------+
                             | события (callback)      | вызовы
+----------------------------+-------------------------v-------------+
| core  (чистый Python, без Qt)                                      |
|  models, urlkit, variables, auth, prepare, http, cookies,           |
|  execution, scripting, runner, storage, history, secrets, events,   |
|  importers, exporters, codegen, settings                            |
+--------------------------------------------------------------------+
        ^
        |  cli (без Qt): `requester run ...` использует только core
```

Правила зависимостей (проверяются тестом `tests/architecture/test_layers.py`):

| Пакет | Может импортировать | Запрещено |
|---|---|---|
| `requester.core` | stdlib, сторонние не-Qt библиотеки, другие модули `core` | `PySide6`, `shiboken6`, `requester.app`, `requester.ui`, `requester.cli` |
| `requester.cli` | `requester.core` | Qt, `requester.app`, `requester.ui` |
| `requester.app` | `requester.core`, `PySide6.QtCore` | `PySide6.QtWidgets`, `PySide6.QtGui`, `requester.ui` |
| `requester.ui` | всё выше + `PySide6.*` | прямой доступ к `core.storage`, `core.http`, `core.history` (только через сервисы `app`) |
| `requester.main` | всё; Qt импортируется лениво | — |

## 2. Дерево пакетов

```
src/requester/
  __init__.py              # __version__
  __main__.py              # python -m requester -> main.main()
  main.py                  # argparse; подкоманда `run` -> cli без Qt; иначе запуск GUI
  core/
    errors.py              # RequesterError и иерархия
    models/                # pydantic-модели (DATA_MODEL.md §2)
    urlkit/                # разбор/сборка URL, query/path vars, кодирование
    variables/             # области видимости, резолвер, динамические переменные
    auth/                  # AuthHandler-ы + реестр: noauth, basic, bearer, apikey, digest, oauth2/, ...
    prepare/               # Request + контекст -> PreparedRequest
    http/                  # HttpTransport (протокол), реализация, ошибки, тайминги, редиректы
    cookies/               # CookieJar (RFC 6265) + персистентность
    execution/             # ExecutionPipeline: скрипты -> prepare -> send -> скрипты
    scripting/             # ScriptEngine, host-процесс, API pm
    runner/                # движок Collection Runner
    storage/               # репозитории воркспейса, атомарная запись, миграции
    history/               # история в SQLite
    secrets/               # SecretStore (keyring + запасной вариант)
    events/                # шина событий, модель консоли
    importers/             # postman/, curl/, openapi/, har/
    exporters/             # postman/, backup/
    codegen/               # генераторы сниппетов
    settings/              # загрузка/сохранение AppSettings
  app/
    context.py             # AppContext: сборка и время жизни сервисов
    paths.py               # каталоги (platformdirs), портативный режим
    logging_setup.py       # логирование, redaction-фильтр
    errors.py              # глобальный обработчик исключений (без виджетов; UI подписывается)
    executor.py            # AsyncLoopThread, ExecutorBridge, Job
    services/              # WorkspaceService, RequestService, EnvironmentService, HistoryService,
                           # SettingsService, CookieService, ConsoleService, RunnerService, ImportService
    state/                 # TabState, SessionState (черновики, открытые вкладки)
  ui/
    main_window.py
    shell/                 # header bar, левый icon rail, правая панель, status bar
    theme/                 # токены, генерация QSS, ThemeManager, gallery
    widgets/               # kv_table/, code_editor/, variables/, method_combo, split_button,
                           # popover, toast, empty_state, spinner
    workbench/             # TabManager, TabBar
    sidebar/               # collections/, environments/, history/
    request/               # RequestEditor и вкладки: params/, auth/, headers/, body/, scripts/, settings/
    response/              # ResponseViewer, popover-ы, test results
    collection_settings/   # вкладка настроек коллекции/папки
    environment_editor/    # вкладка окружения и Globals
    runner/  console/  settings/  import_export/  cookies/  codegen/  search/
    shortcuts.py           # ShortcutRegistry
  cli/
    run.py                 # `requester run`
    reporters/             # cli, json, junit
  resources/               # иконка приложения, словари для динамических переменных
tests/
  unit/  integration/  ui/  e2e/  architecture/  support/  fixtures/
```

## 3. Ответственность ключевых модулей

| Модуль | Ответственность | Публичный API (ориентир) |
|---|---|---|
| `core.models` | Все сериализуемые сущности | `Collection`, `Folder`, `Request`, `Environment`, `Variable`, `Auth`, `Body`, `RequestSettings`, `AppSettings`, `ResponseData`, `Timings`… |
| `core.urlkit` | Разбор URL с `{{vars}}`, синхронизация query, path vars, кодирование | `parse(raw) -> UrlParts`, `build(parts) -> str`, `sync_query(url) -> Url`, `encode(raw, mode)` (`mode`: `"auto"` \| `"none"`), `apply_raw_change(url, raw)`, `apply_query_change(url, query)`, `extract_path_variables(raw)`, `fill_path_variables(raw, values)`, `ensure_scheme(raw)`, `to_ascii_host(host)`, `encode_query_key(text)` / `encode_query_value(text)` / `encode_path_segment(text)` (кодирование одной структурной части, T-014a), `encode_variants(text)` |
| `core.variables` | Резолв `{{...}}` по областям, динамические переменные, список для автодополнения | `VariableContext`, `resolve(text, ctx) -> Resolved`, `list_variables(ctx)` |
| `core.auth` | Применение авторизации к подготовленному запросу; схема полей для UI | `AuthHandler` (протокол), `registry.get(type)` |
| `core.prepare` | Сборка финального запроса: наследование auth, резолв, авто-заголовки, тело | `await prepare(request, chain, ctx, settings, *, body_builder, auth_applier, cookie_provider) -> PrepareResult` (`.request: PreparedRequest`, `.display`, `.warnings`) |
| `core.http` | Отправка, редиректы, TLS, прокси, тайминги, нормализация ошибок | `HttpTransport.send(prepared, options=None, *, on_progress=None) -> ResponseData`, `close()`; `TransportOptions.from_settings(app, request_settings)` |
| `core.cookies` | Хранение и подстановка cookies | `CookieJar.cookie_header_for(url)`, `store_from_response(...)` |
| `core.execution` | Оркестрация одного выполнения запроса (с хуками для скриптов) | `ExecutionPipeline.execute(...) -> ExecutionResult` |
| `core.scripting` | Выполнение скриптов, API `pm` | `ScriptEngine.run(units, context, timeout) -> ScriptRunResult` |
| `core.runner` | Прогон коллекции | `CollectionRunner.run(config) -> AsyncIterator[RunnerEvent]` |
| `core.storage` | Чтение/запись воркспейса | `Workspace.open(path)`, `CollectionRepo`, `EnvironmentRepo`, `LocalStateRepo` |
| `core.events` | Потокобезопасная шина событий, кольцевой буфер консоли | `EventBus.publish(event)`, `subscribe(cb)` |
| `app.executor` | asyncio-цикл в отдельном потоке, доставка результатов в UI-поток | `ExecutorBridge.run(coro_factory) -> Job` |
| `app.services.*` | Команды над данными + Qt-сигналы об изменениях | `WorkspaceService.rename_item(...)`, сигнал `item_changed` |
**Реализация шины событий (T-019).** Типы событий — frozen-dataclass в `core/events/types.py`; чтобы не конфликтовать с `models.ScriptLog`, `errors.ScriptError` и builtin `Warning`, они названы `ScriptLogEvent`, `ScriptErrorEvent`, `WarningEvent`. События хранят реальные заголовки и URL (консоль показывает их), маскируются `__repr__` и всё, что уходит в logging (`core/events/redaction.py`; можно переиспользовать в `app/logging_setup.py`). `EventBus.publish` — из любого потока, колбэки в потоке публикации; мост в UI-поток и батчинг ~100 мс — в `ConsoleService` (T-023). `ConsoleBuffer` — потокобезопасное кольцо с монотонным `seq`; превью тела ответа в событии — 16 КБ.

**Реализация транспорта (T-013a, `requester.core.http`).** `HttpxTransport` (httpx2 + truststore, ADR-002) за протоколом `HttpTransport`; ядро: отправка, ответ, ошибки, отмена; редиректы, CA/mTLS, прокси, `download_to`, `NetworkInfo` и детальные тайминги — T-013b.
- Уходит ровно `PreparedRequest.headers` (порядок, регистр, дубликаты; метод как записан). Транспорт сам добавляет только отсутствующие `Host` и `Content-Length` (для POST/PUT/PATCH/QUERY без тела — `0`); `User-Agent`, `Accept`, `Accept-Encoding`, `Connection`, `Cookie` — дело `core.prepare`/`core.cookies`. Библиотека ничего не делает сама: нет cookie jar, нет Basic из userinfo URL и `.netrc`, нет env-прокси, нет редиректов (3xx возвращается как есть).
- `SentRequest` берётся из trace-событий httpcore2 (то, что передано сетевому слою); для HTTP/2 — имена в нижнем регистре, без `host`/`transfer-encoding`. `body_preview` — первые 16 КБ.
- `TransportOptions` (frozen dataclass): таймауты `timeout_ms` (общий, `asyncio.timeout`), `connect_timeout_ms`, `read_timeout_ms` (0 = нет), `verify_ssl`, `http_version`, `encode_url`, `max_response_size` (байты распакованного тела, 0 = нет; превышение — `TOO_LARGE`), а также поля T-013b (редиректы, CA, клиентские сертификаты, прокси, `download_to`). Секреты (passphrase, пароль прокси) — поля с `repr=False`. Пул клиентов — по `connection_key()` (таймауты и лимиты в ключ не входят).
- Отмена: `send` поднимает `RequestCancelled` — одновременно `TransportError(kind=CANCELLED)` и `asyncio.CancelledError`, поэтому задача остаётся отменённой (`Job.cancelled`), а код, различающий ошибки по `kind`, видит `CANCELLED`.
- Логи: логгеры `httpx2`, `httpcore2`, `h2`, `hpack`, `h11`, `anyio` зафиксированы на WARNING при импорте `core.http.transport` (на INFO/DEBUG они печатают URL, заголовки и значения HPACK); сам транспорт логирует только метод и URL через `redact_url`. Исключения, цитирующие значения заголовков (h11), не цепляются к `TransportError` как `__cause__`. Порт вне 1..65535 — сразу `OTHER`; таймаут (в т. ч. зависшее TLS-рукопожатие) всегда `TIMEOUT`, а не `TLS`.

## 4. Пайплайн отправки запроса

Поведение повторяет Postman. Шаги выполняются в `core.execution.ExecutionPipeline` в потоке `AsyncLoopThread`.

```
UI (главный поток)                app.RequestService            core.ExecutionPipeline (поток цикла)
------------------                ------------------            ------------------------------------
Ctrl+Enter
 -> TabState.draft (копия) ------> send(tab_state) -> Job -----> 1. Контекст: снимок областей переменных
                                                                    (globals, collection, environment,
                                                                    data, local), cookie jar, настройки
                                                                 2. Pre-request скрипты:
                                                                    коллекция -> папки (снаружи внутрь) -> запрос
                                                                    (могут менять переменные и запрос,
                                                                    вызвать skip_request)
                                                                 3. Наследование auth: запрос -> папки -> коллекция
                                                                 4. Резолв переменных: URL, query, path vars,
                                                                    заголовки, тело, поля auth
                                                                 5. Применение auth (OAuth2 может получить токен)
                                                                 6. Авто-заголовки (если не отключены) + Cookie из jar
                                                                 7. HttpTransport.send: таймауты, прокси, TLS,
                                                                    редиректы по настройкам запроса, тайминги
                                                                 8. Сохранение Set-Cookie в jar (если не отключено)
                                                                 9. Post-response скрипты:
                                                                    коллекция -> папки -> запрос; сбор тестов
                                                                10. Применение изменений переменных (current values),
                                                                    события в консоль
 <- сигнал Job.finished <-------- запись в историю <----------- ExecutionResult(response, tests, logs,
 ResponseViewer.show(result)       сохранение current values        script_errors, unresolved_vars, timings)
```

Правила:
- Ошибка в pre-request скрипте → запрос **не отправляется**, пользователь видит ошибку (как в Postman).
- Ошибка в post-response скрипте → ответ показывается, ошибка — в Test Results и консоли.
- Неразрешённые переменные остаются в тексте как `{{name}}`, запрос отправляется; предупреждение — в консоли, подсветка — красным в редакторе.
- Отмена (`Job.cancel()`) прерывает текущий шаг; если ответ уже получен — post-скрипты не выполняются.
- `ExecutionPipeline` не знает о Qt; хуки скриптов до T-052 — пустые.

**Реализация prepare (T-014a, `core/prepare/`).** Подробности контракта (то, чего нет в диаграмме выше):

- `async prepare(request, chain, ctx, settings, *, body_builder=None, auth_applier=None, cookie_provider=None) -> PrepareResult`. `chain` — предки запроса «снаружи внутрь»: `[collection, folder, ...]` (`auth_chain(collection, request_id)`). `PrepareResult`: `request` (то, что уходит в транспорт, с реальными секретами), `display` (`DisplayRequest` с замаскированными секретами — **единственная** версия для консоли, истории и логов), `warnings` (`PrepareWarning(kind: variable | auth | body, message)`; без значений). Неразрешённые имена — `request.unresolved_variables`. `repr` результата показывает только маскированную версию.
- `effective_auth(request, chain) -> (Auth, source_label)`: запрос, затем папки от ближайшей наружу, затем коллекция; первый уровень не `inherit` побеждает, `noauth` — полноценный ответ. Если все уровни `inherit` (в том числе пустая цепочка) — `noauth` и подпись `None`. Подписи: `Request 'name'`, `Folder 'name'`, `Collection 'name'`. `PreparedRequest.auth_source` заполняется только когда auth унаследован от предка (иначе `None`).
- **URL.** Параметры берутся из `url.query` (только enabled); если строк `query` нет совсем — из query в `url.raw`. Базовая часть, ключи/значения query и значения path variables резолвятся отдельно; строки без ключа и без значения отбрасываются; query, уже имеющийся в резолвленной базе (`{{baseUrl}}` = `https://x/api?v=1`), сохраняется, свои параметры идут следом. Затем `ensure_scheme`, `fill_path_variables`, `encode` (режим из `RequestSettings.encode_url`). Пустой результат или CR/LF/NUL в итоговом URL — `ValidationError` (без значений). **Структурные части кодируются по отдельности:** при `encode_url=true` каждый резолвленный ключ и значение строки таблицы Params (`urlkit.encode_query_key` / `encode_query_value`) и значение path variable (`encode_path_segment`, экранирует и `/ ? #`) экранируются до сборки URL, поэтому `& # = ? /` в значении не создают новых параметров, фрагмента или сегментов; текст, набранный пользователем прямо в поле URL (в том числе query при отсутствии строк таблицы), разбирается как текст. При `encode_url=false` ничего не экранируется — текст уходит как написан (`#` в значении оборвёт URL, как в браузере). Предупреждения `url` (без значений): path variable без значения (или с пустым после резолва) и path variable, которой нет в URL.
- **Заголовки.** Пользовательские — только enabled, в исходном порядке, регистре и с дубликатами; строки с пустым именем пропускаются; имя/значение с CR, LF или NUL после резолва — `ValidationError` (в сообщении имя строки до резолва, не значение). Порядок на проводе: пользовательские, затем добавленные auth, затем автоматические. Автоматические (`AUTO_HEADER_NAMES`): `Cache-Control: no-cache` (если `send_no_cache_header`), `User-Agent: Requester/<версия>`, `Accept: */*`, `Accept-Encoding: gzip, deflate, br, zstd`, `Connection: keep-alive`, `Host` (из итогового URL, порт по умолчанию опускается, IDN в punycode), `Content-Type` (из `BuiltBody.content_type`), `Content-Length` (тело есть или метод POST/PUT/PATCH/QUERY), `Cookie` (`cookie_provider(url)`, не вызывается при `disable_cookie_jar`). Пользовательский заголовок с тем же именем (без учёта регистра) вытесняет автоматический, и тот не попадает в `auto_headers`; отключённые пользователем (`disabled_auto_headers`) остаются в `auto_headers` с `enabled=False` и не отправляются. `Host` и `Content-Length` обязательны для HTTP — транспорт добавит их сам, даже если они отключены.
- **Auth.** Протокол `AuthApplier.apply(prepared, auth, ctx)` (async; реестр T-015 его реализует; до тех пор `NullAuthApplier` ничего не делает и добавляет предупреждение). Вызывается для всех эффективных типов, кроме `noauth` (в том числе `unsupported`); `auth.configs` содержит **только** поля активного типа с резолвленными переменными. Применитель меняет `prepared` на месте (заголовки, параметр в `prepared.url`) и не дублирует заголовок, заданный пользователем. `ctx.warn(text)` — предупреждение в консоль, `ctx.add_secret(value)` — значение для маскирования (токен, полученный от сервера). Значения секретных полей конфигурации (`password`, `token`, `value`, `*secret*`…) prepare регистрирует как секреты сам. Файловые пути в `BuiltBody.payload` (`file_path`, `MultipartPart.file_path`) должны быть **абсолютными** или уже разрешёнными относительно `working_directory`: транспорт открывает их от текущего каталога процесса.
- **Тело.** Протокол `BodyBuilder.build(body: Body, ctx: BodyBuildContext) -> BuiltBody` (реализует T-014b). Вызывается, только если `body.mode != "none"`. `BodyBuildContext`: `resolve` (обычный вызываемый `str -> str`, `TextResolve`; в тестах годится `lambda t: t`: через него резолвятся **все** строки из модели — raw, ключи/значения, `content_type` полей, пути файлов), `working_directory: Path | None`, `allow_outside_working_dir`, `trim_keys_values`. `BuiltBody`: `payload: BodyPayload` (идёт в `PreparedRequest.body`; транспорт делает `PreparedBody(payload).open()`, файлы — по `file_path`, не читаются), `content_type` (автозаголовок `Content-Type`), `size` (точный размер вместе с multipart-обвязкой, иначе `None`: для `none`/`bytes`/`file` prepare вычислит сам, для `multipart` не покажет `Content-Length` в `auto_headers` — его добавит транспорт; T-014b может посчитать размер теми же `core.http.body.multipart_part_head` / `multipart_chunks`), `warnings`. Построитель синхронный, может `stat`-ить файлы, но не читает их; исправимая пользователем проблема — `ValidationError` с `user_message` (имя файла/поля, без значений переменных и содержимого). По умолчанию стоит `StandardBodyBuilder` (T-014b, `core/prepare/body*.py`; `NoBodyBuilder` остался как явная заглушка: любой режим, кроме `none`, — `ValidationError`).

**Тела (T-014b).** `StandardBodyBuilder(boundary_factory=random_boundary)`:
  - `raw` — UTF-8; `Content-Type` по языку: `json` → `application/json`, `xml` → `application/xml`, `text` → `text/plain`, `html` → `text/html`, `javascript` → `application/javascript` (пользовательский заголовок вытесняет его в `prepare`). Пустой текст — «нет тела» (`kind="none"`, без `Content-Type`; `Content-Length: 0` — по правилам метода). Так же: urlencoded без включённых строк, form-data без частей, binary без файла (последнее — с предупреждением `body`).
  - `urlencoded` — включённые строки `key=value` через `&`; ключи и значения кодируются как UTF-8 percent-encoding, не кодируются только `A-Za-z0-9-._~` (как `qs`/Postman): пробел — `%20`, а не `+`, `+` — `%2B`, `%` — `%25`. Строки с пустыми ключом и значением пропускаются. `Content-Type: application/x-www-form-urlencoded` (без charset).
  - `formdata` — multipart; boundary по умолчанию как у Postman (26 дефисов + 24 случайные цифры; в golden-тестах фиксируется через `boundary_factory`, при совпадении с данными текстового поля генерируется заново). Заголовок части: `Content-Disposition: form-data; name="..."[; filename="..."]` (UTF-8 без `filename*`, `"`/CR/LF экранируются как `%22`/`%0D`/`%0A` кодом `core.http.body`), `Content-Type` части — поле `content_type` (только без управляющих символов — иначе `ValidationError`), для файла иначе по `mimetypes`/`application/octet-stream`; у текстового поля без `content_type` заголовка нет. Несколько файлов в `src` — по части на файл с тем же `name`. Поле-файл без `src` пропускается с предупреждением. `size` — точный (заголовки частей + данные + CRLF + закрывающий boundary; размеры файлов — `stat`).
  - `binary` — `kind="file"`, `Content-Type` по расширению (`application/octet-stream` по умолчанию), `size` — `stat`.
  - Пути файлов: резолв через `ctx.resolve`, относительные — от `working_directory` (или текущего каталога), в payload попадают абсолютные (`Path.resolve()`); при `allow_outside_working_dir=False` путь вне рабочего каталога (в том числе через `..` и символьные ссылки) — `ValidationError`. Ошибки (не найден, каталог, не обычный файл, нет прав, вне каталога, пустой путь или с управляющими символами) называют путь **как он записан в модели** (`{{dir}}/a.txt`), а не его значение; содержимое файлов билдер не читает. `trim_keys_values` обрезает пробелы у резолвленных ключей и значений urlencoded и текстовых полей form-data (не у путей и не у raw).
- **«Отображаемая» версия** (`build_display`): `Masker` из `core.history` (значения `Authorization`/`Proxy-Authorization`/`Cookie`/`Set-Cookie`, пароль в userinfo, параметры `token`/`access_token`/`client_secret`/`password`) плюс все значения секретных переменных (в полностью резолвленном виде), секретные поля auth и значения, добавленные применителем. Тело — текстовое превью до 16 К символов (бинарное — `<binary data, N bytes>`, файл — `<file: name>`, multipart — псевдо-разметка с именами файлов без путей). Секрет может оказаться в URL в закодированном виде (путь, сегмент path variable, ключ/значение query, userinfo экранируются по-разному) — маскируются и эти формы (`urlkit.encode_variants`); секрет в URL маскируется до `redact_url` (иначе пароль с `@` обрезается по первому `@`); автоматический `Host` в `display` строится из маскированного URL (секрет с `/` в userinfo разваливает URL, и реальный `Host` содержит его кусок). Секретная переменная, значение которой зависит от динамической (`abc-{{$randomInt}}`), генерируется один раз на подготовку и держит это значение во всех местах запроса — иначе её нельзя было бы замаскировать (обычные динамические переменные по-прежнему новые на каждое вхождение).

## 5. Потоки и асинхронность

| Поток / процесс | Что делает | Что запрещено |
|---|---|---|
| Главный (Qt) | Виджеты, обработка ввода, лёгкие операции < 50 мс | Сеть, скрипты, SQLite-запросы истории, большие файлы, `time.sleep` |
| `AsyncLoopThread` (один на приложение) | asyncio-цикл: HTTP, пайплайн, раннер, OAuth-колбэки, блокирующий I/O через `loop.run_in_executor` | Любые обращения к QWidget |
| ScriptHost (отдельный процесс, пул 1–2) | Выполнение пользовательских скриптов; убивается по таймауту | — |
| Пул потоков executor-а | Блокирующий I/O: SQLite, запись файлов, парсинг больших ответов | Обращения к QWidget |

Мост:
- `ExecutorBridge.run(coro_factory) -> Job`; `Job(QObject)` с сигналами `started`, `progress(object)`, `finished(object)`, `failed(object)`, `cancelled()` и методом `cancel()`.
- `coro_factory(report)` вызывается уже в потоке цикла (отменённая до старта задача не создаёт корутину); `report(value)` — потокобезопасный callback прогресса (можно звать и из функций `run_blocking`), значение приходит в главный поток сигналом `progress` и, если задан, в `on_progress(value)` (ошибка в `on_progress` логируется и не ломает `Job`). Фабрика без аргументов тоже допустима. `ExecutorBridge.run_blocking(fn, *args)` — то же для блокирующей функции в пуле потоков.
- Ровно один из сигналов `finished` / `failed` / `cancelled` на `Job`, после него ничего. `asyncio.CancelledError` и любые его подклассы (в том числе исключения, наследующие и `TransportError`) всегда дают `cancelled`, а не `failed`; остальные `Exception` — `failed` с самим исключением. `cancelled` приходит после того, как корутина реально завершилась (в т. ч. выполнила `finally`).
- Корутина передаётся в цикл через `asyncio.run_coroutine_threadsafe`; результат возвращается сигналом, который Qt доставляет в главный поток (queued connection, т. к. `Job` живёт в главном потоке).
- Результаты, уходящие в UI, — неизменяемые или скопированные объекты.
- Завершение приложения: отменить все `Job`, закрыть HTTP-сессии, остановить ScriptHost, дождаться потока цикла (таймаут 3 с).
- `ExecutorBridge.shutdown(timeout=3.0)` отменяет все `Job`, останавливает `AsyncLoopThread` (отмена задач, ожидание ≤ таймаута) и отклоняет новую работу с `ExecutorStoppedError`; повторный запуск остановленного цикла не поддерживается. `ExecutorBridge.run` вызывается только из главного потока.

## 6. Состояние UI

- **Источник истины для сохранённых данных** — сервисы `app.services` поверх `core.storage`. UI вызывает команды (`create_request`, `rename_item`, `move_item`, `delete_item`, `save_request`), сервис сохраняет на диск и испускает сигнал (`item_added`, `item_changed`, `item_removed`, `collection_reloaded`). Модели дерева и вкладки обновляются по сигналам.
- **TabState** (по одному на вкладку): `kind` (request / collection / folder / environment / globals / runner / example), `origin_ref` (id сохранённой сущности или `None` для нового), `draft` (глубокая копия модели), `is_dirty` (сравнение `draft` с сохранённой версией), `last_result`, `is_preview`, `ui_state` (выбранная под-вкладка, позиции скролла).
- **SessionState** — список открытых вкладок, активная вкладка, черновики; сохраняется в `.local/session.json` с debounce 1 с и при выходе (T-046).
- Undo/redo — только внутри текстовых полей (штатный Qt). Глобального undo нет (как в Postman); удаление защищено подтверждением и корзиной (T-087).

## 7. Хранилище

Подробно — [`DATA_MODEL.md`](DATA_MODEL.md) §3. Кратко:
- Воркспейс = папка: `collections/*.json`, `environments/*.json`, `globals.json`, `requester.workspace.json`.
- Локальное (не для git): `.local/` — current values, сессия, cookies, история (SQLite), токены, прогоны раннера.
- Секреты: keyring.
- Запись атомарная: `*.tmp` → `fsync` → `os.replace`; предыдущая версия → `*.bak`.
- Перед записью проверяется `mtime` и размер: если файл изменён или удалён извне — `ConflictError`, пользователю предлагается перезагрузить (`reload()`) или перезаписать (`overwrite=True`). Детали API — DATA_MODEL.md §3.1.

## 8. Ошибки

```
RequesterError
 +-- ValidationError          (некорректные данные модели/ввода)
 +-- StorageError             (чтение/запись воркспейса)
 |    +-- ConflictError       (файл изменён извне)
 |    +-- MigrationError
 +-- ImportError_             (импорт: формат не распознан, битый файл) — имя без конфликта со встроенным
 +-- TransportError(kind)     kind: DNS | CONNECT | TIMEOUT | TLS | PROXY | PROTOCOL | CANCELLED | TOO_LARGE | OTHER
 +-- AuthError                (не удалось применить auth, OAuth-ошибка)
 +-- ScriptError              (ошибка/таймаут скрипта; содержит строку и traceback)
 +-- RunnerError
```

- Каждая ошибка, видимая пользователю, имеет `user_message` (коротко, по-человечески) и `details` (технические подробности для консоли/кнопки «Details»).
- Необработанные исключения ловит глобальный обработчик (`sys.excepthook`, `threading.excepthook`, обработчик asyncio-цикла): лог + неблокирующий диалог «Something went wrong» с кнопкой «Copy details». Приложение не падает.

## 9. Логи и приватность

- `logging` stdlib; файл `<logs>/requester.log`, ротация 5 × 5 МБ; в dev-режиме — ещё и консоль.
- Redaction-фильтр маскирует значения `Authorization`, `Proxy-Authorization`, `Cookie`, `Set-Cookie`, параметров `token`, `access_token`, `client_secret`, `password`, а также значения секретных переменных (их список передаётся фильтру).
- **Реализация (T-006, `app/logging_setup.py`).** `RedactionFilter` вешается на **хендлеры** (фильтр логгера не срабатывает для записей дочерних логгеров) и маскирует сообщение (после подстановки аргументов), текст исключения и stack. Шаблоны: значения четырёх заголовков выше (в виде строки `Name: value`, repr словаря/кортежа и JSON — до конца строки или закрывающей кавычки); параметры, имя которых заканчивается на `token`, `secret`, `password`, `passwd`, `pwd`, `api_key`/`api-key`, `secret_key`/`secret_access_key`, `sig`/`signature` (`token=…`, `"password": "…"`, `csrf_token`, `X-Api-Key`, `aws_secret_access_key`, `?sig=…`; совпадает само ключевое слово, префикс остаётся в тексте); `Bearer <≥8 символов>`; «голый» JWT (`eyJ….….…`); пароль в URL (`scheme://user:pass@host`). Все шаблоны линейны по времени (без неограниченных префиксов; тест на 100 КБ патологических строк), потому что `redact` выполняется в вызывающем потоке под блокировкой хендлера и при сборке отчёта об ошибке в главном потоке. Сбой форматирования записи (`log.info("%s %s", 1)`) фильтр не пробрасывает: сообщение заменяется запасным текстом вместе с `repr` аргументов (они тоже маскируются). Значения секретов — `get_redaction_filter().add_secrets(values)` / `set_secrets` (значения короче 3 символов игнорируются, чтобы не портить текст). Маскирование идемпотентно; маска — `***`.
- Уровень `--log-level` применяется к логгеру `requester`; корневой логгер остаётся на `WARNING`, а `urllib3`, `urllib3_future`, `niquests`, `qh3`, `keyring`, `asyncio`, `PySide6`, `httpx`, `httpx2`, `httpcore`, `httpcore2`, `h2`, `hpack` зафиксированы на `WARNING` (фактический HTTP-движок — httpx2 + httpcore2 + truststore по ADR-002; niquests и urllib3 оставлены на случай спайков), чтобы отладочный вывод HTTP-библиотек (может содержать заголовки) не попадал в лог. Ротация: `requester.log` + 5 архивных файлов `.1…​.5` по 5 МБ. Консоль — если сборка не frozen и есть `stderr`.
- Те же функции (`redact`) применяются к тексту диалога об ошибке и к «Copy details» (п. 8). Консольный лог `requester run` (`logging.basicConfig` в `main.py`) тоже получает `RedactionFilter`; T-072 должен сохранить это при переносе логирования в `cli`.
- В логах приложения нет тел запросов/ответов. Тела видны только в консоли приложения (в памяти) и в истории (с маскированием секретов).

## 10. Расширяемость (реестры)

| Реестр | Где | Как добавить элемент |
|---|---|---|
| Типы авторизации | `core.auth.registry` | Класс `AuthHandler` + `ui_schema()`; UI-форма строится автоматически |
| Генераторы кода | `core.codegen.registry` | Класс `CodeGenerator` с `id`, `label`, `language`, `options_schema`, `generate()` |
| Импортёры | `core.importers.registry` | `Importer.detect(data) -> confidence`, `import_(data) -> ImportResult` |
| Динамические переменные | `core.variables.dynamic` | Функция + описание + пример |
| Форматтеры ответа | `ui.response.formatters` | Форматтер по MIME-типу (JSON, XML, HTML, text, image, binary) |
| Сниппеты скриптов | `core.scripting.snippets` | Название + код |

## 11. Конфигурация и пути

| Что | Где (Windows, по умолчанию) |
|---|---|
| Настройки приложения `settings.json` | `%APPDATA%\Requester\settings.json` (`platformdirs.user_config_dir`) |
| Воркспейс по умолчанию | `%LOCALAPPDATA%\Requester\workspaces\default` (`user_data_dir`) |
| Логи | `%LOCALAPPDATA%\Requester\Logs` (`user_log_dir`) |
| Состояние окна | `settings.json` → `ui` (геометрия, сплиттеры) |
| Портативный режим | Если рядом с исполняемым файлом есть `portable.flag` или передан `--portable` — всё в `./data` |

Аргументы командной строки GUI: `--workspace PATH`, `--portable`, `--log-level LEVEL`, `--reset-ui`, `--version`.

**Реализация (T-006).**
- `app/paths.py`: `resolve_paths(portable=, base_dir=) -> AppPaths(config_dir, data_dir, log_dir, portable)`; свойства `settings_file`, `log_file`, `default_workspace` (`<data_dir>/workspaces/default`); `ensure_dirs()` создаёт config/data/log, но **не** воркспейс (его создаёт storage). `platformdirs` вызывается с `appauthor=False`, для конфигурации `roaming=True` (`%APPDATA%\Requester`).
- «Рядом с приложением» (`base_dir`): каталог исполняемого файла в frozen-сборке, иначе текущий рабочий каталог. `portable.flag` ищется только там. Портативная раскладка: `<base>/data/settings.json`, `<base>/data/workspaces/default`, `<base>/data/logs/requester.log`.
- Воркспейс при запуске: `--workspace`, иначе `settings.last_workspace`, иначе `default_workspace`; относительный путь делается абсолютным от CWD. `--reset-ui` сбрасывает секцию `ui` настроек.
- `app/context.py`: `AppContext(paths, workspace=, log_level=, console_log=, reset_ui=, install_hooks=)`. Порядок создания: каталоги → логирование → `ErrorReporter` (+хуки) → `SettingsService`. `close()` (идемпотентно, вызывается из `aboutToQuit` и `finally` в `run_gui`): сброс настроек на диск → снятие хуков → закрытие логов. Атрибуты: `paths`, `workspace_dir`, `logging`, `error_reporter`, `settings`. Следующие задачи (executor, workspace и др. сервисы) добавляются сюда же.
- `app/errors.py`: `ErrorReporter(QObject)`: `install()/uninstall()` (`sys.excepthook` — его же вызывает PySide6 для исключений в слотах, `threading.excepthook`), `attach_loop(loop)` для asyncio (вызывает executor в потоке цикла), `report(exc)`; сигнал `unhandled_error(ErrorReport)`. `ErrorReport`: `summary` (для `RequesterError` — `user_message`), `details` (версия, ОС, traceback, всё через `redact`), `source` (`main` / `thread` / `asyncio`). `KeyboardInterrupt` отдаётся прежнему хуку, `SystemExit` в потоке игнорируется; исключение подписчика сигнала не вызывает рекурсии.
- `ui/dialogs/error_dialog.py`: `ErrorDialogPresenter(reporter, parent_widget)` показывает немодальный `ErrorDialog` «Something went wrong» (краткий текст, «Show details», «Copy details», «Close»); пока диалог открыт, новые ошибки дописываются в его детали (счётчик «N more error(s)…», хранится не больше 20 последних), второй диалог не открывается.

## 12. CLI

`requester run ...` (T-072) использует `core.storage`/`core.importers`/`core.runner`/`core.execution` напрямую, без Qt и без `app`. `main.py` разбирает аргументы до импорта PySide6, поэтому CLI работает на машине без дисплея.
