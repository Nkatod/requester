# Стратегия тестирования

> Инфраструктура — T-003. Каждая задача приносит свои тесты (DoD в AGENTS.md §5).

## 1. Пирамида и цели

| Уровень | Где | Что проверяем | Цель покрытия |
|---|---|---|---|
| Unit | `tests/unit/` | core без сети и Qt: модели, urlkit, переменные, prepare, auth, импорт/экспорт, codegen, раннер (с фейковым транспортом) | `requester.core` ≥ 85 % строк |
| Integration | `tests/integration/` | HTTP-транспорт и пайплайн против локальных серверов (HTTP, HTTPS, mTLS, прокси, HTTP/2), storage на реальной ФС, ScriptHost-процесс | ключевые сценарии |
| UI | `tests/ui/` | виджеты и экраны через pytest-qt (offscreen) | поведение из UI_SPEC для каждого экрана |
| E2E | `tests/e2e/` | сквозные сценарии: главное окно + реальный локальный сервер | демо-сценарии milestones (PLAN.md §5) |
| Architecture | `tests/architecture/` | границы слоёв, отсутствие секретов в файлах воркспейса | всегда зелёные |
| Snapshot | внутри unit | кодоген, сериализация моделей (syrupy) | — |

Внешний интернет в автотестах **не используется** (корпоративная сеть). Тесты с маркером `network` — только вручную с флагом `--run-network`.

## 2. Структура

```
tests/
  conftest.py                  # общие фикстуры, QT_QPA_PLATFORM=offscreen, опция --run-network
  support/
    server.py                  # тестовое приложение (Starlette) + запуск uvicorn в фоне; `python -m tests.support.server`
    tls.py                     # trustme: CA, серверный и клиентский сертификаты
    proxy.py                   # минимальный HTTP/CONNECT-прокси (с опциональной Basic-авторизацией)
    oauth.py                   # мок OAuth2-сервера (authorize, token, refresh)
    fakes.py                   # FakeTransport, FakeSecretStore, FakeClock
  fixtures/
    postman/                   # экспорт коллекций/окружений Postman (§8)
    curl/                      # примеры cURL (bash, cmd, PowerShell, DevTools)
    openapi/                   # спецификации OpenAPI 3.0/3.1, Swagger 2.0
    har/
    data/                      # CSV/JSON для раннера
  unit/  integration/  ui/  e2e/  architecture/
```

## 3. Контракт тестового HTTP-сервера (`tests/support/server.py`)

Любой метод, если не указано иное. Все ответы JSON, если не указано иное.

| Эндпоинт | Поведение |
|---|---|
| `/echo` | Возвращает `{method, url, path, query: [[k, v]], headers: [[k, v]] (порядок и регистр как пришли), body_text, body_b64, form: [[k, v]], files: [{field, filename, content_type, size, sha256}], cookies: {k: v}, http_version, client_cert_subject}` |
| `/status/{code}` | Ответ с указанным статусом и пустым телом (для 204/304 — без тела) |
| `/delay/{ms}` | Ответ после задержки |
| `/redirect/{n}` | Цепочка из n редиректов 302 на `/redirect/{n-1}`, затем `/echo` |
| `/redirect-to?url=&status=` | Редирект на указанный URL с указанным кодом (301/302/303/307/308) |
| `/absolute-redirect/{n}` | То же с абсолютными URL |
| `/cookies/set?name=value&...` | `Set-Cookie` для каждого параметра + редирект на `/cookies` |
| `/cookies` | `{cookies: {...}}` — что пришло в `Cookie` |
| `/cookies/delete?name` | `Set-Cookie` с истёкшим сроком |
| `/set-cookie-attrs` | Несколько `Set-Cookie` с атрибутами Domain, Path, Expires, Max-Age, Secure, HttpOnly, SameSite |
| `/basic-auth/{user}/{pass}` | 200 при верных Basic-данных, иначе 401 + `WWW-Authenticate: Basic` |
| `/digest-auth/{qop}/{user}/{pass}/{algorithm}` | Digest (MD5, SHA-256, `-sess`), 401 с challenge при первом запросе |
| `/bearer` | 200, если `Authorization: Bearer <любой>`, иначе 401 |
| `/gzip`, `/deflate`, `/brotli`, `/zstd` | Ответ, сжатый соответствующим алгоритмом |
| `/bytes/{n}` | n случайных байт (`application/octet-stream`), seed в query |
| `/stream-bytes/{n}` | То же chunked |
| `/drip?duration=&numbytes=` | Медленная отдача тела |
| `/json/large?mb=` | Большой JSON заданного размера |
| `/json/precision` | JSON с числами `12345678901234567890`, `0.1000000000000000055511151231257827`, дубликатами ключей |
| `/html`, `/xml`, `/text`, `/javascript` | Документы соответствующих типов |
| `/image/png`, `/image/jpeg`, `/image/svg` | Изображения |
| `/encoding/{charset}` | Текст в cp1251, latin-1, utf-16 и т. п. с правильным `charset` |
| `/headers-multi` | Повторяющиеся заголовки (`Set-Cookie` ×3, `Link` ×2, `X-Dup` ×2) |
| `/headers-case` | Заголовки в смешанном регистре |
| `/no-content-type` | Тело без `Content-Type` (проверка автоопределения формата) |
| `/close` | Сервер закрывает соединение без ответа (ошибка PROTOCOL) |
| `/oauth2/authorize`, `/oauth2/token`, `/oauth2/refresh` | Мок OAuth2 (support/oauth.py): авто-подтверждение, PKCE-проверка, выдача и обновление токенов |

Серверы (сессионные фикстуры):

| Фикстура | Что |
|---|---|
| `http_server` | HTTP/1.1, свободный порт; `.url("/echo")` |
| `https_server` | TLS с сертификатом от тестового CA (trustme); `.ca_path` |
| `mtls_server` | Требует клиентский сертификат; `.client_cert_path`, `.client_key_path`, `.client_pfx_path` |
| `http2_server` | hypercorn, h2 по TLS (маркер `http2`) |
| `proxy_server` | HTTP-прокси с CONNECT; `.url`, режим с Basic-авторизацией |
| `slow_server` | Отдельный экземпляр для тестов таймаутов/отмены |

Ручной запуск для проверок UI: `uv run python -m tests.support.server --port 8765 [--tls]`.

**Реализация (T-003).** Дополнительно к контракту: флаги CLI `--mtls` и `--http2`; эндпоинт `/echo/{rest:path}`; фикстура `proxy_server_auth` (прокси с Basic-авторизацией, 407 без неё); `/status` принимает 200–599; `/redirect/{n}` при n < 1 даёт 400. Ограничения HTTP/2-сервера: имена заголовков в `/echo` всегда в нижнем регистре, `/close` отвечает 501, `client_cert_subject` = null. Сессионные серверы и прокси разделяются между тестами — вызывай `proxy_server.reset()`. Self-тест HTTP/2 использует niquests; если T-013 сменит движок, ему понадобится другой клиент.

## 4. Прочие фикстуры

| Фикстура | Что |
|---|---|
| `tmp_workspace` | Временная папка воркспейса с минимальными данными |
| `sample_workspace` | Воркспейс из `fixtures/postman/*` после импорта |
| `fake_transport` | `HttpTransport` без сети с заранее заданными ответами |
| `fake_secrets` | `SecretStore` в памяти |
| `script_engine` | `InProcessScriptEngine` (быстро) / `subprocess_script_engine` (реальный ScriptHost) |
| `app_context` | `AppContext` поверх `tmp_workspace` для UI-тестов. Сейчас (T-006) — `tests/ui/conftest.py`: изолированные настройки и логи в `tmp_path` (`app_paths`), без воркспейса. Глобальные хуки исключений не ставятся: тест, проверяющий их, вызывает `app_context.error_reporter.install()` сам (pytest-qt подменяет `sys.excepthook` на время вызова теста) |
| `main_window` | Открытое главное окно (qtbot) |

## 5. Маркеры и команды

Маркеры (регистрируются в `pyproject.toml`): `unit`, `integration`, `ui`, `e2e`, `slow`, `http2`, `network`, `windows_only`.

```bash
uv run pytest -q                                   # всё, кроме network
uv run pytest -m "unit" -q                         # быстрый прогон
uv run pytest -m "not slow and not http2" -q
uv run pytest tests/ui -q
uv run pytest --cov=requester --cov-report=term-missing
uv run pytest --run-network -m network             # вручную, с разрешения
uv run pytest --snapshot-update                    # обновить снапшоты (только осознанно, с ревью диффа)
```

## 6. Правила UI-тестов (pytest-qt)

- Платформа `offscreen` (выставляется в `conftest.py` до создания `QApplication`).
- Ждать сигналы через `qtbot.waitSignal(..., timeout=...)`, никаких `time.sleep`.
- Проверять поведение (модели, состояния, тексты), а не пиксели. Скриншот-сравнение не используем.
- Тест не должен зависеть от настроек пользователя: `app_context` создаёт изолированные настройки во временной папке.
- Для проверки «UI не блокируется»: таймер в главном потоке должен тикать во время выполнения запроса к `/delay/1000`.

## 7. Чек-листы ручной приёмки (QA-задачи T-049, T-059, T-067, T-073, T-093)

Отмечать в отчёте QA-задачи: ✅ / ❌ (+ ID бага).

### M1
1. Первый запуск: создаётся воркспейс по умолчанию, тёмная тема, пустые состояния во всех разделах.
2. Новая вкладка (Ctrl+T) → `GET http://127.0.0.1:8765/echo?a=1` → Ctrl+Enter → 200, JSON отформатирован, видны время/размер и поповеры.
3. Правка URL меняет таблицу Params и наоборот; выключение параметра убирает его из URL.
4. Path variable `:id` появляется в таблице; значение подставляется при отправке.
5. Заголовки: «N hidden» показывает авто-заголовки; отключение `User-Agent` действительно убирает его (проверить в `/echo`).
6. Body: form-data с файлом, urlencoded, raw JSON с Beautify, binary — все доходят до `/echo` корректно.
7. Basic / Bearer / API Key (header и query) — `/basic-auth`, `/bearer` отвечают 200.
8. Коллекция → папка → запрос; Bearer на уровне коллекции; запрос с Inherit показывает источник и отправляет токен.
9. Окружение с `baseUrl`; подсветка `{{baseUrl}}` оранжевым, неизвестной переменной — красным; подсказка показывает значение и область; Quick Look.
10. Ctrl+S сохраняет; точка несохранённых изменений исчезает; закрытие несохранённой вкладки спрашивает подтверждение.
11. История: запрос виден в Today; открытие из истории; сохранение в коллекцию.
12. Cookies: `/cookies/set?x=1` → `/cookies` показывает x; менеджер cookies позволяет удалить.
13. Импорт коллекции и окружения Postman из `fixtures/postman`; отчёт импорта показывает предупреждения о JS-скриптах.
14. Вставка cURL (из DevTools) в строку URL превращает вкладку в запрос с методом, заголовками и телом.
15. HTTPS с самоподписанным сертификатом: ошибка TLS с понятным текстом; после добавления CA в Settings → Certificates — 200; отключение SSL verification в Settings запроса — 200.
16. Прокси: Settings → Proxy → Custom → запросы идут через `proxy_server`; системный прокси учитывается.
17. Send and Download сохраняет `/bytes/1048576` в файл.
18. Отмена запроса к `/delay/10000` работает мгновенно, UI отзывчив всё время.
19. Перезапуск: вкладки, порядок, активная вкладка и несохранённые правки восстановлены.
20. Консоль показывает каждый запрос с заголовками и телами; фильтр и поиск работают.
21. Two-pane, сворачивание сайдбара, тема Light, размеры сплиттеров — сохраняются.
22. Горячие клавиши из UI_SPEC §8 (те, что относятся к M1) работают.
23. Большой ответ `/json/large?mb=20` — сообщение «too large to display» + сохранение; `?mb=5` — отображается ≤ 1 с.
24. `/encoding/cp1251` отображается без «кракозябр».

### M2
1. Pre-request на уровне коллекции, папки и запроса — порядок выполнения виден в консоли.
2. HMAC-подпись из SCRIPTING.md §5.1 работает против `/echo`.
3. Тесты из §5.2–5.3 отображаются в Test Results; фильтры работают; падающий тест показывает сообщение.
4. Синтаксическая ошибка — понятное сообщение с номером строки; запрос не отправлен.
5. `while True: pass` — таймаут, UI отзывчив, следующий запрос работает.
6. `pm.send_request` виден в консоли отдельной записью.
7. Сниппеты вставляются; автодополнение `pm.` работает.
8. Digest (MD5, SHA-256) против `/digest-auth`.
9. OAuth2 Client Credentials и Authorization Code + PKCE (через браузер) против мока; Manage Tokens; авто-refresh.
10. Секретная переменная: значение не встречается ни в одном файле воркспейса (поиск по папке), в консоли и истории — маскировано.

### M3
1. Импорт → экспорт → импорт фикстур Postman: модели совпадают; экспортированный файл открывается в Postman (проверка по JSON Schema v2.1).
2. Python-скрипты переживают экспорт/импорт (маркер `// [requester-python]`).
3. Код-сниппеты всех языков для запроса с form-data, JSON и Bearer; cURL-сниппет реально выполняется и даёт тот же `/echo`.
4. OpenAPI (petstore 3.0, 3.1, swagger 2.0) → коллекция с папками по тегам и `{{baseUrl}}`.
5. HAR из DevTools → коллекция; бэкап воркспейса → восстановление в новую папку.

### M4
1. Прогон коллекции 50 итераций с CSV, задержкой 10 мс; сводка, фильтры, экспорт.
2. `set_next_request` / `skip_request` / Stop / Pause.
3. Persist/keep variable values и cookies-опции работают как описано.
4. `requester run` с `-e`, `-d`, `-n`, `-r cli,junit` — JUnit валиден, код выхода 1 при падении теста.

### M5 (паритет)
Пройти матрицу PLAN.md §6 построчно: каждая строка «да» проверена руками; плюс бюджеты производительности (AGENTS.md §6.5).

## 8. Фикстуры Postman (`tests/fixtures/postman/`)

Агент T-003/T-021 создаёт вручную (или выгружает из открытых примеров с разрешённой лицензией) минимум:

| Файл | Что покрывает |
|---|---|
| `basic.postman_collection.json` (v2.1) | 3 уровня папок, все методы, описания, переменные коллекции |
| `bodies.postman_collection.json` | все режимы тела, form-data с файлами и `contentType`, GraphQL, disabled-поля |
| `auth.postman_collection.json` | auth на коллекции, папке, запросе: inherit, noauth, basic, bearer, apikey (header/query), digest, oauth2, awsv4, hawk (unsupported) |
| `scripts.postman_collection.json` | prerequest/test на всех уровнях |
| `examples.postman_collection.json` | сохранённые ответы, `protocolProfileBehavior` |
| `legacy.postman_collection.json` (v2.0) | заголовки строками, url строками |
| `dev.postman_environment.json`, `workspace.postman_globals.json` | default и secret переменные, disabled |
| `broken.json` | битый JSON и неверная схема (для отчёта об ошибке) |
