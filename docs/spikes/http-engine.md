# Спайк T-002 — проверка HTTP-движка (Python 3.14 / Windows)

Дата: 2026-12-14 · Исполнитель: dev-3 · Решение: **httpx2 + truststore** (ADR-002 → Accepted, предварительный выбор niquests заменён).

Весь спайк выполнен только на локальных серверах (`127.0.0.1`) и самоподписанных сертификатах (trustme). Внешняя сеть не использовалась; реестр Windows только читался.

## 1. Среда и метод

| | |
|---|---|
| ОС / Python | Windows 11 Pro, CPython 3.14.6 (обычная сборка с GIL, win_amd64), uv 0.12.10 |
| Кандидат A | `niquests 3.21.5` (urllib3-future 2.25.911, qh3 2.1.2, jh2 5.0.15, wassima 2.1.5, h11) |
| Кандидат B | `httpx2 2.18.1` (httpcore2, anyio 4.16, h11) + extras `http2` (h2 4.4.1) и `brotli`, `truststore 0.10.5` |
| Стенд | `spikes/http_engine/lab.py`: байтовый HTTP/1.1-сервер, записывающий ровно то, что пришло по сокету (`RawServer`); hypercorn (HTTP/1.1 + HTTP/2 по ALPN, TLS) с приложением на чистом ASGI; мини-прокси с CONNECT и Basic-авторизацией; TLS/mTLS-сертификаты (trustme + cryptography); «чёрная дыра» для проверки connect-таймаута |
| Скрипты | `spikes/http_engine/check_*.py` (по одному на группу пунктов). Запуск: `uv run --group spike python spikes/http_engine/check_tls.py` и т. д. |

Обозначения: ✅ работает как нужно; ⚠️ работает с обходным путём или с оговоркой (или не проверено — помечено явно); ❌ не получается без недопустимых хаков.

## 2. Итоговая таблица

| # | Пункт | niquests | httpx2 + truststore |
|---|---|---|---|
| 1 | Установка cp314 win_amd64 | ✅ все колёса есть (qh3, jh2, charset-normalizer — abi3 win_amd64). 7 пакетов, ~13 МБ, из них qh3 (HTTP/3) 6,5 МБ ненужного бинарного кода. ⚠️ подменяет имя пакета `urllib3`. Импорт ~0,75 с | ✅ все колёса есть (brotli — cp314 win_amd64, остальное чистый Python). ~5 МБ, без HTTP/3. Импорт ~0,2 с (+0,1 с truststore) |
| 2 | Сертификаты ОС / свой CA / verify=False | ✅ ОС-хранилище по умолчанию (wassima читает ROOT/CA Windows, фильтр по EKU serverAuth); свой CA — путь, текст PEM или bytes; `verify=False`. ⚠️ реальный корпоративный MITM-хост не проверялся | ✅ `truststore` — проверка цепочки самой Windows (httpx2 включает его по умолчанию); свой CA — `ctx.load_verify_locations()` поверх ОС (проверено); `verify=False`. ⚠️ реальный корпоративный MITM-хост не проверялся; сообщения об ошибках — «виндовые» |
| 3 | Прокси: системный, env, явный, Basic, NO_PROXY | ✅ явный (http + CONNECT), Basic из URL, env, NO_PROXY, системный через `urllib.request.getproxies()`. ⚠️ `getproxies` обёрнут в `lru_cache` — смена env/реестра после первого запроса игнорируется; ключ `no` в `proxies` не работает | ✅ то же; `trust_env` читает env «вживую»; обход — `mounts={"all://host": None}`. ⚠️ NO_PROXY/реестр обработка стандартная (urllib) |
| 3b | PAC, NTLM/Kerberos на прокси | ❌ нет (407 возвращается как есть) | ❌ нет (407 возвращается как есть) |
| 4 | Клиентские сертификаты: PEM, ключ с паролем, PFX | ✅ PEM crt+key, объединённый PEM, зашифрованный ключ + пароль, PEM-текст из памяти. ⚠️ PFX нативно нет → `cryptography` → PEM-текст в памяти | ✅ PEM crt+key и ключ с паролем через `SSLContext.load_cert_chain`. ⚠️ PFX → `cryptography` → временные PEM-файлы (stdlib не принимает данные из памяти) |
| 5 | Тайминги, адреса, TLS | ✅ DNS, TCP, TLS, отправка, общее время до заголовков — в `response.conn_info`/`elapsed`; TTFB = elapsed − остальное; на повторном соединении нули; удалённый адрес, версия TLS, шифр, сертификат + издатель. ⚠️ локальный адрес только через `r.raw.connection.sock.getsockname()` | ✅ события `extensions["trace"]` дают TCP, TLS, отправку, TTFB, загрузку; `network_stream` — локальный и удалённый адрес, версия TLS, шифр, сертификат, цепочка (`get_verified_chain`). ⚠️ DNS внутри TCP — отдельно через свой `NetworkBackend` (скетч работает) |
| 6 | HTTP/2, принудительный 1.1, HTTP/3 off | ✅ ALPN → h2 по умолчанию; `disable_http2=True` → 1.1; `disable_http3=True` (qh3 не импортируется) | ✅ `http2=True` → h2 по ALPN; по умолчанию 1.1; HTTP/3 нет вообще |
| 7 | Async в отдельном потоке, отмена, таймауты | ✅ `AsyncSession` в своём цикле; `task.cancel()` → 3–20 мс, сервер видит закрытие, сессия переиспользуема, предупреждений нет; connect/read таймауты. ⚠️ `total` — не настенное время → `asyncio.timeout` | ✅ то же, отмена 1–2 мс; `Timeout(connect, read, write, pool)`. ⚠️ `total` нет → `asyncio.timeout`; таймаут по умолчанию 5 с — всегда задавать явно |
| 8 | Редиректы вручную | ✅ `allow_redirects=False`, цепочка записана, 301/302/303 POST→GET нашей политикой, 307/308 сохраняют; авто-режим снимает `Authorization` при смене порта/хоста | ✅ то же, плюс готовый `response.next_request`; Authorization снимается при смене порта/хоста |
| 9 | Ответ: заголовки, размеры, распаковка | ⚠️ `r.headers` склеивает дубликаты; `r.raw.headers.items()` отдаёт дубликаты, но **группирует их по имени** (порядок между чередующимися теряется) и берёт регистр первого; `oheaders` теряет Set-Cookie. Размеры ✅ (`raw.tell()`, в т. ч. chunked); gzip/deflate/br/zstd ✅ (br — только с пакетом `brotli`) | ✅ `headers.raw` — список пар `bytes` в исходном порядке, регистре и с дубликатами. Размеры ✅ (`num_bytes_downloaded`, в т. ч. chunked); gzip/deflate/br/zstd ✅ (br — только с `brotli`; zstd — stdlib 3.14) |
| 10 | Потоковая загрузка в файл | ✅ `iter_content`, прерывание `r.close()` на 30 МБ за 0,25 с, сессия живая; 100 МБ по TLS/h2 за 0,8 с | ✅ `iter_raw` + выход из `with`; прерывание на 30 МБ за 0,5 с; 100 МБ по TLS/h2 за 3,0 с (h2 на чистом Python, достаточно) |
| 11 | Полный контроль отправки | ❌ имена заголовков принудительно `Title-Case` (в h11-слое жёстко), дубликатов нет (словарь), по умолчанию добавляет `User-Agent`, `Accept-Encoding`, `Accept`, `Connection` (убираются через `SKIP_HEADER`/`None`), на `PURGE` добавляет `Content-Length: 0`. Произвольный метод ✅, тело у GET ✅ | ✅ байт-в-байт: регистр и дубликаты сохраняются; авто-заголовки убираются (`build_request` + `pop`); любой метод, тело у GET ✅ |
| 12 | Свой cookie jar | ✅ `Session(allow_incoming_cookies=False)`; `Set-Cookie` читается из `raw.headers.getlist` | ✅ политика `DefaultCookiePolicy(allowed_domains=[])` или jar-заглушка; `Set-Cookie` читается через `headers.get_list` |
| 13 | URL «как есть» | ❌ нормализует: `%7E`→`~`, `%2f`→`%2F`, кодирует `[]\|^{}`, не-ASCII, пробелы, убирает пустой `?`, `%zz`→`%25zz`; два слоя (niquests + urllib3-future), простые патчи не помогают | ✅ сохраняет `%xx` и их регистр, `[]\|^{}`, пустой `?`; кодирует пробелы/не-ASCII; нормализует `/a/../b` → `/b`. ⚠️ с подклассом `URL` (переопределён `raw_path`) уходит точно как задано (illegal-символы h11 отвергает → кодируем сами) |

Дополнительно (для T-013): иерархия ошибок httpx2 (`ConnectError`, `ReadTimeout`, `ConnectTimeout`, `RemoteProtocolError`, `ProxyError`, `UnsupportedProtocol`; все от `TransportError`) пригодна для маппинга на `TransportError.kind`; у niquests почти всё — общий `ConnectionError` с текстом «Max retries exceeded», причину надо вынимать из текста/`args`.

## 3. Вывод

**Выбор: httpx2 + truststore** (ADR-002 → Accepted).

Решающее — пункты 11 и 13 (и частично 9): цель проекта — «Postman без сюрпризов», где в `request_sent` и в консоли видно ровно то, что ушло по сети, а пользователь может задать регистр, дубликаты и отключить авто-заголовки. niquests это не позволяет (❌), без глубоких патчей приватных модулей urllib3-future. httpx2 делает это штатно. Остальные пункты у обоих кандидатов проходят (с мелкими обходами), а у httpx2 дополнительно: официальные расширения `trace`/`network_stream` (стабильный публичный API вместо приватных атрибутов), чище иерархия ошибок, в 4 раза быстрее импорт, не подменяется имя пакета `urllib3` (важно для PAC-библиотек и упаковки), сопровождение — команда Pydantic.

Что теряем относительно niquests: DNS-тайминг «из коробки» (решается своим `NetworkBackend`, ~20 строк), h2 на Rust (httpx2 h2 на Python — ~3 с на 100 МБ, для задач проекта достаточно), issuer-сертификат одной строкой (есть `get_verified_chain()`), цепочка ошибок (см. выше).

niquests оставлен в dependency group `spike` только для повторения спайка; при удалении `spikes/http_engine/` группу можно убрать.

## 4. Влияние на Q-2 и T-086 (прокси)

- Ни niquests, ни httpx2 не умеют PAC и NTLM/Negotiate (Kerberos) на прокси: 407 возвращается как обычный ответ (HTTP) или `ProxyError` (CONNECT). Это одинаково для обоих кандидатов — выбор библиотеки на T-086 не влияет.
- На этой машине (рабочая станция разработки) системный прокси **не настроен**: `ProxyEnable=0`, нет `ProxyServer`, `AutoConfigURL` (PAC) и `AutoDetect` (WPAD), `netsh winhttp` — прямой доступ, переменных окружения нет. Поэтому Q-2 локально не решается. ⚠️ **Нужно проверить владельцу в корпоративной сети:** (1) `Параметры → Сеть → Прокси` (используется ли «скрипт настройки» = PAC / «автоопределение»); (2) `reg query "HKCU\Software\Microsoft\Windows\CurrentVersion\Internet Settings"`; (3) запрашивает ли прокси NTLM/Negotiate (ответ `407` с `Proxy-Authenticate: NTLM`/`Negotiate`); (4) работает ли `curl -v --proxy-ntlm …` или браузер без ввода пароля (значит, нужна сквозная авторизация Windows → SSPI).
- Рекомендация для T-086 (если Q-2 = «нужно»): собственный `ProxyResolver` (`trust_env=False`, системные настройки через `urllib.request.getproxies()`/`proxy_bypass()`, PAC — свой вычислитель на `dukpy`, т. к. `pypac` тянет `requests` + `urllib3`), NTLM/Negotiate через `pyspnego` + `sspilib` (оба ставятся колёсами, проверено `uv pip install --dry-run --only-binary :all:`), т. е. SSPI с учётной записью Windows без ввода пароля. Это отдельная схема «handshake на CONNECT» поверх `httpcore2`/своего транспорта — работа уровня M.
- Запасной вариант, если T-086 не нужен или откладывается: инструкция пользователю запустить локальный прокси-шлюз (например, Px), указав его как явный прокси.

## 5. Ограничения и обходные пути (что учесть в T-013 и смежных)

| Что | Обход / куда записать |
|---|---|
| Таймаут httpx2 по умолчанию 5 с, у Postman 0 = без таймаута | T-013: всегда передавать `httpx2.Timeout(...)` явно (`None` для «без таймаута») |
| Нет общего (wall-clock) таймаута | T-013: `async with asyncio.timeout(total)` вокруг отправки |
| DNS как отдельная фаза | T-013: `NetworkBackend` (скетч `check_hx_async.py::dns_backend`), заодно IPv4 первым (на Windows `localhost` → `::1` первым, 2 с задержки при недоступности) |
| PFX | T-013: `cryptography.pkcs12` → временные PEM в каталоге с правами только владельца, удалять сразу после `load_cert_chain` |
| URL без кодирования (`encode_url=false`) | T-013/T-014: подкласс `httpx2.URL` с переопределённым `raw_path` (пример в `check_hx_misc.py`); символы вне допустимых для request-target (пробел, не-ASCII) кодируем сами; фрагмент не отправляется |
| Свой cookie jar | T-013: на каждом клиенте `jar.set_policy(DefaultCookiePolicy(allowed_domains=[]))`; `Set-Cookie` читаем из `headers.get_list("set-cookie")` (T-016) |
| `br` | `brotli` — в зависимостях (extra `brotli`); без него `br` не распаковывается и не рекламируется |
| Сообщения об ошибках truststore «виндовые» | T-013: маппинг на `TransportError(kind=TLS, user_message=…)` |
| Ключ TLS-сессий в файл | Python-стандартный `ssl.create_default_context()` читает `SSLKEYLOGFILE` (на этой машине его выставляет антивирус AVG → `\\.\avgMonFltProxy\…`). У контекста httpx2/truststore `keylog_filename=None`; в контекстах, создаваемых вручную (`ssl.create_default_context(cafile=…)`), T-013 должен явно ставить `ctx.keylog_filename = None` (правило «не логировать секреты») |
| PAC/NTLM/Kerberos | T-086 (приоритет — ответ на Q-2); в `docs/PLAN.md` §7 строка про прокси остаётся актуальной |
| Реальный корпоративный MITM-хост | ⚠️ не проверен здесь; проверить владельцу: `uv run --group spike python -W ignore -c "import httpx2; print(httpx2.get('https://<корпоративный-хост>').status_code)"` без настроек — должно работать из-за `truststore`; если не работает — приложить текст ошибки |

Предложения изменить `docs/PLAN.md` (вне зоны T-002; для менеджера): строка 48 таблицы стека — «HTTP: **httpx2** + **truststore** (ADR-002)…», строка 168 §7 — «спайк T-002 выполнен: выбран httpx2»; в BACKLOG T-013 шаг 3 («на выбранной библиотеке») — добавить ссылки на разделы 5 этого отчёта.

## 6. Код-примеры (httpx2)

```python
import asyncio, ssl, time, truststore, httpx2

# 2. Сертификаты: ОС (по умолчанию) + свой CA; verify=False
ctx = truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
ctx.load_verify_locations(cafile="corp-ca.pem")
ctx.keylog_filename = None
client = httpx2.AsyncClient(verify=ctx)                 # verify=False — «SSL verification off»

# 3. Прокси (trust_env=False — разрешаем сами)
httpx2.AsyncClient(proxy="http://user:pass@127.0.0.1:3128", trust_env=False)
httpx2.AsyncClient(mounts={"http://": httpx2.AsyncHTTPTransport(proxy=url), "all://127.0.0.1": None})  # bypass
# системный: urllib.request.getproxies() / urllib.request.proxy_bypass(host)

# 4. Клиентский сертификат (+ пароль ключа)
ctx.load_cert_chain("client.crt", "client.key", "key-pass")

# 5. Тайминги
events: list[tuple[str, float]] = []
def trace(name: str, info: dict) -> None:
    events.append((name, time.perf_counter()))
async with client.stream("GET", url, extensions={"trace": trace}) as r:
    ns = r.extensions["network_stream"]
    ns.get_extra_info("client_addr"), ns.get_extra_info("server_addr")      # локальный / удалённый
    ssl_obj = ns.get_extra_info("ssl_object")                                 # .version(), .cipher(), .getpeercert()
    await r.aread()
# фазы — из пар событий connection.connect_tcp.*, connection.start_tls.*, http11|http2.send_request_*,
# http11|http2.receive_response_headers.*, receive_response_body.*

# 6. HTTP-версия
httpx2.AsyncClient(http2=True)            # ALPN, fallback на 1.1; http2=False — принудительно 1.1

# 7. Отмена и таймауты (цикл в отдельном потоке)
timeout = httpx2.Timeout(None, connect=10)                    # None = без таймаута (как Postman)
async with asyncio.timeout(total_seconds):                    # общий таймаут
    r = await client.get(url, timeout=timeout)                # task.cancel() закрывает соединение

# 8. Редиректы вручную
r = await client.request(method, url, follow_redirects=False)  # r.is_redirect, r.headers["Location"], r.next_request

# 9. Заголовки ответа и размеры
r.headers.raw            # [(b"X-Dup", b"1"), (b"set-cookie", b"a=1"), ...] — порядок/регистр/дубликаты
r.num_bytes_downloaded   # размер на проводе; len(r.content) — после распаковки

# 10. Загрузка в файл с лимитом
async with client.stream("GET", url) as r:
    async for chunk in r.aiter_raw(262144):                   # aiter_raw — байты с провода, aiter_bytes — распакованные
        await run_blocking(f.write, chunk)                    # запись в файл — не в потоке цикла
        done += len(chunk)
        if done > limit:
            break                                             # выход из `async with` закрывает поток

# 11. Точный набор заголовков
req = client.build_request("PURGE", url, headers=[("X-A", "1"), ("x-a", "2")], content=b"body")
for h in ("user-agent", "accept", "accept-encoding", "connection"):
    req.headers.pop(h, None)
r = await client.send(req, stream=True)

# 12. Свой cookie jar
import http.cookiejar as cj
client.cookies.jar.set_policy(cj.DefaultCookiePolicy(allowed_domains=[]))

# 13. URL как есть
class RawURL(httpx2.URL):
    raw_target = b"/a/../b?x=%2f&y={z}"
    @property
    def raw_path(self) -> bytes:
        return self.raw_target
```

Примеры для niquests (для сравнения): `niquests.AsyncSession(disable_http3=True, allow_incoming_cookies=False)`, `session.get(url, verify=ca, cert=(crt, key, pwd), proxies={...}, allow_redirects=False, stream=True)`, `response.conn_info` (тайминги, сертификат), `response.raw.headers.getlist("set-cookie")`, `from urllib3.util import SKIP_HEADER` (`headers={"User-Agent": SKIP_HEADER}`).

## 7. Замечание по пакету PySide6 (для менеджера)

Метапакет `pyside6` тянет `pyside6-addons` (Multimedia, 3D, Charts, …), `pyside6-webengine` (Chromium) и `pyside6-pdf`. Для виджетного приложения этого не нужно:

| Набор | Колёса win_amd64 | Установлено |
|---|---|---|
| `pyside6` (мета: essentials + addons + webengine + pdf + shiboken6) | ~259 МБ | ~690 МБ |
| `pyside6-essentials` + `shiboken6` | ~83 МБ | ~225 МБ |

Essentials содержит `QtCore`, `QtGui`, `QtWidgets`, `QtSvg`, `QtSvgWidgets`, `QtNetwork`, `QtPrintSupport`, `QtTest`, `QtXml` — всё, что предусмотрено архитектурой. Рекомендация: заменить `pyside6>=6.10` на `pyside6-essentials>=6.10` (меньше размер окружения и будущей сборки T-090, быстрее `uv sync`). Перед заменой проверить, что `qtawesome`/`qtpy` и `pytest-qt` работают только с essentials (в рамках T-005); в этом спайке пакет не менялся.

## 8. Как повторить

```
uv sync --group spike
uv run --group spike python -W ignore spikes/http_engine/check_install.py
uv run --group spike python -W ignore spikes/http_engine/check_tls.py      # пункты 2, 4
uv run --group spike python -W ignore spikes/http_engine/check_proxy.py    # пункт 3
uv run --group spike python -W ignore spikes/http_engine/check_nq_timing.py   # niquests, пункты 5, 6
uv run --group spike python -W ignore spikes/http_engine/check_hx_timing.py   # httpx2, пункты 5, 6
uv run --group spike python -W ignore spikes/http_engine/check_nq_async.py    # niquests, пункт 7
uv run --group spike python -W ignore spikes/http_engine/check_hx_async.py    # httpx2, пункты 5b, 7
uv run --group spike python -W ignore spikes/http_engine/check_nq_misc.py     # niquests, пункты 8, 9, 10, 12, 13
uv run --group spike python -W ignore spikes/http_engine/check_hx_misc.py     # httpx2, пункты 8, 9, 10, 12, 13
uv run --group spike python -W ignore spikes/http_engine/check_headers.py     # пункт 11, оба
uv run --group spike python -W ignore spikes/http_engine/check_errors.py      # классы ошибок, оба
```

Скрипты одноразовые и могут быть удалены после слияния (вместе с группой `spike` в `pyproject.toml`).
