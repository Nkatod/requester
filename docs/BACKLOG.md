# BACKLOG — карточки задач

> Статусы и исполнители — только в [`STATUS.md`](../STATUS.md). Здесь — содержание задач.
> Формат ID: `T-0XX` — задачи плана, `T-0XXa/b` — подзадачи при разбиении, `B-0XX` — баги.
> Размер: **S** — до ~300 строк кода с тестами, **M** — ~300–800, **L** — больше (желательно разбить перед стартом).
> «Зона» — файлы и папки, которые задача создаёт/меняет. Выход за зону — только по AGENTS.md §3.
> Отмечай `[x]` в критериях приёмки по мере выполнения.

Шаблон новой карточки:
```
### T-0XX · Название
**M? · лейн ? · P? · S|M|L · зависит от: T-…**
**Зона:** …
**Читать:** …
**Цель:** одно-два предложения.
**Шаги:**
1. …
**Критерии приёмки:**
- [ ] …
**Вне задачи:** …
```

---

# M0 — Foundation

### T-001 · Bootstrap uv-проекта, каркас пакета, линтеры
**M0 · лейн infra · P0 · S · зависит от: —**
**Зона:** `pyproject.toml`, `uv.lock`, `.python-version`, `src/requester/{__init__,__main__,main}.py`, `tests/test_smoke.py`, `README.md`, `.gitignore`, `.editorconfig`
**Читать:** PLAN.md §3 и §3.1, ARCHITECTURE.md §2, §11, AGENTS.md §6–7
**Цель:** рабочий проект на Python 3.14 + uv, который открывает пустое окно и проходит линтеры и тесты.
**Шаги:**
1. `uv init --package --name requester` (src-layout) или вручную; `.python-version` = `3.14`; `requires-python = ">=3.14,<3.15"`; build-backend — `uv_build` или `hatchling`.
2. Runtime-зависимости: `pyside6>=6.10`, `niquests` (может быть заменён по итогам T-002), `pydantic>=2.12`, `platformdirs`, `pygments`, `qtawesome`, `keyring`.
3. Dev-группа: `pytest`, `pytest-qt`, `pytest-cov`, `ruff`, `mypy` (остальное добавит T-003).
4. Точки входа: `[project.scripts] requester = "requester.main:main"` и `[project.gui-scripts] requesterw = "requester.main:main"` (без консольного окна на Windows).
5. `main.main()`: argparse (`--version`, `--workspace`, `--portable`, `--log-level`, `--reset-ui`; подкоманда `run` — заглушка «not implemented yet», без импорта Qt); GUI-путь — ленивый импорт PySide6, `QApplication` с `setOrganizationName/ApplicationName("Requester")`, пустой `QMainWindow` с заголовком «Requester», `sys.exit(app.exec())`.
6. Конфиги в `pyproject.toml`: ruff (`target-version = "py314"`, line-length 100, правила `E,F,W,I,UP,B,SIM,RUF,ASYNC,PTH,N`), ruff format; mypy (`python_version = "3.14"`, `strict = true` для `requester.core.*` и `requester.cli.*`, мягче для `ui`); pytest (`testpaths`, `qt_api = "pyside6"`, `addopts = "-ra"`).
7. `README.md`: требования, установка, запуск, тесты, раздел «Корпоративная сеть» (зеркало PyPI, `UV_NATIVE_TLS`, прокси, `UV_PYTHON_DOWNLOADS=never`) — по PLAN.md §3.1; ссылка на AGENTS.md и STATUS.md.
8. `.gitignore`: `.venv/`, `.dev-workspace/`, `*.sqlite`, `.pytest_cache/`, `.mypy_cache/`, `.ruff_cache/`, `dist/`, `build/`, `.idea/workspace.xml`.
9. `tests/test_smoke.py`: импорт пакета, `__version__`, создание главного окна через `qtbot`.
**Критерии приёмки:**
- [x] `uv sync` на чистой машине создаёт `.venv` с Python 3.14 (обычная сборка, не `t`).
- [x] `uv run requester` открывает пустое окно; `uv run requester --version` печатает версию **без** импорта PySide6 (проверка тестом через `sys.modules`).
- [x] `uv run pytest`, `uv run ruff check .`, `uv run ruff format --check .`, `uv run mypy` — зелёные.
- [x] `uv.lock` закоммичен.
**Вне задачи:** тема, настройки, логи (T-005, T-006).

### T-002 · Spike: проверка HTTP-движка на Python 3.14 / Windows
**M0 · лейн core-http · P0 · M · зависит от: T-001**
**Зона:** `spikes/http_engine/**` (одноразовые скрипты, можно удалить после задачи), `docs/spikes/http-engine.md`, `docs/DECISIONS.md` (ADR-002 → Accepted), `pyproject.toml` (зависимости)
**Читать:** DECISIONS.md ADR-002, ARCHITECTURE.md §4–5, DATA_MODEL.md §2.9
**Цель:** подтвердить или заменить niquests, зная ответы на все вопросы ниже до написания транспорта.
**Шаги (каждый пункт — ✅/⚠️/❌ + код-пример в отчёте, сравнить niquests и httpx2 + truststore):**
1. Установка на cp314 win_amd64: список зависимостей, наличие колёс, опциональные бинарные части (HTTP/3 — должен отключаться).
2. Доверие к сертификатам ОС: HTTPS к корпоративному хосту без доп. настроек; добавление своего CA-файла; `verify=False`.
3. Прокси: системный (реестр Windows через `urllib.request.getproxies()`), переменные окружения, явный HTTP-прокси, прокси с Basic-авторизацией, `NO_PROXY`. Выяснить, нужен ли в сети владельца PAC и NTLM/Kerberos на прокси (влияет на T-086, вопрос Q-2).
4. Клиентские сертификаты: PEM crt+key, ключ с паролем, PFX (через `cryptography`, если нужно).
5. Тайминги: какие фазы доступны (DNS, TCP, TLS, отправка, TTFB, загрузка) и как; что при переиспользованном соединении; где взять локальный/удалённый адрес, версию TLS, шифр, сертификат сервера.
6. HTTP/2: согласование по ALPN, принудительный HTTP/1.1, отключение HTTP/3.
7. Async: `AsyncSession` в отдельном потоке с собственным циклом; отмена запроса в полёте (`task.cancel()`) — соединение закрывается чисто; таймауты connect/read/total.
8. Редиректы: ручное следование (чтобы записать цепочку); смена метода на 303; удаление `Authorization` при смене хоста.
9. Ответ: заголовки с исходным порядком, регистром и дубликатами (`Set-Cookie` ×3); размер сжатого и распакованного тела; распаковка gzip/deflate/br/zstd.
10. Потоковая загрузка большого тела в файл с прогрессом и прерыванием по лимиту размера.
11. Полный контроль отправки: никаких незаметно добавленных заголовков (или способ их узнать/убрать), сохранение регистра, дубликаты заголовков, произвольный метод (`PURGE`), тело у GET.
12. Отключение встроенной обработки cookies (cookie jar ведём сами).
13. Отправка URL «как есть», без повторного кодирования (для `encode_url = false`).
**Критерии приёмки:**
- [x] `docs/spikes/http-engine.md` с таблицей по 13 пунктам для обоих кандидатов и выводом.
- [x] ADR-002 переведён в `Accepted` (или новая ADR с выбором альтернативы).
- [x] Зависимости в `pyproject.toml` соответствуют решению; `uv sync` зелёный.
- [x] Для каждого ⚠️/❌ — заведена задача-обходной путь или явно записано ограничение в PLAN.md §7.
**Вне задачи:** продакшен-код транспорта (T-013).

### T-003 · Тестовая инфраструктура
**M0 · лейн infra · P0 · M · зависит от: T-001**
**Зона:** `tests/conftest.py`, `tests/support/**`, `tests/architecture/**`, `tests/fixtures/**`, `pyproject.toml` (`[tool.pytest]`, dev-зависимости)
**Читать:** TESTING.md целиком, ARCHITECTURE.md §1
**Цель:** у всех следующих задач есть локальные HTTP/HTTPS/mTLS/HTTP2/прокси-серверы, фикстуры и архитектурные тесты.
**Шаги:**
1. Dev-зависимости: `starlette`, `uvicorn`, `hypercorn`, `trustme`, `syrupy`, `python-multipart`, `brotli` (для `/brotli`), `jsonschema`.
2. `tests/support/server.py`: Starlette-приложение по контракту TESTING.md §3 (кроме OAuth — можно заглушкой, полноценно в T-056); запуск uvicorn в фоновом потоке на свободном порту; `python -m tests.support.server --port --tls`.
3. `tests/support/tls.py`: trustme CA, серверный сертификат на `localhost`/`127.0.0.1`, клиентский сертификат (PEM и PFX).
4. `tests/support/proxy.py`: минимальный asyncio HTTP-прокси с CONNECT и опциональной Basic-авторизацией; счётчик проксированных запросов.
5. Фикстуры из TESTING.md §3–4 (`http_server`, `https_server`, `mtls_server`, `http2_server`, `proxy_server`, `slow_server`, `tmp_workspace`, `fake_secrets` — заглушки там, где модули ещё не готовы).
6. `conftest.py`: `QT_QPA_PLATFORM=offscreen` до создания QApplication; опция `--run-network`; регистрация маркеров.
7. `tests/architecture/test_layers.py`: AST-обход `src/requester/**` и проверка правил ARCHITECTURE.md §1; тест самого теста на временном нарушении.
8. `tests/fixtures/postman/`: файлы из TESTING.md §8 (содержимое — реалистичное, написанное вручную).
9. Самотесты `tests/support/test_server.py`: каждый эндпоинт отвечает по контракту (через `urllib.request` из stdlib, чтобы не зависеть от выбора HTTP-движка).
**Критерии приёмки:**
- [x] `uv run pytest tests/support tests/architecture -q` зелёный на Windows и Linux.
- [x] TLS и mTLS фикстуры работают; HTTP/2-фикстура помечена `http2`.
- [x] Архитектурный тест падает на специально созданном нарушении.
- [x] Фикстуры Postman присутствуют и валидны по JSON Schema коллекции v2.1/v2.0.
**Вне задачи:** мок OAuth в полном объёме (T-056).

### T-004 · Доменные модели (pydantic)
**M0 · лейн core-data · P0 · L · зависит от: T-001**
**Зона:** `src/requester/core/models/**`, `src/requester/core/errors.py`, `tests/unit/models/**`, `docs/DATA_MODEL.md` (синхронизация)
**Читать:** DATA_MODEL.md §1–2, §9; ARCHITECTURE.md §8
**Цель:** все сущности из DATA_MODEL.md §2 как pydantic v2-модели с сериализацией по правилам §1.
**Шаги:**
1. Модели §2.1–2.8 (сохраняемые) и §2.9–2.10 (выполнение, настройки); дискриминатор `kind` для `Folder | Request`.
2. Базовый класс с `model_config = ConfigDict(extra="forbid", validate_assignment=True)`; функции `to_json(model) -> str` (стабильный порядок, `exclude_defaults`, отступ 2, `\n` в конце) и `from_json`.
3. Фабрики: `new_request(name="Untitled Request")`, `new_collection(name)`, `new_folder(name)`, `new_environment(name)` с UUID.
4. Утилиты обхода дерева: `iter_items(collection)`, `find_item(collection, id) -> (item, parent_chain)`, `path_names(item)`.
5. `core/errors.py` — иерархия исключений из ARCHITECTURE.md §8.
6. Экспорт JSON Schema моделей: `uv run python -m requester.core.models.schema` → `docs/schema/*.json` (для справки).
**Критерии приёмки:**
- [x] Round-trip `from_json(to_json(x)) == x` для всех сохраняемых моделей (property-based или таблица примеров).
- [x] Значения по умолчанию совпадают с Postman (SSL verify, follow redirects, max redirects 10, encode URL, auth: запрос/папка — inherit, коллекция — noauth).
- [x] Пример коллекции из DATA_MODEL.md §3 загружается без ошибок (тест).
- [x] `mypy --strict` чистый для `core/models`.
**Вне задачи:** логика синхронизации URL (T-010), хранение (T-017).

> **Разбита на T-004a и T-004b** (менеджер, 2026-12-14). Родитель станет `DONE`, когда готовы обе части.

#### T-004a · Доменные модели: сохраняемые сущности, ошибки, утилиты
**M0 · лейн core-data · P0 · M · зависит от: T-001**
**Зона:** `src/requester/core/models/**` (кроме `schema.py`), `src/requester/core/__init__.py`, `src/requester/core/errors.py`, `tests/unit/models/**`, `docs/DATA_MODEL.md` (синхронизация)
**Читать:** DATA_MODEL.md §1, §2.1–2.8, §3, §9; ARCHITECTURE.md §8
**Шаги:** шаги 1 (только §2.1–2.8), 2, 3, 4, 5 родительской карточки T-004.
**Критерии приёмки:**
- [x] Round-trip `from_json(to_json(x)) == x` для всех сохраняемых моделей §2.1–2.8.
- [x] Значения по умолчанию совпадают с Postman (SSL verify, follow redirects, max redirects 10, encode URL, auth: запрос/папка — inherit, коллекция — noauth).
- [x] Пример коллекции из DATA_MODEL.md §3 загружается без ошибок (тест).
- [x] Иерархия ошибок из ARCHITECTURE.md §8 есть, у ошибок для пользователя — `user_message`.
- [x] `mypy --strict` чистый для `core/models` и `core/errors.py`.

#### T-004b · Доменные модели: выполнение, настройки, JSON Schema
**M0 · лейн core-data · P0 · S · зависит от: T-004a**
**Зона:** `src/requester/core/models/**` (новые модули для §2.9–2.10 и `schema.py`; правки модулей T-004a — только реэкспорт), `tests/unit/models/**`, `docs/schema/**`, `docs/DATA_MODEL.md` (синхронизация)
**Читать:** DATA_MODEL.md §1, §2.9–2.10; ARCHITECTURE.md §8
**Шаги:** шаг 1 (только §2.9–2.10) и шаг 6 родительской карточки T-004.
**Критерии приёмки:**
- [x] Модели §2.9–2.10 с теми же правилами сериализации, round-trip там, где модель сохраняемая.
- [x] `uv run python -m requester.core.models.schema` создаёт `docs/schema/*.json`.
- [x] `mypy --strict` чистый для `core/models`.

### T-005 · UI-фундамент: токены, темы, иконки, шрифты
**M0 · лейн ui · P0 · M · зависит от: T-001**
**Зона:** `src/requester/ui/theme/**`, `src/requester/ui/icons.py`, `src/requester/resources/**` (иконка приложения)
**Читать:** UI_SPEC.md §1–2, §9.5; DECISIONS.md ADR-009
**Цель:** единая стилизация из токенов, тёмная/светлая/системная тема, иконки и цвета методов.
**Шаги:**
1. `tokens.py`: все токены UI_SPEC.md §2 для dark/light; размеры и отступы.
2. `qss.py`: генерация QSS из токенов для всех стандартных виджетов (QMainWindow, QTabBar, QTreeView, QTableView, QHeaderView, QLineEdit, QPlainTextEdit, QComboBox, QPushButton с вариантами `primary/secondary/ghost/danger` через динамическое свойство `variant`, QToolButton, QSplitter::handle, тонкие QScrollBar, QMenu, QToolTip, QCheckBox, QRadioButton, QProgressBar).
3. `ThemeManager`: `apply(theme)`, сигнал `theme_changed`, режим `system` через `QStyleHints.colorScheme()` с реакцией на смену темы ОС; `palette()` для виджетов с ручной отрисовкой.
4. Шрифты: UI и моноширинный с цепочками запасных (UI_SPEC.md §2.3); масштаб из настроек.
5. `icons.py`: `icon(name, color_token=None, size=16)` поверх qtawesome (кэш), `method_color(method)`, `method_label(method)`, `status_color(code)`.
6. Иконка приложения (простая, своя, SVG + ICO).
7. Витрина: `uv run python -m requester.ui.theme.gallery` — все стилизованные виджеты, метки методов, статусы, переключатель темы.
**Критерии приёмки:**
- [x] Витрина корректно выглядит в обеих темах; переключение темы на лету без перезапуска.
- [x] Контраст `text.primary`/`text.secondary` к фону ≥ 4.5:1 (тест считает по токенам).
- [x] Никаких цветов «хардкодом» вне `tokens.py` (проверка grep-тестом по `#[0-9a-fA-F]{6}` в `ui/`, кроме `theme/`).
**Вне задачи:** раскладка главного окна (T-030).

### T-006 · Каркас приложения: пути, логи, настройки, ошибки, AppContext
**M0 · лейн app · P0 · M · зависит от: T-001, T-004**
**Зона:** `src/requester/app/{context,paths,logging_setup,errors}.py`, `src/requester/core/settings/**`, `src/requester/app/services/settings_service.py`, `src/requester/main.py` (подключение), `src/requester/ui/dialogs/error_dialog.py`
**Читать:** ARCHITECTURE.md §6, §8, §9, §11; DATA_MODEL.md §2.10; ADR-010
**Цель:** приложение знает, где хранить данные, пишет логи, загружает и сохраняет настройки, не падает от исключений.
**Шаги:**
1. `paths.py`: каталоги через platformdirs, портативный режим (`--portable` / `portable.flag`), создание каталогов.
2. `logging_setup.py`: файл с ротацией 5×5 МБ, консоль в dev, redaction-фильтр (ARCHITECTURE.md §9) с возможностью добавить значения секретов.
3. `core/settings`: загрузка/сохранение `AppSettings` (атомарная запись, значения по умолчанию, миграции, повреждённый файл → `.bak` + настройки по умолчанию + предупреждение).
4. `SettingsService(QObject)`: `get()`, `update(patch)`, сигнал `changed(section)`.
5. `errors.py`: `sys.excepthook`, `threading.excepthook`, хук для asyncio-цикла → лог + сигнал `unhandled_error`; UI-диалог «Something went wrong» с «Copy details» (не модальный, не более одного одновременно).
6. `AppContext`: создаёт сервисы в правильном порядке, закрывает их при выходе; передаётся в `MainWindow`.
7. CLI-аргументы из ARCHITECTURE.md §11 подключены.
**Критерии приёмки:**
- [ ] Настройки переживают перезапуск; повреждённый `settings.json` не ломает запуск.
- [ ] Лог-файл создаётся; токен в заголовке `Authorization` в лог не попадает (тест фильтра).
- [ ] Исключение в слоте кнопки показывает диалог, приложение продолжает работать (pytest-qt).
- [ ] `--portable` кладёт всё в `./data`.
**Вне задачи:** UI окна настроек (T-043).

---

# M1 — MVP

## Core

### T-010 · urlkit: разбор и сборка URL, query, path variables, кодирование
**M1 · лейн core-http · P0 · M · зависит от: T-004**
**Зона:** `src/requester/core/urlkit/**`, `tests/unit/urlkit/**`
**Читать:** DATA_MODEL.md §2.2 (инварианты), UI_SPEC.md §5.4 (Params)
**Цель:** надёжная работа с URL, содержащими `{{переменные}}`, с поведением как в Postman.
**Шаги:**
1. `parse(raw) -> UrlParts` (protocol, auth, host, port, path_segments, query: list[(key, value|None)], fragment), устойчивый к `{{var}}` в любом месте (в т. ч. `{{baseUrl}}` вместо схемы и хоста, `?` и `&` внутри переменной не ломают разбор).
2. `build(parts) -> str`.
3. Синхронизация: `apply_raw_change(url: Url, new_raw) -> Url` и `apply_query_change(url: Url, query) -> Url` по инвариантам DATA_MODEL.md §2.2; `extract_path_variables(raw) -> list[str]` (только сегменты пути, не порт).
4. Подстановка path variables при подготовке: `fill_path_variables(raw, values)`.
5. Кодирование по правилам «Encode URL automatically»: кодировать только то, что требует кодирования; уже закодированные `%XX` не трогать; `{{...}}` не кодировать (кодирование выполняется после резолва); режим «без кодирования» — как есть.
6. Схема по умолчанию `http://`, если не указана (как Postman). IDN → punycode, IPv6-литералы.
**Критерии приёмки:**
- [x] ≥ 60 табличных тестов, включая: `?a`, `?a=`, `?=b`, `&&`, `#frag`, `+`, юникод в пути и query, `{{var}}` с `?`/`&` внутри значения, повторяющиеся ключи, выключенные параметры, порт `:8080` vs path var `:id`.
- [x] Round-trip `build(parse(x)) == x` для «нормальных» URL.
**Вне задачи:** резолв переменных (T-011).

### T-011 · Движок переменных и динамические переменные
**M1 · лейн core-data · P0 · M · зависит от: T-004**
**Зона:** `src/requester/core/variables/**`, `src/requester/resources/dynamic/**`, `tests/unit/variables/**`
**Читать:** DATA_MODEL.md §4
**Цель:** резолв `{{...}}` по областям с приоритетами Postman и генерация динамических переменных.
**Шаги:**
1. `VariableContext`: области global, collection, environment, data, local; у каждой initial + current, флаги enabled и secret.
2. `resolve(text, ctx) -> Resolved(text, unresolved: list[str], used: list[VarRef])` — рекурсия ≤ 10, обнаружение циклов.
3. `lookup(name, ctx) -> VarRef | None` (значение, область, переопределена ли более узкой областью).
4. Динамические переменные (DATA_MODEL.md §4.3): обязательный набор + желательные; генератор с внедряемым `random.Random` и часами для детерминированных тестов; описание и пример у каждой.
5. `list_variables(ctx) -> list[VariableInfo]` для автодополнения (секреты маскированы).
**Критерии приёмки:**
- [ ] Тесты приоритетов всех пар областей, выключенных переменных, current vs initial, вложенных и циклических ссылок.
- [ ] Каждая обязательная динамическая переменная генерирует значение нужного формата (регулярные выражения в тестах); новое значение на каждое вхождение.
- [ ] Резолв строки из 1000 переменных < 10 мс.
**Вне задачи:** хранение current values (T-017), UI подсветки (T-033).

### T-012 · Исполнитель: asyncio-цикл в потоке и мост к Qt
**M1 · лейн app · P0 · M · зависит от: T-003, T-006**
**Зона:** `src/requester/app/executor.py`, `tests/ui/test_executor.py`
**Читать:** ARCHITECTURE.md §5, ADR-006
**Цель:** единый безопасный способ выполнять асинхронную работу вне UI-потока и получать результат сигналом.
**Шаги:**
1. `AsyncLoopThread`: старт/стоп, `submit(coro) -> concurrent.futures.Future`, `run_blocking(fn, *args)` через `loop.run_in_executor`.
2. `Job(QObject)`: сигналы `started`, `progress(object)`, `finished(object)`, `failed(object)`, `cancelled()`; `cancel()`; свойство `is_running`.
3. `ExecutorBridge.run(coro_factory, *, on_progress=None) -> Job`; передача прогресса из корутины через callback, безопасный для потоков.
4. Корректное завершение: отмена всех задач, ожидание потока ≤ 3 с, без предупреждений «Task was destroyed but it is pending».
**Критерии приёмки:**
- [ ] Сигналы приходят в главном потоке (проверка `QThread.currentThread()`).
- [ ] Отмена «спящей» корутины срабатывает ≤ 100 мс; исключение доходит до `failed`.
- [ ] 50 параллельных задач выполняются; при выходе нет висящих потоков.
**Вне задачи:** сама отправка HTTP (T-013, T-020).

### T-013 · HTTP-транспорт
**M1 · лейн core-http · P0 · L · зависит от: T-002, T-003, T-004**
**Зона:** `src/requester/core/http/**`, `tests/integration/http/**`
**Читать:** отчёт T-002, ARCHITECTURE.md §4, §8; DATA_MODEL.md §2.9, §2.10 (proxy, certificates)
**Библиотека (итог T-002, ADR-002):** `httpx2[http2,brotli]` + `truststore`. Обязательно учесть `docs/spikes/http-engine.md` §5: явный таймаут (по умолчанию 5 с), общий таймаут через `asyncio.timeout`, PFX → временные PEM, DNS-тайминг через свой `NetworkBackend` (IPv4 первым), URL «как есть» через подкласс `URL` (`raw_path`), свой cookie jar (`allowed_domains=[]`), `ctx.keylog_filename = None` (в окружении может быть `SSLKEYLOGFILE`).
**Цель:** отправка подготовленного запроса с полным контролем и полной информацией об ответе.
**Шаги:**
1. Протокол `HttpTransport` (async): `send(prepared, options, *, on_progress=None) -> ResponseData`, `close()`.
2. `TransportOptions` из настроек приложения + `RequestSettings`: таймауты, редиректы (follow, max, original method, auth header, referer), SSL verify, CA (ОС + файлы), клиентские сертификаты по host:port, прокси (system/env/custom + auth + bypass), HTTP-версия, лимит размера, `download_to`.
3. Реализация на выбранной библиотеке: пул сессий по хешу опций (keep-alive между запросами), отключённые встроенные cookies, точный набор заголовков.
4. Ручное следование редиректам с записью цепочки (`RedirectHop`).
5. Сбор `ResponseData`: заголовки с порядком/регистром/дубликатами, тело (в памяти или в файле), размеры (заголовки, тело, сжатое), тайминги (что доступно; `prepare`/`process` считаем сами), `NetworkInfo`, `request_sent` (то, что реально ушло, включая добавленное библиотекой).
6. Распаковка gzip, deflate, br, zstd (`compression.zstd` из stdlib).
7. Нормализация ошибок в `TransportError(kind, user_message, details)` (ARCHITECTURE.md §8) с человеческими сообщениями.
8. Отмена через `asyncio.CancelledError` → kind `CANCELLED`, соединение закрывается.
**Критерии приёмки (интеграционные тесты против серверов T-003):**
- [ ] Все методы, включая произвольный; дубликаты заголовков; тело у GET.
- [ ] Цепочка редиректов записана; 303 меняет метод; `Authorization` снимается при смене хоста, если не включено иное.
- [ ] Таймауты; TLS verify on/off; свой CA; mTLS (PEM и PFX); прокси с авторизацией; HTTP/2 (маркер).
- [ ] Загрузка 50 МБ в файл с прогрессом; прерывание по лимиту → `TOO_LARGE`.
- [ ] Распаковка всех четырёх кодировок; размеры сжатого/распакованного верны.
- [ ] Каждый вид ошибки (DNS, отказ соединения, таймаут, TLS, прокси, обрыв) даёт правильный `kind` и понятный текст.
**Вне задачи:** cookies (T-016), подготовка запроса (T-014).

> **Разбита на T-013a и T-013b** (менеджер, 2026-12-16; владелец подтвердил httpx2 + truststore). Родитель станет `DONE`, когда готовы обе части.

#### T-013a · HTTP-транспорт: ядро (отправка, ответ, ошибки, отмена)
**M1 · лейн core-http · P0 · M · зависит от: T-002, T-003, T-004**
**Зона:** `src/requester/core/http/**`, `tests/integration/http/**`
**Читать:** `docs/spikes/http-engine.md` (§5 и примеры), ARCHITECTURE.md §4, §8; DATA_MODEL.md §2.9, §2.10
**Шаги:** шаги 1, 2 (структура `TransportOptions` целиком, но реализуются только таймауты, SSL verify on/off, лимит размера, HTTP-версия по умолчанию), 3, 5 (кроме `NetworkInfo` и детальных таймингов — только `prepare/process/total` и то, что даётся «из коробки»), 6, 7, 8 родительской карточки T-013; редиректы не следуем (`follow_redirects` отключён, 3xx возвращается как есть).
**Критерии приёмки (интеграционные тесты против серверов T-003):**
- [ ] Все методы, включая произвольный; дубликаты заголовков и их регистр; тело у GET; URL «как есть» (`encode_url = false`).
- [ ] `request_sent` содержит ровно то, что ушло по сети (сверка с `/echo`).
- [ ] Распаковка gzip, deflate, br, zstd; размеры сжатого/распакованного верны; заголовки ответа с порядком/регистром/дубликатами (`Set-Cookie` ×3).
- [ ] Таймауты (connect/read/total через `asyncio.timeout`); отмена → `CANCELLED`, соединение закрыто.
- [ ] Каждый вид ошибки (DNS, отказ соединения, таймаут, TLS, обрыв) даёт правильный `kind` и понятный текст.
- [ ] Встроенный cookie jar клиента отключён; `keylog_filename = None`; значения заголовков (Authorization, Cookie) не попадают в логи.

#### T-013b · HTTP-транспорт: редиректы, TLS и сертификаты, прокси, HTTP/2, загрузка в файл, сетевая информация
**M1 · лейн core-http · P0 · M · зависит от: T-013a**
**Зона:** `src/requester/core/http/**`, `tests/integration/http/**`
**Читать:** `docs/spikes/http-engine.md` (§5), ARCHITECTURE.md §4, §8; DATA_MODEL.md §2.9, §2.10 (proxy, certificates)
**Шаги:** шаги 2 (CA, клиентские сертификаты, прокси, редиректы, `download_to`), 3 (пул сессий по хешу опций), 4, 5 (`NetworkInfo`, тайминги DNS/TCP/TLS/TTFB/download через события и свой `NetworkBackend`, IPv4 первым) родительской карточки T-013.
**Критерии приёмки (интеграционные тесты против серверов T-003):**
- [ ] Цепочка редиректов записана (`RedirectHop`); 303 меняет метод; `Authorization` снимается при смене хоста, если не включено иное; лимит редиректов.
- [ ] TLS verify on/off; свой CA поверх ОС; mTLS (PEM и PFX, ключ с паролем); прокси (system/env/custom + Basic-авторизация + bypass); HTTP/2 (маркер) и принудительный HTTP/1.1.
- [ ] Загрузка 50 МБ в файл с прогрессом; прерывание по лимиту → `TOO_LARGE`.
- [ ] `NetworkInfo` (адреса, TLS-версия, шифр, сертификат) и тайминги заполнены там, где доступны; для переиспользованного соединения — корректные нули.
- [ ] Пул соединений переиспользует keep-alive между запросами с одинаковыми опциями и не смешивает разные.

### T-014 · Подготовка запроса (prepare)
**M1 · лейн core-http · P0 · L · зависит от: T-010, T-011**
**Зона:** `src/requester/core/prepare/**`, `tests/unit/prepare/**`
**Читать:** ARCHITECTURE.md §4 (шаги 3–6), DATA_MODEL.md §2.3, §2.9, §4.2; UI_SPEC.md §5.4 (Headers)
**Цель:** превратить сохранённый запрос + контекст в точный `PreparedRequest`.
**Шаги:**
1. `effective_auth(request, chain) -> (Auth, source_label)` — наследование запрос → папки → коллекция; `noauth` останавливает.
2. Резолв переменных во всех местах из DATA_MODEL.md §4.2; список неразрешённых.
3. Query: только enabled; path variables; кодирование по `encode_url`.
4. Авто-заголовки (UI_SPEC.md §5.4 Headers) с учётом `disabled_auto_headers` и настройки `send_no_cache_header`; пользовательские перекрывают авто (без учёта регистра).
5. Тела: raw (UTF-8, `Content-Type` по языку, если пользователь не задал), urlencoded (кодирование как в Postman), form-data multipart (boundary, `content_type` полей, файлы потоково, относительные пути от `working_directory`), binary (поток файла, тип по `mimetypes`).
6. Применение auth через реестр (T-015) — интерфейсный вызов; до T-015 — заглушка.
7. «Отображаемая» версия запроса с маскированными секретами — для консоли и истории.
**Критерии приёмки:**
- [ ] Golden-тесты для каждого режима тела (байты multipart сравниваются с фиксированным boundary).
- [ ] Наследование auth на цепочке из 5 уровней; подпись источника верна.
- [ ] Приоритет заголовков и отключение авто-заголовков; `Content-Type` следует за языком raw.
- [ ] Отсутствующий файл в form-data → понятная ошибка, не исключение без текста.
**Вне задачи:** конкретные типы auth (T-015), отправка (T-013).

> **Разбита на T-014a и T-014b** (менеджер, 2026-12-16). Родитель станет `DONE`, когда готовы обе части.

#### T-014a · Prepare: auth-наследование, резолв, query, авто-заголовки, отображаемая версия
**M1 · лейн core-http · P0 · M · зависит от: T-010, T-011**
**Зона:** `src/requester/core/prepare/**` (кроме `body*`), `tests/unit/prepare/**` (кроме `test_body*`)
**Читать:** ARCHITECTURE.md §4 (шаги 3–6), DATA_MODEL.md §2.3, §2.9, §4.2; UI_SPEC.md §5.4 (Headers)
**Шаги:** шаги 1, 2, 3, 4, 6, 7 родительской карточки; тело запроса — через интерфейс `BodyBuilder` (протокол, который реализует T-014b; до тех пор заглушка/фейк в тестах).
**Критерии приёмки:**
- [ ] Наследование auth на цепочке из 5 уровней; подпись источника верна; `noauth` останавливает.
- [ ] Резолв переменных во всех местах DATA_MODEL §4.2, список неразрешённых.
- [ ] Приоритет заголовков (пользовательские перекрывают авто без учёта регистра), отключение авто-заголовков, `send_no_cache_header`.
- [ ] Query только enabled, path variables, кодирование по `encode_url`; секреты замаскированы в «отображаемой» версии.

#### T-014b · Prepare: тела запроса
**M1 · лейн core-http · P0 · M · зависит от: T-014a**
**Зона:** `src/requester/core/prepare/body*.py`, `tests/unit/prepare/test_body*`
**Читать:** DATA_MODEL.md §2.3, §2.9; ARCHITECTURE.md §4
**Шаги:** шаг 5 родительской карточки (raw, urlencoded, form-data multipart, binary) как реализация `BodyBuilder` из T-014a; `PreparedBody` совместим с транспортом T-013a (`PreparedBody.open()`).
**Критерии приёмки:**
- [ ] Golden-тесты для каждого режима тела (байты multipart сравниваются с фиксированным boundary).
- [ ] `Content-Type` следует за языком raw, если пользователь не задал; urlencoded кодируется как в Postman.
- [ ] Относительные пути файлов от `working_directory`; отсутствующий файл → понятная ошибка, не исключение без текста.

### T-015 · Авторизация: реестр + No Auth, Inherit, Basic, Bearer, API Key
**M1 · лейн core-http · P0 · S · зависит от: T-014**
**Зона:** `src/requester/core/auth/**`, `tests/unit/auth/**`
**Читать:** DATA_MODEL.md §2.4, ARCHITECTURE.md §10
**Цель:** расширяемая система авторизации с первыми типами.
**Шаги:**
1. Протокол `AuthHandler`: `type`, `label`, `description`, `ui_schema() -> list[FieldSpec]` (key, label, kind: text/password/select/checkbox/textarea, options, placeholder, help, secret), `async apply(prepared, config, ctx)`.
2. Реестр `get(type)`, `all()`.
3. Обработчики: `noauth`, `basic` (UTF-8, Base64), `bearer`, `apikey` (header или query; не дублировать, если пользователь задал такой же заголовок вручную — как Postman: пользовательский заголовок приоритетнее).
4. `inherit` разрешается в T-014; `unsupported` — ничего не делает, но предупреждает в консоли.
**Критерии приёмки:**
- [ ] Unit-тесты каждого обработчика; интеграционный тест с `/basic-auth` и `/bearer`.
- [ ] `ui_schema()` каждого типа покрывает все поля из DATA_MODEL.md §2.4.
**Вне задачи:** Digest (T-055), OAuth2 (T-056), прочие (T-085).

### T-016 · Cookie jar
**M1 · лейн core-http · P0 · M · зависит от: T-004**
**Зона:** `src/requester/core/cookies/**`, `tests/unit/cookies/**`
**Читать:** DATA_MODEL.md §5, SCRIPTING.md §4.7
**Цель:** cookies работают как в браузере/Postman и сохраняются между запусками.
**Шаги:**
1. Хранилище по правилам RFC 6265: домен (host-only/суффикс), путь, Secure, Expires/Max-Age, удаление истёкших; SameSite хранится (не применяется).
2. `store_from_response(url, headers)` (включая шаги редиректа) и `cookie_header_for(url) -> str | None`.
3. Слияние с ручным заголовком `Cookie`: одноимённые значения пользователя приоритетнее.
4. Персистентность в `.local/cookies.json` (через storage-API T-017 или собственная атомарная запись по контракту DATA_MODEL.md §5).
5. API для менеджера: домены, список, добавить/изменить из строки `name=value; Path=…`, удалить, очистить домен/всё; allowlist доменов для скриптов.
**Критерии приёмки:**
- [ ] Тесты RFC-случаев (поддомены, путь, Secure на http, истечение, Max-Age=0).
- [ ] Round-trip сохранения; парсер строки cookie из менеджера.
**Вне задачи:** UI менеджера (T-045).

### T-017 · Хранилище воркспейса
**M1 · лейн core-data · P0 · L · зависит от: T-004**
**Зона:** `src/requester/core/storage/**`, `tests/unit/storage/**`, `tests/integration/storage/**`
**Читать:** DATA_MODEL.md §3, §4.1, §9; ARCHITECTURE.md §7; ADR-004
**Цель:** надёжное чтение/запись коллекций, окружений, globals и локального состояния.
**Шаги:**
1. `Workspace.open(path)` / `Workspace.create(path, name)`; `requester.workspace.json`; `.local/` с `.gitignore`.
2. Репозитории: `CollectionRepo`, `EnvironmentRepo`, `GlobalsRepo`, `LocalStateRepo` (current values, активное окружение, раскрытые узлы, allowlist cookies).
3. Атомарная запись (tmp → fsync → `os.replace`), `.bak` предыдущей версии; имя файла `slug--shortid.json`; переименование файла при смене имени.
4. Проверка внешних изменений по mtime → `ConflictError`; метод `reload()`.
5. Миграции по DATA_MODEL.md §9 (реестр + тест на фиктивную v0 → v1).
6. Порядок коллекций и окружений в `requester.workspace.json`.
7. API current values: `get_current(scope, owner_id, name)`, `set_current(...)`, `persist(...)`, `reset(...)`; хук для SecretStore (T-058).
**Критерии приёмки:**
- [ ] CRUD-тесты; исключение посреди записи не портит файл (тест с подменой `os.replace`).
- [ ] Внешнее изменение файла обнаруживается.
- [ ] Загрузка воркспейса со 100 коллекциями по 50 запросов < 1 с.
**Вне задачи:** история (T-018), секреты (T-058), корзина (T-087).

> **Разбита на T-017a и T-017b** (менеджер, 2026-12-14). Родитель станет `DONE`, когда готовы обе части.

#### T-017a · Хранилище: воркспейс, репозитории, атомарная запись, миграции
**M1 · лейн core-data · P0 · M · зависит от: T-004**
**Зона:** `src/requester/core/storage/**`, `tests/unit/storage/**`, `tests/integration/storage/**`
**Читать:** DATA_MODEL.md §3, §4.1, §9; ARCHITECTURE.md §7; ADR-004
**Шаги:** шаги 1, 2 (только `CollectionRepo`, `EnvironmentRepo`, `GlobalsRepo`), 3, 4, 5, 6 родительской карточки T-017.
**Критерии приёмки:**
- [ ] CRUD-тесты; исключение посреди записи не портит файл (тест с подменой `os.replace`).
- [ ] Внешнее изменение файла обнаруживается (`ConflictError`, `reload()`).
- [ ] Загрузка воркспейса со 100 коллекциями по 50 запросов < 1 с.
- [ ] Миграции: реестр + тест на фиктивную v0 → v1.

#### T-017b · Хранилище: LocalStateRepo и current values
**M1 · лейн core-data · P0 · S · зависит от: T-017a**
**Зона:** `src/requester/core/storage/**` (новые модули `local_state*`), `tests/unit/storage/**`
**Читать:** DATA_MODEL.md §4.1; ARCHITECTURE.md §7
**Шаги:** `LocalStateRepo` (current values, активное окружение, раскрытые узлы, allowlist cookies) и шаг 7 родительской карточки T-017 (API `get_current/set_current/persist/reset`, хук для SecretStore T-058).
**Критерии приёмки:**
- [ ] Current values переживают перезапуск; `persist/reset` работают по областям.
- [ ] Хук для SecretStore вызывается для секретных переменных, значения секретов не пишутся в `.local/` открытым текстом при подключённом SecretStore.

### T-018 · История (SQLite)
**M1 · лейн core-data · P0 · S · зависит от: T-004**
**Зона:** `src/requester/core/history/**`, `tests/unit/history/**`
**Читать:** DATA_MODEL.md §6, §2.10 (`history`)
**Цель:** быстрая история запросов с политикой хранения.
**Шаги:**
1. Схема и миграции (`meta.schema_version`), WAL.
2. `add(entry)`, `list_grouped_by_day(limit, offset, search)`, `get(id)`, `delete(id)`, `delete_day(date)`, `clear()`.
3. Усечение тела до `max_body_kb`, маскирование секретов (передаётся список значений).
4. Политика хранения (`max_entries`, `max_age_days`) — при открытии и каждые 100 вставок.
5. Все методы синхронные; вызываются из потока исполнителя (не из UI).
**Критерии приёмки:**
- [ ] Тесты всех операций и политики хранения.
- [ ] Выборка страницы при 10 000 записей < 50 мс.

### T-019 · Шина событий и модель консоли
**M1 · лейн core-data · P0 · S · зависит от: T-004**
**Зона:** `src/requester/core/events/**`, `tests/unit/events/**`
**Читать:** ARCHITECTURE.md §3, UI_SPEC.md §7.3
**Цель:** единый поток событий для консоли, раннера и UI.
**Шаги:**
1. Типы событий: `RequestStarted`, `RequestCompleted` (сеть, отправленный запрос, метаданные и превью тела ответа), `RequestFailed`, `ScriptLog`, `ScriptError`, `Warning` (например, неразрешённые переменные), `RunnerProgress`.
2. `EventBus`: потокобезопасная публикация/подписка; колбэки вызываются в потоке публикации.
3. `ConsoleBuffer`: кольцевой буфер (размер из настроек), очистка, фильтрация по уровням/тексту.
**Критерии приёмки:**
- [x] Тесты порядка, потокобезопасности (публикация из 10 потоков), переполнения буфера.

### T-020 · Пайплайн выполнения и RequestService
**M1 · лейн app · P0 · M · зависит от: T-012, T-013, T-014, T-015, T-016, T-019, T-023**
**Зона:** `src/requester/core/execution/**`, `src/requester/app/services/request_service.py`, `tests/integration/execution/**`
**Читать:** ARCHITECTURE.md §4, §6
**Цель:** сквозная отправка запроса из состояния вкладки с записью истории, cookies, событий и current values.
**Шаги:**
1. `ExecutionPipeline.execute(request, chain, ctx, options) -> ExecutionResult` — шаги 1, 3–8, 10 из ARCHITECTURE.md §4; хуки `before_prepare`/`after_response` для скриптов (пустые до T-052).
2. `RequestService.send(tab_state) -> Job` через `ExecutorBridge`: сбор контекста из `EnvironmentService`, запись в историю через `HistoryService`, cookies через `CookieService`, события через `ConsoleService` (сервисы — T-023).
3. Поддержка «Send and Download» (`download_to`).
**Критерии приёмки:**
- [ ] Интеграционный тест: переменные окружения + Bearer, унаследованный от коллекции → `/echo` получает резолвленные значения; запись в истории; cookie сохранена; события в консоли.
- [ ] Отмена `Job` прерывает запрос; ошибка транспорта попадает в результат, а не в исключение UI.
**Вне задачи:** скрипты (T-052).

### T-021 · Импорт Postman (коллекции v2.0/v2.1, окружения, globals)
**M1 · лейн core-data · P0 · L · зависит от: T-004**
**Зона:** `src/requester/core/importers/{__init__,registry}.py`, `src/requester/core/importers/postman/**`, `tests/unit/importers/postman/**`
**Читать:** DATA_MODEL.md §8, TESTING.md §8
**Цель:** перенести данные из Postman без потерь.
**Шаги:**
1. Реестр импортёров: `detect(data) -> confidence`, `import_(data, *, source_name) -> ImportResult(collections, environments, globals, report)`.
2. Импортёр коллекций v2.1 и v2.0 по таблице маппинга DATA_MODEL.md §8; неизвестные поля — в `extras`.
3. Импортёр окружений и globals.
4. `ImportReport`: количество папок/запросов/переменных, предупреждения (JS-скрипты, GraphQL, неподдерживаемые auth, отсутствующие файлы form-data), ошибки.
5. Битый файл → `ImportError_` с понятным текстом, без падения.
**Критерии приёмки:**
- [ ] Golden-тесты на всех фикстурах TESTING.md §8.
- [ ] Отчёт импорта содержит ожидаемые предупреждения.
- [ ] Данные `extras` сохраняются (проверка через to_json).
**Вне задачи:** экспорт (T-060), UI (T-044).

> **Разбита на T-021a и T-021b** (менеджер, 2026-12-14). Родитель станет `DONE`, когда готовы обе части.

#### T-021a · Импорт Postman: реестр, отчёт, окружения и globals
**M1 · лейн core-data · P0 · M · зависит от: T-004**
**Зона:** `src/requester/core/importers/{__init__,registry,report}.py`, `src/requester/core/importers/postman/{__init__,environment}.py`, `tests/unit/importers/**` (кроме `postman/test_collection*`), `tests/fixtures/**` — только чтение
**Читать:** DATA_MODEL.md §8 (окружения, globals), TESTING.md §8
**Шаги:** шаги 1, 3, 4 (структура `ImportReport` и предупреждения для окружений), 5 родительской карточки T-021. Реестр должен позволять подключить импортёр коллекций (T-021b) без правок реестра.
**Критерии приёмки:**
- [ ] Golden-тесты на фикстурах окружения и globals из TESTING.md §8 (`dev.postman_environment.json`, `workspace.postman_globals.json`).
- [ ] `detect` отличает коллекцию, окружение и globals; битый файл (`broken.json`) → `ImportError_` с понятным текстом, без падения.
- [ ] Секретные переменные (`type: secret`) переносятся как secret; значения не попадают в отчёт и логи.

#### T-021b · Импорт Postman: коллекции v2.0/v2.1
**M1 · лейн core-data · P0 · M · зависит от: T-021a**
**Зона:** `src/requester/core/importers/postman/{collection,mapping}.py` (+ регистрация в `postman/__init__.py`), `tests/unit/importers/postman/test_collection*`
**Читать:** DATA_MODEL.md §8, TESTING.md §8
**Шаги:** шаги 2 и 4 (предупреждения для коллекций: JS-скрипты, GraphQL, неподдерживаемые auth, отсутствующие файлы form-data) родительской карточки T-021.
**Критерии приёмки:**
- [ ] Golden-тесты на всех коллекционных фикстурах TESTING.md §8 (basic, bodies, auth, scripts, examples, legacy v2.0, broken_schema).
- [ ] Отчёт импорта содержит ожидаемые предупреждения.
- [ ] Данные `extras` сохраняются (проверка через to_json).

### T-022 · Импорт cURL
**M1 · лейн core-data · P1 · M · зависит от: T-004, T-010**
**Зона:** `src/requester/core/importers/curl/**`, `tests/unit/importers/curl/**`, `tests/fixtures/curl/**`
**Читать:** DATA_MODEL.md §2.1–2.3
**Цель:** превращать команду cURL в запрос (вставка в строку URL и импорт).
**Шаги:**
1. Склейка многострочных команд: bash `\`, cmd `^`, PowerShell `` ` ``; разбор кавычек (POSIX и Windows); `curl.exe`.
2. Флаги: `-X/--request`, `-H/--header`, `-d/--data`, `--data-raw`, `--data-ascii`, `--data-binary`, `--data-urlencode` (несколько — через `&`), `-F/--form` (`@file`, `;type=`), `-u/--user`, `-b/--cookie`, `-A/--user-agent`, `-e/--referer`, `-k/--insecure`, `-L/--location`, `--compressed`, `-G/--get`, `--url`, `-I/--head`, `--http1.1`, `--http2`, `--oauth2-bearer`, `-T/--upload-file`; `-x/--proxy` — игнор с предупреждением; неизвестные — предупреждения.
3. Вывод метода (POST при наличии данных), типа тела (urlencoded по умолчанию для `-d`, JSON — если `Content-Type: application/json`), Basic auth из `-u`.
4. `is_curl(text) -> bool` для автоопределения при вставке.
**Критерии приёмки:**
- [ ] ≥ 40 тестов, включая «Copy as cURL (bash)» и «(cmd)» из DevTools Chrome/Edge и PowerShell-вариант.

### T-023 · Сервисы приложения (данные + Qt-сигналы)
**M1 · лейн app · P0 · M · зависит от: T-006, T-012, T-016, T-017, T-018, T-019**
**Зона:** `src/requester/app/services/{workspace_service,environment_service,history_service,cookie_service,console_service}.py`, `tests/ui/services/**`
**Читать:** ARCHITECTURE.md §3, §6
**Цель:** единая точка доступа UI к данным: команды + сигналы об изменениях, чтобы UI-лейн не зависел от пайплайна отправки.
**Шаги:**
1. `WorkspaceService`: открыть/создать воркспейс, команды над коллекциями (create/rename/duplicate/move/delete item, save request, reorder) с сохранением через storage и сигналами `item_added`, `item_changed`, `item_removed`, `collection_reloaded`; обработка `ConflictError`.
2. `EnvironmentService`: список окружений, Globals, активное окружение, current values (persist/reset), построение `VariableContext` для запроса; реализация `VariableProvider` для T-033; сигналы `active_changed`, `variables_changed`.
3. `HistoryService`: операции T-018 через `ExecutorBridge.run_blocking`, сигнал `entry_added`.
4. `CookieService`: обёртка cookie jar, сигнал `cookies_changed`.
5. `ConsoleService`: адаптер `EventBus` → Qt-сигналы с батчингом раз в 100 мс.
6. Регистрация сервисов в `AppContext`.
**Критерии приёмки:**
- [ ] pytest-qt: команды меняют файлы на диске и испускают сигналы; current values пишутся только в `.local`.
- [ ] Ни один метод сервиса не блокирует UI-поток дольше 50 мс на воркспейсе 100 × 50.
**Вне задачи:** отправка запросов (T-020), импорт (T-044).

## UI

### T-030 · Главное окно и раскладка
**M1 · лейн ui · P0 · M · зависит от: T-005, T-006**
**Зона:** `src/requester/ui/main_window.py`, `src/requester/ui/shell/**`, `tests/ui/test_main_window.py`
**Читать:** UI_SPEC.md §3 целиком
**Цель:** каркас окна как в Postman, в который встраиваются остальные экраны.
**Шаги:**
1. Header bar: меню приложения (File/Edit/View/Help — пункты из UI_SPEC.md §3.1, ещё не реализованные — disabled), переключатель воркспейса (пока: текущий + «Open folder…»), поле поиска (заглушка), кнопки Settings и Help.
2. Левый icon rail + `QStackedWidget` сайдбара с заглушками разделов; сворачивание по клику на активный раздел и по Ctrl+\.
3. Центральная область workbench (заглушка), правая контекстная панель с вертикальными иконками (заглушки), status bar с кнопками (Console, Cookies, Runner, Trash, Two-pane).
4. Сплиттеры с минимальными размерами; two-pane (ответ справа/снизу) — режим, который учитывают T-035/T-037.
5. Сохранение и восстановление: геометрия, сплиттеры, раздел сайдбара, свёрнутость (в `settings.ui`); `--reset-ui`.
6. Регистрация действий меню в `ShortcutRegistry` (если T-048 ещё не готов — локальный словарь с TODO-ссылкой на T-048).
**Критерии приёмки:**
- [ ] Раскладка соответствует макету UI_SPEC.md §3 в обеих темах.
- [ ] Состояние окна восстанавливается после перезапуска (pytest-qt: закрыть/создать окно).
- [ ] Окно корректно ведёт себя при 1280×720 и на 4K с масштабом 150 %.

### T-031 · Виджет KeyValueTable (+ Bulk Edit)
**M1 · лейн ui · P0 · M · зависит от: T-005**
**Зона:** `src/requester/ui/widgets/kv_table/**`, `tests/ui/widgets/test_kv_table.py`
**Читать:** UI_SPEC.md §9.1, §5.4 (Params, Headers, Body form-data)
**Цель:** универсальная таблица ключ-значение для params, headers, urlencoded, form-data, переменных.
**Шаги:**
1. `QTableView` + модель: колонки настраиваются (чекбокс, Key, Value, Description, Type, Content-Type, Initial/Current value).
2. Пустая строка-«приглашение» внизу; удаление при наведении; перетаскивание строк; выключенные строки — серые.
3. Редакторы ячеек подключаемые (по умолчанию `QLineEdit`; T-033 подменит на `VariableLineEdit`); для form-data — выбор Text/File и выбор файлов.
4. Bulk Edit: переключение в `QPlainTextEdit` (`key: value`, `//` — выключено) и обратно без потерь.
5. Вставка многострочного `Key: Value`/`key=value` в ячейку Key → несколько строк.
6. Read-only режим (авто-заголовки) с работающими чекбоксами.
7. Навигация Tab/Shift+Tab/Enter; сигнал `changed` с debounce.
**Критерии приёмки:**
- [ ] pytest-qt: добавление, правка, удаление, переключение, перестановка, bulk round-trip, вставка.
- [ ] 1000 строк прокручиваются без задержек.

### T-032 · Виджет CodeEditor
**M1 · лейн ui · P0 · L · зависит от: T-005**
**Зона:** `src/requester/ui/widgets/code_editor/**`, `src/requester/ui/formatters/**` (beautify/pretty), `tests/ui/widgets/test_code_editor.py`, `tests/unit/formatters/**`
**Читать:** UI_SPEC.md §9.2, §6.2
**Цель:** редактор/просмотрщик кода для тела запроса, ответа и скриптов.
**Шаги:**
1. `QPlainTextEdit` с колонкой номеров строк, подсветкой текущей строки, парными скобками.
2. `QSyntaxHighlighter` на Pygments (json, xml, html, javascript, python, text) с инкрементальным состоянием по блокам; цвета из токенов темы.
3. Панель поиска/замены (Ctrl+F/Ctrl+H): regex, регистр, целое слово, счётчик, подсветка всех совпадений; переход к строке (Ctrl+G).
4. Перенос строк, read-only, масштаб Ctrl+колесо, автоотступ, табы → пробелы по настройкам.
5. «Большой режим» (> 2 МБ или > 50 000 строк): без подсветки, с баннером.
6. Форматтеры: JSON pretty на уровне токенов (без потери точности чисел, с дубликатами ключей) — работает и для ответа, и для Beautify; Beautify JSON с `{{var}}` (временная замена плейсхолдерами); XML/HTML pretty; проверка синтаксиса JSON с пометкой строки ошибки.
7. Точка расширения для подсветки переменных (T-033).
**Критерии приёмки:**
- [ ] 5 МБ JSON открывается в read-only ≤ 1 с (тест производительности, маркер `slow`).
- [ ] Beautify сохраняет `{{var}}` и числа `12345678901234567890` и `0.1000000000000000055511151231257827` как есть.
- [ ] Поиск/замена и переход к строке покрыты тестами.
**Вне задачи:** сворачивание блоков (T-084).

### T-033 · VariableLineEdit и подсветка переменных
**M1 · лейн ui · P0 · M · зависит от: T-005, T-011**
**Зона:** `src/requester/ui/widgets/variables/**`, `tests/ui/widgets/test_variables.py`
**Читать:** UI_SPEC.md §9.3, DATA_MODEL.md §4
**Цель:** поля ввода, которые показывают и помогают вводить `{{переменные}}`.
**Шаги:**
1. Однострочный редактор с подсветкой токенов `{{...}}` (resolved/unresolved/dynamic) — на базе `QPlainTextEdit` в однострочном режиме или `QLineEdit` с собственной отрисовкой (выбрать, обосновать в коде).
2. Автодополнение по `{{`: переменные (имя, превью значения, бейдж области), затем динамические; фильтрация по вводу; Enter/Tab вставляет и закрывает скобки.
3. Карточка при наведении: значение, область, редактирование current value, «Unresolved Variable» с кнопками добавления.
4. Интерфейс `VariableProvider` (список, резолв, запись) — реализация в `app`, чтобы виджет не зависел от сервисов.
5. Миксин подсветки переменных для `CodeEditor`.
6. Подключение как редактора ячеек в `KeyValueTable`.
**Критерии приёмки:**
- [ ] pytest-qt: подсветка обновляется при смене окружения; автодополнение вставляет `{{name}}`; правка в карточке меняет current value в нужной области.

### T-034 · Вкладки workbench
**M1 · лейн ui · P0 · M · зависит от: T-030**
**Зона:** `src/requester/ui/workbench/**`, `src/requester/app/state/tab_state.py`, `tests/ui/test_tabs.py`
**Читать:** UI_SPEC.md §5.1, ARCHITECTURE.md §6
**Цель:** вкладки как в Postman: preview, грязное состояние, подтверждения, восстановление закрытых.
**Шаги:**
1. `TabState` и `TabManager` (открыть/активировать по `origin_ref`, закрыть, дублировать, переупорядочить, «reopen closed»).
2. Своя отрисовка вкладок: метка метода, имя, курсив preview, точка/крестик, ширины.
3. Контекстное меню, средняя кнопка, `+`, выпадающий список всех вкладок с поиском.
4. Диалог сохранения при закрытии грязной вкладки; Force Close.
5. Горячие клавиши вкладок (UI_SPEC.md §8).
6. Регистрация типов содержимого вкладок (фабрика по `kind`).
**Критерии приёмки:**
- [ ] pytest-qt: preview заменяется при одинарном клике по другому запросу и закрепляется при правке; повторное открытие активирует существующую; диалог при закрытии грязной.

### T-035 · Редактор запроса: URL, Params, Headers, Body, Settings
**M1 · лейн ui · P0 · L · зависит от: T-010, T-031, T-032, T-033, T-034**
**Зона:** `src/requester/ui/request/**` (кроме `auth/`, `scripts/`), `tests/ui/request/**`
**Читать:** UI_SPEC.md §5.2–5.4
**Цель:** основная рабочая поверхность Postman.
**Шаги:**
1. Breadcrumb с переименованием на месте; Save / Save As (диалог выбора коллекции/папки).
2. Строка URL: метод (цвета, свой метод), `VariableLineEdit`, Send/Send and Download/Cancel (кнопки, сигналы — логика в T-038), Enter = Send; хук для вставки cURL (T-044).
3. Вкладка Params: Query Params ↔ URL (через urlkit), Path Variables.
4. Вкладка Headers: пользовательские + «N hidden» авто-заголовки (список берётся из `core.prepare` без отправки), отключение авто-заголовков.
5. Вкладка Body: режимы, raw с языком и Beautify, form-data с файлами, urlencoded, binary; данные режимов не теряются при переключении.
6. Вкладка Settings: переключатели `RequestSettings` с «Restore default».
7. Счётчики и точки в заголовках вкладок; ссылка Cookies; плейсхолдер Scripts (до T-053).
8. Любое изменение → `TabState.draft` → `is_dirty`.
**Критерии приёмки:**
- [ ] pytest-qt: синхронизация URL ↔ Params (включая выключенные параметры), path variables, переключение режимов тела без потерь, `Content-Type` следует за языком raw, Save/Save As.

### T-036 · Вкладка Authorization (общий виджет)
**M1 · лейн ui · P0 · M · зависит от: T-015, T-035**
**Зона:** `src/requester/ui/request/auth/**`, `tests/ui/request/test_auth_tab.py`
**Читать:** UI_SPEC.md §5.4 (Authorization), DATA_MODEL.md §2.4
**Цель:** форма авторизации, строящаяся по `ui_schema()`, для запроса, папки и коллекции.
**Шаги:**
1. Выбор типа (из реестра) + описание; форма по схеме с `VariableLineEdit`, паролями с show/hide, select, checkbox.
2. Inherit: текст об источнике (`effective_auth`) со ссылкой на родителя; для коллекции нет пункта Inherit.
3. Значения всех типов сохраняются при переключении (`configs`).
4. Виджет переиспользуется в настройках коллекции/папки (T-040).
**Критерии приёмки:**
- [ ] pytest-qt: переключение типов без потерь; текст Inherit обновляется при изменении auth родителя.

### T-037 · Просмотр ответа
**M1 · лейн ui · P0 · L · зависит от: T-030, T-032**
**Зона:** `src/requester/ui/response/**`, `src/requester/ui/widgets/popover.py`, `tests/ui/response/**`
**Читать:** UI_SPEC.md §6 целиком
**Цель:** ответ отображается так же информативно, как в Postman.
**Шаги:**
1. Строка заголовка: вкладки Body/Cookies/Headers/Test Results (последняя — заглушка до T-054), статус с подсказкой, время, размер, сеть; поповеры (водопад таймингов, размеры, сеть).
2. Body: Pretty/Raw/Preview, автоопределение формата, ручной выбор, поиск, копирование, перенос строк; изображения; HTML-превью без сети и скриптов; бинарные данные с hex-превью; «слишком большой ответ».
3. Headers и Cookies — таблицы с копированием.
4. Состояния: пусто, загрузка (спиннер, таймер, Cancel), ошибка (с подсказками и «View in Console»), отменено, скачано.
5. Save Response → Save to a file; меню `...` → Clear response.
6. Декодирование по charset (включая cp1251), с запасным вариантом и пометкой.
**Критерии приёмки:**
- [ ] pytest-qt на данных `ResponseData`: JSON/XML/HTML/text/image/binary/large/error/empty; поповеры содержат значения из модели.

### T-038 · Отправка из UI (Send-флоу)
**M1 · лейн ui · P0 · M · зависит от: T-020, T-035, T-037**
**Зона:** `src/requester/ui/request/send_controller.py`, связки в `ui/request/**` и `ui/response/**`, `tests/e2e/test_send.py`
**Читать:** ARCHITECTURE.md §4–6, UI_SPEC.md §5.3, §6.4
**Цель:** Ctrl+Enter отправляет запрос текущей вкладки и показывает ответ, не блокируя UI.
**Шаги:**
1. Send/Ctrl+Enter/Enter в URL → `RequestService.send(tab_state)`; кнопка превращается в Cancel; ответ хранится в `TabState.last_result`.
2. Send and Download → диалог сохранения → потоковая запись → уведомление с «Open folder».
3. Параллельная отправка из нескольких вкладок; повторная отправка в той же вкладке во время выполнения невозможна (кнопка — Cancel).
4. Неразрешённые переменные → предупреждение в консоль (запрос отправляется).
**Критерии приёмки:**
- [ ] E2E: ввести URL `/echo`, Ctrl+Enter → 200 в просмотрщике, запись в истории, событие в консоли.
- [ ] Во время `/delay/1000` таймер UI-потока продолжает тикать (тест «UI не блокируется»).

### T-039 · Сайдбар коллекций
**M1 · лейн ui · P0 · L · зависит от: T-023, T-030, T-034**
**Зона:** `src/requester/ui/sidebar/collections/**`, `src/requester/ui/dialogs/save_as.py` (общий диалог выбора места), `tests/ui/sidebar/test_collections.py`
**Читать:** UI_SPEC.md §4.1, ARCHITECTURE.md §6
**Цель:** дерево коллекций с полным набором операций Postman.
**Шаги:**
1. `QAbstractItemModel` поверх `WorkspaceService` с обновлением по сигналам; делегат отрисовки (метка метода, `...` при наведении).
2. Создание коллекции/папки/запроса, переименование на месте (F2/Ctrl+E), дублирование (Ctrl+D), удаление (Del, подтверждение), «Copy as cURL» (до T-061 — скрыто), Move… (диалог).
3. Drag&drop с проверками; сохранение порядка.
4. Фильтр по имени и URL с подсветкой и раскрытием.
5. Одинарный клик — preview-вкладка, двойной — закреплённая; Enter — открыть.
6. Пустое состояние; сохранение раскрытых узлов в `LocalState`.
**Критерии приёмки:**
- [ ] pytest-qt: CRUD и перемещения отражаются на диске; фильтр по 5000 запросам ≤ 100 мс.

### T-040 · Вкладка настроек коллекции и папки
**M1 · лейн ui · P1 · M · зависит от: T-036, T-039**
**Зона:** `src/requester/ui/collection_settings/**`, `tests/ui/test_collection_settings.py`
**Читать:** UI_SPEC.md §7.1
**Цель:** Overview, Authorization, Variables (и заготовки Scripts/Runs).
**Шаги:**
1. Overview: имя, описание Markdown (редактор + просмотр через `QTextBrowser.setMarkdown`).
2. Authorization: виджет T-036.
3. Variables (коллекция): таблица Variable / Initial / Current, Persist All, Reset All, фильтр.
4. Scripts и Runs — плейсхолдеры с пометкой задач T-053/T-071.
5. Save, грязное состояние через `TabState`.
**Критерии приёмки:**
- [ ] Изменения сохраняются; auth коллекции сразу влияет на «Inherit» в открытых запросах.

### T-041 · Окружения: сайдбар, редактор, селектор, Quick Look
**M1 · лейн ui · P0 · L · зависит от: T-023, T-030, T-031, T-033**
**Зона:** `src/requester/ui/sidebar/environments/**`, `src/requester/ui/environment_editor/**`, `src/requester/ui/workbench/env_selector.py`, `tests/ui/test_environments.py`
**Читать:** UI_SPEC.md §4.2, §5.1, §7.2; DATA_MODEL.md §4.1
**Цель:** полноценная работа с окружениями и Globals.
**Шаги:**
1. Список в сайдбаре: Globals сверху, окружения, активное отмечено; меню `...`.
2. Вкладка редактора: таблица ✓/Variable/Type/Initial/Current, маскирование секретов, Persist All/Reset All, фильтр, Save.
3. Селектор окружения справа от вкладок (поиск в списке), сохранение выбора в `LocalState`.
4. Quick Look (поповер с активным окружением и Globals, ссылки Edit).
5. Смена окружения мгновенно обновляет подсветку переменных во всех открытых вкладках.
**Критерии приёмки:**
- [ ] pytest-qt: создание/переименование/удаление/дублирование; current values пишутся только в `.local`; переключение окружения меняет резолв.

### T-042 · Сайдбар истории
**M1 · лейн ui · P1 · M · зависит от: T-023, T-030, T-034**
**Зона:** `src/requester/ui/sidebar/history/**`, `tests/ui/test_history_sidebar.py`
**Читать:** UI_SPEC.md §4.3
**Цель:** история по дням с открытием, сохранением и удалением.
**Шаги:**
1. Ленивая подгрузка групп (страницами) через `HistoryService` в потоке исполнителя.
2. Строки, подсказки, кнопки при наведении, меню групп, Clear all, переключатель «Save responses».
3. Открытие в новой вкладке (с ответом, если сохранён); «Save to collection» через общий диалог Save As.
4. Обновление при новых запросах без перезагрузки списка.
**Критерии приёмки:**
- [ ] pytest-qt: появление новой записи после отправки; удаление записи и дня; поиск.

### T-043 · Окно настроек (включая прокси и сертификаты)
**M1 · лейн ui · P0 · M · зависит от: T-006, T-013**
**Зона:** `src/requester/ui/settings/**`, `tests/ui/test_settings_dialog.py`
**Читать:** UI_SPEC.md §7.5, DATA_MODEL.md §2.10
**Цель:** все настройки из `AppSettings` редактируются в UI и применяются без перезапуска.
**Шаги:**
1. Разделы General, Themes, Shortcuts (read-only список из реестра, если готов T-048), Data, Certificates, Proxy, About.
2. Certificates: «Use OS trust store», список доп. CA-файлов, таблица клиентских сертификатов (host, port, CRT/KEY/PFX, пароль → keyring через временный `SecretStore`-адаптер, до T-058 — предупреждение).
3. Proxy: системный, переменные окружения, свой (типы, хост, порт, авторизация, bypass); кнопка «Test proxy» (запрос к введённому пользователем URL).
4. Применение изменений сразу (сигнал `SettingsService.changed` → пересоздание пула сессий транспорта).
5. About: версии приложения, Python, Qt/PySide6, HTTP-библиотеки; лицензии.
**Критерии приёмки:**
- [ ] Изменение таймаута/SSL/прокси влияет на следующий запрос без перезапуска (интеграционный UI-тест с `proxy_server`).
- [ ] Пароли не попадают в `settings.json`.

### T-044 · Диалог импорта и вставка cURL
**M1 · лейн ui · P0 · M · зависит от: T-021, T-022, T-039**
**Зона:** `src/requester/ui/import_export/import_dialog.py`, `src/requester/app/services/import_service.py`, `tests/ui/test_import_dialog.py`
**Читать:** UI_SPEC.md §7.6, §5.3
**Цель:** привычный импорт из Postman и cURL.
**Шаги:**
1. Диалог: drop-зона, поле вставки текста/URL, выбор файлов и папок; ссылка — загрузка через транспорт с текущими настройками прокси (только по действию пользователя).
2. Автоопределение через реестр импортёров; список найденного с чекбоксами и предупреждениями; конфликты (Replace / Import as copy).
3. Импорт в фоне, итоговый toast; новые коллекции раскрыты в сайдбаре.
4. Перетаскивание файлов на главное окно открывает диалог.
5. Вставка cURL в строку URL → замена содержимого вкладки + toast с Undo.
**Критерии приёмки:**
- [ ] E2E: импорт фикстур Postman → коллекции в сайдбаре → отправка запроса из импортированной коллекции.
- [ ] Вставка cURL из DevTools создаёт правильный запрос.

### T-045 · Менеджер cookies
**M1 · лейн ui · P1 · S · зависит от: T-023, T-030**
**Зона:** `src/requester/ui/cookies/**`, `tests/ui/test_cookie_manager.py`
**Читать:** UI_SPEC.md §7.7
**Цель:** просмотр и правка cookie jar как в Postman.
**Шаги:**
1. Модальное окно: добавление домена, список доменов с «чипами» cookies, редактор строки cookie, удаление, очистка домена.
2. Вкладка Domains Allowlist.
3. Открытие из status bar и ссылки «Cookies» в редакторе запроса.
**Критерии приёмки:**
- [ ] Правка cookie влияет на следующий запрос (`/cookies`).

### T-046 · Черновики и восстановление сессии
**M1 · лейн app · P1 · M · зависит от: T-023, T-034**
**Зона:** `src/requester/app/state/session_state.py`, интеграция в `ui/workbench/**`, `tests/ui/test_session_restore.py`
**Читать:** ARCHITECTURE.md §6, DATA_MODEL.md §3 (`session.json`)
**Цель:** открытые вкладки и несохранённые правки переживают перезапуск и падение.
**Шаги:**
1. Сериализация списка вкладок, порядка, активной вкладки, `draft` для грязных, `ui_state`, метаданных последнего ответа (тело ≤ 1 МБ, по настройке).
2. Запись в `.local/session.json` с debounce 1 с и при выходе (атомарно).
3. Восстановление при старте; вкладки удалённых сущностей открываются как несохранённые с предупреждением.
4. Настройка `autosave_drafts`.
**Критерии приёмки:**
- [ ] Тест: изменить запрос, «убить» процесс (без нормального выхода), запустить — правки на месте.

### T-047 · Панель консоли
**M1 · лейн ui · P1 · M · зависит от: T-023, T-030**
**Зона:** `src/requester/ui/console/**`, `tests/ui/test_console.py`
**Читать:** UI_SPEC.md §7.3
**Цель:** консоль как в Postman для отладки запросов.
**Шаги:**
1. Нижняя панель (Ctrl+Alt+C, кнопка в status bar), модель поверх `ConsoleService` с батчингом.
2. Записи запросов с раскрытием (Network, Request/Response Headers/Body), записи логов с уровнями.
3. Фильтр уровней, поиск, Clear, timestamps, raw-лог, Hide network, копирование записи.
4. Автопрокрутка с паузой; ограничение числа записей.
**Критерии приёмки:**
- [ ] 1000 запросов подряд не замедляют UI (тест с фейковыми событиями).
- [ ] Ошибочный запрос виден с текстом ошибки.

### T-048 · Реестр горячих клавиш и справка
**M1 · лейн ui · P1 · S · зависит от: T-030**
**Зона:** `src/requester/ui/shortcuts.py`, `src/requester/ui/dialogs/shortcuts_dialog.py`, `tests/ui/test_shortcuts.py`
**Читать:** UI_SPEC.md §8
**Цель:** все сочетания UI_SPEC.md §8 в одном месте, без конфликтов.
**Шаги:**
1. `ShortcutRegistry`: id, сочетания по умолчанию, описание, контекст; создание `QAction`/`QShortcut`.
2. Перевод существующих сочетаний (T-030, T-034, T-035) на реестр.
3. Диалог справки (Ctrl+/), раздел Shortcuts в настройках.
**Критерии приёмки:**
- [ ] Тест конфликтов внутри контекста; все пункты UI_SPEC.md §8, относящиеся к готовым экранам, работают.

### T-049 · QA и стабилизация M1
**M1 · лейн qa · P0 · M · зависит от: все задачи M1**
**Зона:** `tests/e2e/**`, `docs/qa/M1.md`, исправления небольших багов (крупные — отдельные `B-0XX`)
**Читать:** TESTING.md §7 (M1), PLAN.md §5 (критерий выхода M1)
**Цель:** подтвердить, что M1 решает ежедневные задачи вместо Postman.
**Шаги:**
1. Пройти чек-лист M1 вручную, результат — в `docs/qa/M1.md`.
2. Автоматизировать демо-сценарий M1 как e2e-тест.
3. Завести баги, исправить мелкие; проверить бюджеты производительности.
**Критерии приёмки:**
- [ ] Все пункты чек-листа ✅ или имеют баг с приоритетом; демо-сценарий M1 зелёный в e2e.

---

# M2 — Скрипты, тесты, расширенная авторизация

### T-050 · Движок скриптов: ScriptHost-процесс
**M2 · лейн scripting · P0 · L · зависит от: T-004**
**Зона:** `src/requester/core/scripting/{engine,host,protocol}.py`, `tests/integration/scripting/**`
**Читать:** SCRIPTING.md §2, §3, §9, §10; ADR-003
**Цель:** безопасное (от зависаний) выполнение пользовательских скриптов.
**Шаги:**
1. Протокол `ScriptEngine.run(units, context, timeout_ms) -> ScriptRunResult`.
2. `SubprocessScriptEngine`: запуск `python -I -m requester.core.scripting.host` (в frozen-сборке — `multiprocessing` spawn + `freeze_support`), JSON Lines по SCRIPTING.md §10, пул из 1–2 «тёплых» процессов, таймаут → kill + новый процесс, ping/pong, shutdown.
3. `InProcessScriptEngine` с тем же API (тесты, отладка).
4. Компиляция каждого unit с именем файла-источника (`"<Get pet / Pre-request>"`) → корректные номера строк; очистка traceback от кадров движка.
5. Захват `print`/`console.*` с живой отправкой логов (`type: "log"`).
6. Каркас объекта `pm` (наполнение — T-051): контекст, сбор изменений переменных и запроса.
**Критерии приёмки:**
- [ ] `while True: pass` прерывается за timeout + 0,5 с, следующий запуск работает.
- [ ] `SyntaxError` и runtime-ошибки приходят с правильной строкой пользовательского кода.
- [ ] Оба движка проходят один и тот же набор тестов (параметризация).

### T-051 · API `pm` на Python
**M2 · лейн scripting · P0 · L · зависит от: T-050, T-011, T-013**
**Зона:** `src/requester/core/scripting/api/**`, `src/requester/core/scripting/snippets.py`, `tests/unit/scripting/**`
**Читать:** SCRIPTING.md §4–8
**Цель:** полный API из SCRIPTING.md §4, включая алиасы, expect DSL и `send_request`.
**Шаги:**
1. Области переменных (`pm.globals`, `pm.collection_variables`, `pm.environment`, `pm.iteration_data`, `pm.variables`) с записью изменений в результат.
2. `pm.request` (изменяемый в pre-request), `pm.response` (+ `.to.have/.to.be`), `pm.cookies` (+ jar с allowlist).
3. `pm.test` (декоратор, функция, `skip`), `pm.expect` (связки, `not_`, `deep`, все утверждения таблицы §4.5, минимальный `json_schema`).
4. `pm.send_request` (синхронно и с колбэком) через `HttpTransport` внутри ScriptHost с переданными опциями; результат — в `sent_requests`.
5. `pm.info`, `pm.execution` (`skip_request`, `set_next_request`, `location`), `console`.
6. camelCase-алиасы из SCRIPTING.md §1 и §4; понятный `AttributeError` для неподдерживаемого (`pm.visualizer`).
7. Метаданные API (имена, сигнатуры, docstring) — для автодополнения в T-053.
8. Сниппеты §8 как данные.
**Критерии приёмки:**
- [ ] Unit-тест на каждый член API.
- [ ] Все примеры из SCRIPTING.md §5 выполняются в тестах (извлекаются из markdown и запускаются с фейковым ответом).
- [ ] Сообщения `expect` в стиле `expected 404 to equal 200`.

### T-052 · Интеграция скриптов в пайплайн
**M2 · лейн app · P0 · M · зависит от: T-020, T-051**
**Зона:** `src/requester/core/execution/**` (хуки), `src/requester/app/services/request_service.py`, `tests/integration/execution/test_scripts_pipeline.py`
**Читать:** ARCHITECTURE.md §4, SCRIPTING.md §2, §9
**Цель:** порядок, семантика и последствия скриптов как в Postman.
**Шаги:**
1. Сбор цепочки скриптов коллекция → папки → запрос для каждого события; пропуск пустых и `language="javascript"` (предупреждение в консоль один раз за запрос).
2. Применение изменений запроса до резолва; применение изменений переменных к областям (current values, сохранение через storage/keyring), local-область на время выполнения.
3. `skip_request`; ошибки pre (запрос не отправляется) и post (ответ показывается); логи и тесты → `ExecutionResult` и события консоли; запросы из `send_request` → консоль.
**Критерии приёмки:**
- [ ] Тест порядка выполнения по логам; тесты семантики ошибок и `skip_request`; изменения окружения из скрипта видны в UI-сервисе и на диске (`.local`).

### T-053 · UI скриптов
**M2 · лейн ui · P0 · M · зависит от: T-032, T-040, T-052**
**Зона:** `src/requester/ui/scripts/**`, подключение в `ui/request/` и `ui/collection_settings/`, `tests/ui/test_scripts_tab.py`
**Читать:** UI_SPEC.md §5.4 (Scripts), SCRIPTING.md §8
**Цель:** редактирование скриптов на всех уровнях.
**Шаги:**
1. Вкладка Scripts: под-вкладки Pre-request/Post-response с точками, `CodeEditor` (Python, отступ 4, автоотступ после `:`), Ctrl+/ — комментарий.
2. Панель Snippets (сворачиваемая), вставка в позицию курсора с отступом.
3. Автодополнение `pm.` (`QCompleter` по метаданным API T-051).
4. Баннер для импортированных JS-скриптов + кнопки Show converted draft (скрыта до T-092) / Delete.
5. Тот же виджет — в настройках коллекции и папки.
**Критерии приёмки:**
- [ ] pytest-qt: вставка сниппета, сохранение скрипта в модели, баннер JS.

### T-054 · Test Results и логи скриптов в консоли
**M2 · лейн ui · P0 · S · зависит от: T-037, T-047, T-052**
**Зона:** `src/requester/ui/response/test_results.py`, правки `ui/console/**`
**Читать:** UI_SPEC.md §6.3, §7.3
**Цель:** результаты тестов и ошибки скриптов видны пользователю.
**Шаги:**
1. Вкладка Test Results: счётчик в заголовке, фильтр, строки PASS/FAIL/SKIP, блок ошибок скриптов сверху.
2. Логи скриптов в консоли с источником и строкой; клик по источнику открывает вкладку Scripts нужного уровня (если открыт запрос).
**Критерии приёмки:**
- [ ] pytest-qt на фейковом `ExecutionResult`; e2e: тест из SCRIPTING.md §5.2 отображается PASS.

### T-055 · Digest-авторизация
**M2 · лейн core-http · P1 · S · зависит от: T-003, T-015**
**Зона:** `src/requester/core/auth/digest.py`, `tests/integration/auth/test_digest.py`
**Читать:** DATA_MODEL.md §2.4
**Цель:** Digest как в Postman (с автоматическим повтором после 401).
**Шаги:**
1. MD5, MD5-sess, SHA-256, SHA-256-sess; qop `auth`, `auth-int`; nonce count, cnonce, opaque.
2. Поток: первый запрос → 401 с challenge → повтор с заголовком (если `disable_retry` выключен); ручные поля realm/nonce/… используются, если заданы.
3. `ui_schema()` с разделом Advanced.
**Критерии приёмки:**
- [ ] Тесты против `/digest-auth/*` для всех алгоритмов и qop.

### T-056 · OAuth 2.0: ядро
**M2 · лейн core-http · P1 · L · зависит от: T-013, T-015**
**Зона:** `src/requester/core/auth/oauth2/**`, `tests/support/oauth.py` (полноценный мок), `tests/integration/auth/test_oauth2.py`
**Читать:** DATA_MODEL.md §2.4 (oauth2), §3 (`oauth_tokens.json`), §7
**Цель:** получение, хранение, применение и обновление токенов OAuth 2.0.
**Шаги:**
1. Гранты: Authorization Code, Authorization Code + PKCE (S256/plain), Implicit, Password Credentials, Client Credentials; refresh token.
2. Authorization Code через системный браузер: локальный loopback-сервер `http://127.0.0.1:<port>/callback` (порт из Callback URL или свободный), state-проверка, отмена ожидания; режим «без браузера» — пользователь вставляет redirect URL вручную.
3. Client authentication: Basic-заголовок или в теле; доп. параметры авторизации и токена; audience/resource.
4. Хранилище токенов: метаданные в `.local/oauth_tokens.json`, значения — через `SecretStore` (до T-058 — в `.local` с пометкой).
5. Применение: заголовок `<prefix> <token>` или параметр URL; авто-refresh перед истечением, если включено.
6. Все HTTP-вызовы — через `HttpTransport` с настройками прокси/сертификатов; события в консоль.
**Критерии приёмки:**
- [ ] Интеграционные тесты каждого гранта против мока (браузер заменяется тестовым хуком, переходящим по authorize URL).
- [ ] Авто-refresh срабатывает на истёкшем токене.

### T-057 · OAuth 2.0: интерфейс
**M2 · лейн ui · P1 · M · зависит от: T-036, T-056**
**Зона:** `src/requester/ui/request/auth/oauth2/**`, `tests/ui/test_oauth2_ui.py`
**Читать:** UI_SPEC.md §5.4 (Authorization)
**Цель:** привычный по Postman интерфейс OAuth 2.0.
**Шаги:**
1. Секция «Current Token»: выбор токена, превью, header prefix, «Add auth data to».
2. Секция «Configure New Token»: поля по гранту (условная видимость).
3. «Get New Access Token»: окно прогресса (открыт браузер, ожидание, отмена) → «Authentication complete» → «Use Token»; ошибки с деталями.
4. «Manage Tokens»: список, удалить, удалить истёкшие.
**Критерии приёмки:**
- [ ] UI-тест полного цикла Client Credentials против мока; ручная проверка Authorization Code + PKCE.

### T-058 · Секреты в keyring
**M2 · лейн core-data · P1 · M · зависит от: T-017**
**Зона:** `src/requester/core/secrets/**`, интеграция в `core/storage`, `core/settings`, `app/services`; `tests/unit/secrets/**`, `tests/architecture/test_no_secrets_on_disk.py`
**Читать:** DATA_MODEL.md §7, §4.1; ARCHITECTURE.md §9
**Цель:** ни одного секрета в открытом виде на диске.
**Шаги:**
1. `SecretStore` (протокол), `KeyringSecretStore`, `FileSecretStore` (запасной, с предупреждением), `MemorySecretStore` (тесты).
2. Current values secret-переменных, пароль прокси, пароли клиентских сертификатов, токены и client secret OAuth → `SecretStore`.
3. Маскирование: UI (точки + глаз), консоль, история, логи (передача значений в redaction-фильтр).
4. Экспорт без секретов по умолчанию (флаг для T-060/T-065).
**Критерии приёмки:**
- [ ] Архитектурный тест: после e2e-сценария с секретами ни один файл в воркспейсе и каталоге настроек не содержит значения секрета.

### T-059 · QA и стабилизация M2
**M2 · лейн qa · P0 · S · зависит от: все задачи M2**
**Зона:** `tests/e2e/**`, `docs/qa/M2.md`
**Читать:** TESTING.md §7 (M2), PLAN.md §5
**Критерии приёмки:**
- [ ] Чек-лист M2 пройден; демо-сценарий M2 автоматизирован.

---

# M3 — Импорт/экспорт, генерация кода

### T-060 · Экспорт в Postman v2.1 (коллекции, окружения, globals)
**M3 · лейн core-data · P0 · M · зависит от: T-021**
**Зона:** `src/requester/core/exporters/postman/**`, `tests/unit/exporters/postman/**`
**Читать:** DATA_MODEL.md §8
**Цель:** обмен с коллегами, у которых есть Postman, и обратимость импорта.
**Шаги:**
1. Обратный маппинг DATA_MODEL.md §8 с восстановлением `extras` и `raw_postman` для unsupported auth.
2. JS-скрипты — без изменений; Python-скрипты — каждая строка закомментирована `// `, первая строка `// [requester-python]`; импортёр (T-021) распознаёт маркер и восстанавливает Python.
3. Окружения и globals; секреты — пустые значения, если не выбран экспорт с секретами.
**Критерии приёмки:**
- [ ] Round-trip: `import(export(import(f))) == import(f)` для всех фикстур.
- [ ] Экспорт валиден по JSON Schema Postman v2.1 (схема в `tests/fixtures`).

### T-061 · Кодоген: фреймворк + cURL и Python
**M3 · лейн core-data · P0 · M · зависит от: T-014**
**Зона:** `src/requester/core/codegen/**`, `tests/unit/codegen/**` (снапшоты syrupy)
**Читать:** ARCHITECTURE.md §10
**Цель:** «Code snippet» как в Postman.
**Шаги:**
1. `CodeGenerator`: `id`, `label`, `language`, `options_schema` (отступ — число/тип, trim body, follow redirects, timeout, multiline, длинные флаги, тип кавычек), `generate(prepared, options) -> str`.
2. Входные данные — `PreparedRequest` (переменные резолвлены, как в Postman); опция «оставить `{{var}}`».
3. Генераторы: cURL (bash/POSIX), cURL (Windows cmd), cURL (PowerShell, `curl.exe`), Python requests, Python http.client, Python (выбранная HTTP-библиотека проекта).
**Критерии приёмки:**
- [ ] Снапшоты для матрицы запросов (GET с query, JSON POST, form-data с файлом, urlencoded, Basic, Bearer, бинарное тело) × генераторы.
- [ ] Интеграционный тест: bash-cURL выполняется (если `curl` есть в системе) и `/echo` совпадает с отправкой из приложения.

### T-062 · Кодоген: остальные языки
**M3 · лейн core-data · P2 · M · зависит от: T-061**
**Зона:** `src/requester/core/codegen/generators/**`
**Цель:** JavaScript fetch, Node.js axios, Go net/http, Java HttpClient (11+), C# HttpClient, PowerShell Invoke-RestMethod, HTTPie, wget; опционально Kotlin OkHttp, PHP cURL, Rust reqwest.
**Критерии приёмки:**
- [ ] Снапшоты для той же матрицы; синтаксическая проверка там, где доступен компилятор/интерпретатор (маркер `slow`, пропуск при отсутствии).

### T-063 · Панель Code snippet и «Copy as cURL»
**M3 · лейн ui · P0 · S · зависит от: T-030, T-061**
**Зона:** `src/requester/ui/codegen/**`, правки контекстного меню сайдбара
**Читать:** UI_SPEC.md §7.8, §4.1
**Шаги:**
1. Правая панель: язык, настройки генератора, read-only редактор, Copy; обновление с debounce 300 мс.
2. Пункт «Copy as cURL» в меню запроса в сайдбаре.
**Критерии приёмки:**
- [ ] pytest-qt: смена языка и правка запроса обновляют сниппет.

### T-064 · Импорт OpenAPI 3.x / Swagger 2.0
**M3 · лейн core-data · P1 · L · зависит от: T-021**
**Зона:** `src/requester/core/importers/openapi/**`, `tests/fixtures/openapi/**`, `tests/unit/importers/openapi/**`
**Читать:** DATA_MODEL.md §2
**Цель:** коллекция из спецификации API.
**Шаги:**
1. JSON и YAML (зависимость PyYAML — запись в DECISIONS.md); 3.0, 3.1, Swagger 2.0.
2. Опции как в Postman: имена запросов (summary / operationId / URL), папки (по тегам / по путям), генерация примеров параметров и тел из схем (example → default → синтетическое значение по типу).
3. `servers` → переменная коллекции `baseUrl`; `securitySchemes` → auth коллекции (basic, bearer, apiKey, oauth2); path-параметры → `:name`.
4. Локальные `$ref` (включая циклы); внешние `$ref` — предупреждение.
**Критерии приёмки:**
- [ ] Фикстуры petstore (3.0, 3.1, 2.0) и одна «большая» спецификация импортируются; golden-тесты структуры.

### T-065 · Импорт HAR и бэкап воркспейса
**M3 · лейн core-data · P2 · M · зависит от: T-017, T-021**
**Зона:** `src/requester/core/importers/har/**`, `src/requester/core/exporters/backup/**`
**Цель:** импорт из DevTools и полный бэкап/восстановление.
**Шаги:**
1. HAR 1.2 → коллекция (одна папка на хост; опция «пропускать статику»: изображения, шрифты, css, js).
2. Бэкап: zip с коллекциями, окружениями, globals, `requester.workspace.json`, опционально `.local/state.json` без секретов; восстановление в новую или существующую папку (с подтверждением перезаписи).
3. Импорт дампа данных Postman («Export data», `backup.json` / zip) — коллекции и окружения из него.
**Критерии приёмки:**
- [ ] Тесты на HAR из Chrome и Firefox; бэкап → восстановление даёт идентичные файлы.

### T-066 · Интерфейс экспорта
**M3 · лейн ui · P0 · S · зависит от: T-039, T-041, T-060**
**Зона:** `src/requester/ui/import_export/export_dialogs.py`
**Шаги:**
1. Export из меню коллекции (формат: Postman v2.1 / Requester), окружения, globals; диалог сохранения; опция «включить секреты» с предупреждением.
2. File → Export Data… (бэкап, после T-065) и Import Data.
**Критерии приёмки:**
- [ ] Экспортированные файлы импортируются обратно через T-044.

### T-067 · QA и стабилизация M3
**M3 · лейн qa · P0 · S · зависит от: все задачи M3**
**Зона:** `docs/qa/M3.md`, `tests/e2e/**`
**Критерии приёмки:**
- [ ] Чек-лист TESTING.md §7 (M3) пройден.

---

# M4 — Runner и CLI

### T-070 · Движок Collection Runner
**M4 · лейн runner · P0 · L · зависит от: T-052**
**Зона:** `src/requester/core/runner/**`, `tests/integration/runner/**`, `tests/fixtures/data/**`
**Читать:** SCRIPTING.md §4.8, DATA_MODEL.md §3 (`runs/`), UI_SPEC.md §7.4
**Цель:** прогон коллекции/папки с итерациями и данными, как в Postman.
**Шаги:**
1. `RunConfig`: источник (коллекция/папка), выбранные запросы и порядок, итерации, задержка, data-файл (CSV с заголовком, JSON-массив объектов), окружение, опции (persist responses, keep variable values, use cookies, save cookies, stop on error, turn off logs).
2. Data-область для каждой итерации; local-область на весь прогон; `set_next_request` (по имени или id; `None` — стоп), `skip_request`.
3. `async run(config) -> AsyncIterator[RunnerEvent]` (started, request_started, request_finished, iteration_finished, finished, error); пауза, возобновление, стоп.
4. `RunResult`: по итерациям и запросам — статус, время, размер, тесты, ошибки; сводка; сохранение в `.local/runs/`.
5. Без опции keep variable values — изменения переменных откатываются после прогона.
**Критерии приёмки:**
- [ ] Тесты: 3 итерации × CSV; `set_next_request` (цикл с выходом); стоп по ошибке; пауза/продолжение; откат переменных.

### T-071 · Интерфейс Runner
**M4 · лейн ui · P0 · L · зависит от: T-040, T-070**
**Зона:** `src/requester/ui/runner/**`, подключение Runs в `ui/collection_settings/`
**Читать:** UI_SPEC.md §7.4
**Цель:** Runner как вкладка с конфигурацией, прогрессом и результатами.
**Шаги:**
1. Конфигурация: Run order (чекбоксы, drag&drop, Select/Deselect all, Reset), параметры и опции, предпросмотр data-файла.
2. Прогресс в реальном времени, Pause/Stop.
3. Результаты: сводка, вкладки фильтров, выбор итерации, строки запросов с тестами, панель деталей запроса/ответа; Run Again, New Run, Export Results (JSON).
4. Вкладка Runs в настройках коллекции — список прошлых прогонов с открытием.
5. Открытие: меню коллекции/папки «Run», status bar Runner.
**Критерии приёмки:**
- [ ] UI-тест: прогон фикстурной коллекции на 5 итераций с CSV, результаты и экспорт.
- [ ] UI отзывчив при прогоне 1000 запросов.

### T-072 · CLI `requester run` (аналог newman)
**M4 · лейн runner · P1 · M · зависит от: T-021, T-070**
**Зона:** `src/requester/cli/**`, `src/requester/main.py` (подкоманда), `tests/e2e/test_cli.py`
**Читать:** ARCHITECTURE.md §12
**Цель:** запуск коллекций в CI без GUI.
**Шаги:**
1. `requester run <файл коллекции | имя коллекции в --workspace>`; опции: `-e/--environment`, `-g/--globals`, `-d/--iteration-data`, `-n/--iteration-count`, `--delay-request`, `--folder` (несколько), `--env-var k=v`, `--global-var k=v`, `--timeout-request`, `-k/--insecure`, `--bail`, `-r/--reporters cli,json,junit`, `--reporter-json-export`, `--reporter-junit-export`, `--workspace`, `--color auto|on|off`, `--verbose`.
2. Принимает файлы Requester и Postman v2.0/v2.1 (через импортёры).
3. Репортеры: cli (дерево запросов + таблица сводки в стиле newman), json, junit (валидный XML).
4. Коды выхода: 0 — успех, 1 — есть упавшие тесты/ошибки запросов, 2 — ошибка выполнения, 3 — ошибка аргументов.
5. Не импортирует Qt (архитектурный тест + проверка `sys.modules`).
**Критерии приёмки:**
- [ ] E2E через subprocess против тестового сервера; JUnit проходит валидацию по схеме.

### T-073 · QA и стабилизация M4
**M4 · лейн qa · P0 · S · зависит от: все задачи M4**
**Зона:** `docs/qa/M4.md`
**Критерии приёмки:**
- [ ] Чек-лист TESTING.md §7 (M4) пройден.

---

# M5 — Паритет, полировка, поставка

### T-080 · Examples (сохранённые ответы)
**M5 · лейн ui · P1 · M · зависит от: T-037, T-039**
**Зона:** `src/requester/ui/examples/**`, правки `ui/response/` (Save as example) и сайдбара
**Цель:** Save Response → Save as example; примеры в дереве под запросом; вкладка примера (запрос + ответ, редактируемые); Duplicate/Rename/Delete.
**Критерии приёмки:**
- [ ] Пример сохраняется в коллекции, экспортируется в Postman (`response[]`) и импортируется обратно.

### T-081 · Правая панель: Documentation и Info
**M5 · лейн ui · P2 · S · зависит от: T-030**
**Зона:** `src/requester/ui/shell/context_panels/**`
**Цель:** описание запроса в Markdown (просмотр/редактирование) и Info (id, даты, коллекция, путь к файлу).
**Критерии приёмки:**
- [ ] Описание сохраняется в модели и видно после импорта из Postman.

### T-082 · Быстрый поиск Ctrl+K
**M5 · лейн ui · P1 · M · зависит от: T-039, T-041**
**Зона:** `src/requester/ui/search/**`, `src/requester/app/services/search_service.py`
**Цель:** палитра поиска по запросам (имя, URL), папкам, коллекциям, окружениям; нечёткое совпадение; открытие по Enter.
**Критерии приёмки:**
- [ ] Поиск по 5000 элементам ≤ 50 мс на ввод.

### T-083 · Find & Replace по воркспейсу
**M5 · лейн ui · P2 · M · зависит от: T-082**
**Зона:** `src/requester/ui/search/find_replace.py`, `src/requester/app/services/search_service.py`
**Цель:** поиск текста в URL, заголовках, телах, скриптах, переменных с заменой (выборочной и массовой) и предпросмотром.
**Критерии приёмки:**
- [ ] Замена сохраняется в файлы; отмена до применения.

### T-084 · Ответ: сворачивание, JSON-дерево, фильтр JSONPath
**M5 · лейн ui · P1 · M · зависит от: T-037**
**Зона:** `src/requester/ui/widgets/code_editor/folding.py`, `src/requester/ui/response/json_tree.py`, `src/requester/core/jsonpath/**`
**Цель:**
1. Сворачивание блоков JSON/XML в `CodeEditor` (маркеры на полях, свернуть всё/развернуть всё).
2. Вид «Tree» для JSON (ленивое построение, копирование пути и значения).
3. Фильтр ответа по JSONPath (своя минимальная реализация: `$`, `.key`, `['key']`, `[n]`, `[*]`, `..key`, срезы; без новой зависимости или с ADR).
**Критерии приёмки:**
- [ ] 5 МБ JSON: дерево открывается ≤ 1 с; фильтр покрыт unit-тестами.

### T-085 · Дополнительные типы авторизации
**M5 · лейн core-http · P2 · L · зависит от: T-036**
**Зона:** `src/requester/core/auth/{awsv4,ntlm,oauth1,jwt}.py`, формы по `ui_schema()`
**Цель:** AWS Signature v4 (своя реализация подписи), NTLM/Negotiate (через `pyspnego` — ADR), OAuth 1.0 (HMAC-SHA1/SHA256, PLAINTEXT), JWT Bearer (генерация токена HS256/RS256 — через `cryptography` для RS — ADR).
**Критерии приёмки:**
- [ ] AWS SigV4 — по официальным тест-векторам; OAuth1 — по тест-векторам RFC 5849; NTLM — ручная проверка в корпоративной сети (если доступна).

### T-086 · PAC-файлы и авторизация на прокси (NTLM/Kerberos)
**M5* · лейн core-http · P1 · M · зависит от: T-013, T-043**
> *Поднять в M1, если ответ на Q-2 — «нужно».
**Зона:** `src/requester/core/http/proxy/**`, правки `ui/settings/` (Proxy)
**Цель:** работа за корпоративным прокси с PAC и/или NTLM/Kerberos.
**Шаги:**
1. PAC: загрузка по URL/файлу, вычисление `FindProxyForURL` (библиотека `pypac` или аналог — ADR; либо системный WinHTTP API на Windows).
2. Авторизация на прокси Negotiate/NTLM (`pyspnego`) с текущими учётными данными Windows.
**Критерии приёмки:**
- [ ] Ручная проверка в сети владельца; unit-тесты выбора прокси по PAC.

### T-087 · Корзина
**M5 · лейн ui · P2 · M · зависит от: T-039**
**Зона:** `src/requester/core/storage/trash.py`, `src/requester/ui/trash/**`
**Цель:** удалённые коллекции/папки/запросы/окружения попадают в `.local/trash/` на 30 дней; окно Trash (status bar) с Restore и Delete permanently.
**Критерии приёмки:**
- [ ] Восстановление возвращает элемент на прежнее место (или в корень коллекции, если родителя нет).

### T-088 · Русский перевод интерфейса
**M5 · лейн ui · P2 · S · зависит от: T-049**
**Зона:** `src/requester/resources/i18n/**`, настройка языка в Settings
**Цель:** `.ts`/`.qm` для русского; переключение языка (с перезапуском).
**Критерии приёмки:**
- [ ] Все строки M1–M4 переведены; тест на отсутствие строк без `tr()` (статический анализ).

### T-089 · Производительность
**M5 · лейн qa · P1 · M · зависит от: T-049**
**Зона:** профилирование и точечные правки (каждая крупная правка — отдельный `B-0XX`)
**Цель:** выполнить бюджеты AGENTS.md §6.5 на реалистичных данных (воркспейс 100 коллекций × 50 запросов, история 5000, ответы до 50 МБ).
**Критерии приёмки:**
- [ ] Отчёт `docs/qa/performance.md` с замерами до/после; все бюджеты выполнены или задокументированы исключения.

### T-090 · Сборка для Windows
**M5 · лейн infra · P1 · M · зависит от: T-049**
**Зона:** `packaging/**`, `pyproject.toml` (dev-зависимость сборщика), `README.md`
**Цель:** one-folder сборка (PyInstaller или pyside6-deploy — выбрать, ADR), иконка, версия в свойствах файла, портативный режим, работающий ScriptHost в frozen-режиме, скрипт сборки `uv run python packaging/build.py`.
**Критерии приёмки:**
- [ ] Сборка запускается на чистой Windows без Python; скрипты, OAuth-браузер, keyring работают; размер и время старта задокументированы.

### T-091 · Пользовательская документация
**M5 · лейн docs · P1 · S · зависит от: T-053**
**Зона:** `docs/user/**`
**Цель:** `USER_GUIDE.md` (основные сценарии со скриншотами), `MIGRATION_FROM_POSTMAN.md` (импорт, отличия, шпаргалка скриптов из SCRIPTING.md §6–7), `FAQ.md` (прокси, сертификаты, где лежат данные).

### T-092 · Конвертер скриптов JS → Python (эвристический)
**M5 · лейн scripting · P2 · M · зависит от: T-051**
**Зона:** `src/requester/core/scripting/js2py/**`
**Цель:** черновой перевод типовых Postman-скриптов по шаблонам (таблица SCRIPTING.md §7): `pm.*` вызовы, `pm.test(function…)` → декоратор, `var/let/const`, `===`, `JSON.parse`, `console.log`; нераспознанные строки — комментарием `# TODO: convert`. Кнопка «Show converted draft» в баннере T-053 (diff-просмотр, Apply).
**Критерии приёмки:**
- [ ] ≥ 30 типовых скриптов из фикстур переводятся в исполняемый Python, проходящий те же проверки против тестового сервера.

### T-093 · Финальная проверка паритета
**M5 · лейн qa · P0 · M · зависит от: все задачи M5**
**Зона:** `docs/qa/parity.md`
**Цель:** пройти матрицу PLAN.md §6 и чек-листы TESTING.md §7; закрыть или осознанно отложить все баги.
**Критерии приёмки:**
- [ ] Каждая строка матрицы проверена; отчёт с результатами.

### T-094 · Header presets
**M5 · лейн ui · P2 · S · зависит от: T-035**
**Зона:** `src/requester/ui/request/headers/presets.py`, хранение в `requester.workspace.json`
**Цель:** наборы заголовков (Manage Presets: создать/изменить/удалить; вставка пресета во вкладке Headers), как в Postman.
**Критерии приёмки:**
- [ ] Пресет добавляет заголовки без дубликатов; хранится в воркспейсе.

### B-001 · KeyValueTable: доработки по ревью T-031
**M1 · лейн ui · P2 · S · зависит от: T-031**
**Зона:** `src/requester/ui/widgets/kv_table/**`, `tests/ui/widgets/test_kv_table.py`
**Шаги:** (1) Bulk Edit: при переименовании ключа и неизменном числе строк переносить description/content_type/current_value по позиции (fallback к сопоставлению по ключу); (2) `paste_text()` и `KvModel.insert_rows` уважают read-only и `fixed_rows`; (3) доступность (UI_SPEC §9.5): tooltip/accessibleName у кнопок удаления и перетаскивания, accessibleName у таблицы, удаление строки клавишей Delete; (4) вынести магические числа (ширина Content-Type 180, радиус 3 px, иконки 12/14 px, поля редактора, зона автоскролла 24 px) в токены/именованные константы; (5) заголовок колонок выровнять с текстом ячеек (≈3 px); (6) в проект: `per-file-ignores` для N802 в `src/requester/ui/**` вместо `# ruff: noqa: N802` (правка pyproject — через менеджера).
**Критерии приёмки:** [ ] пункты 1–5 выполнены с тестами; [ ] Escape в редакторе — поведение задокументировано в docstring.

### B-002 · Импорт Postman: потери данных по ревью T-021b
**M1 · лейн core-data · P2 · S · зависит от: T-021b**
**Зона:** `src/requester/core/importers/**`, `tests/unit/importers/**`
**Шаги:** (1) `originalRequest.auth` в examples сохранять в `extras["response"][i]["originalRequest"]["auth"]` или давать предупреждение; (2) замена суррогатов не должна молча схлопывать разные ключи (предупреждение/суффикс); (3) обрезать `location` в `_text.py` до 240 символов; (4) `accessToken` oauth2 — решить хранение (extras) и задокументировать; (5) `ImportCode.UNKNOWN_FIELD` — использовать или удалить.
**Критерии приёмки:** [ ] пункты 1–3 с тестами; [ ] пункты 4–5 решены и описаны в DATA_MODEL §8.1.

### B-003 · Флак `test_digest_auth` в тестовом сервере
**M0 · лейн infra · P1 · S · зависит от: T-003**
**Зона:** `tests/support/**`
**Симптом:** `tests/support/test_server.py::test_digest_auth[...]` (разные параметры, напр. `MD5-sess-auth-int`) иногда падает в полном прогоне с `ConnectionResetError`/`ConnectionAbortedError (WinError 10053)`; по отдельности файл зелёный (замечено ≥4 раз у разных исполнителей).
**Шаги:** воспроизвести (прогон файла в цикле + параллельная нагрузка), найти причину (keep-alive/закрытие сокета в сервере или в клиенте теста при digest-повторе запроса), исправить без ослабления проверок.
**Критерии приёмки:** [ ] 20 полных прогонов подряд без падений digest-тестов.

### B-004 · Prepare: мелкие замечания ревью T-014b
**M1 · лейн core-http · P2 · S · зависит от: T-014b**
**Зона:** `src/requester/core/prepare/**`, `tests/unit/prepare/**`
**Шаги:** (1) в `build_display` маскировать секрет в имени файла заглушки `<file: …>` (binary и form-data); (2) предупреждение при одиночном суррогате в raw/urlencoded (сейчас молча `?`/`%3F`); (3) тест `test_file_is_not_read_by_the_builder` патчит и `open`, не только `Path.read_bytes`; (4) в ARCHITECTURE §4 записать: `prepare`/builder синхронны, при интеграции (T-020) вызывать через `run_blocking` (недоступный UNC блокирует `Path.exists()` на ~20 с); (5) зафиксировать решение «пробел в urlencoded = `%20`» в DECISIONS.md (или перейти на `+`, если владелец решит).
**Критерии приёмки:** [ ] пункты 1–4 с тестами; [ ] п. 5 записан.
