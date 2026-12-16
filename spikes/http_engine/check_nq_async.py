"""niquests item 7: AsyncSession in its own thread/loop, cancellation, timeouts."""

import asyncio
import threading
import time
import warnings

import lab
import niquests
from harness import section

raw = lab.RawServer(lambda h, b, cn: lab.Hang(30) if b"/hang" in h else lab.http_response(b"ok"))
h2srv = lab.AsgiServer()  # plain http (h1)
c = lab.Certs()
tls = lab.AsgiServer(ssl_files=(c.server_crt, c.server_key))  # h2
CA = str(c.ca_pem)

loop = asyncio.new_event_loop()
loop.set_debug(True)
threading.Thread(target=loop.run_forever, daemon=True).start()


def run(coro, timeout=20):
    return asyncio.run_coroutine_threadsafe(coro, loop).result(timeout)


async def cancel_test(url: str, label: str, server_conns_before: int, srv_conns) -> None:
    sess = niquests.AsyncSession(disable_http3=True)
    task = asyncio.ensure_future(sess.get(url, verify=CA, timeout=30))
    await asyncio.sleep(0.4)
    t0 = time.perf_counter()
    task.cancel()
    try:
        await task
    except asyncio.CancelledError:
        print(
            f"  {label}: CancelledError raised {1000 * (time.perf_counter() - t0):.1f} ms after cancel()"
        )
    await asyncio.sleep(0.3)
    if srv_conns is not None:
        conns = srv_conns()[server_conns_before:]
        print(
            f"     server: connections={len(conns)} closed_by_peer={[c.closed_by_peer_at is not None for c in conns]}"
        )
    # session usable again?
    r = await sess.get(raw.url("/ok"))
    print(f"     same session usable after cancel: {r.status_code}")
    await sess.close()


async def cancel_during_body(label: str, url: str) -> None:
    sess = niquests.AsyncSession(disable_http3=True)
    got = 0

    async def reader():
        nonlocal got
        r = await sess.get(url, stream=True, verify=CA)
        async for chunk in await r.iter_content(65536):
            got += len(chunk)

    task = asyncio.ensure_future(reader())
    await asyncio.sleep(0.5)
    task.cancel()
    try:
        await task
    except asyncio.CancelledError:
        print(f"  {label}: cancelled mid-body after {got} bytes")
    await asyncio.sleep(0.3)
    r = await sess.get(tls.url("/echo"), verify=CA)
    print(f"     session usable afterwards: {r.status_code}")
    await sess.close()


def cancellations() -> None:
    section(
        "niquests item 7a: cancellation of in-flight request (asyncio debug on, warnings as errors)"
    )
    with warnings.catch_warnings(record=True) as w:
        warnings.simplefilter("always")
        n = len(raw.conns)
        run(
            cancel_test(
                raw.url("/hang"),
                "cancel while waiting for response headers (h1)",
                n,
                lambda: raw.conns,
            )
        )
        run(cancel_test(tls.url("/slow?delay=5"), "cancel while waiting (h2)", 0, None))
        run(
            cancel_during_body(
                "cancel during streamed h2 body (slow drip)", tls.url("/drip?n=100&interval=0.1")
            )
        )
        run(
            cancel_during_body(
                "cancel during streamed h2 big body",
                tls.url("/stream?size=500000000&chunk=1000000"),
            )
        )
    print(
        "  Python warnings during cancellation tests:", [str(x.message)[:100] for x in w] or "none"
    )


async def timeout_cases() -> None:
    sess = niquests.AsyncSession(disable_http3=True)

    async def case(label, coro):
        t0 = time.perf_counter()
        try:
            r = await coro
            body = r.status_code
        except BaseException as e:  # noqa: BLE001
            body = f"!! {type(e).__name__}"
        print(f"  {label}: {body} after {time.perf_counter() - t0:.2f}s")

    await case(
        "read timeout 0.5 (server hangs before headers) timeout=(5,0.5)",
        sess.get(raw.url("/hang"), timeout=(5, 0.5)),
    )
    await case(
        "TimeoutConfiguration(read=0.5)",
        sess.get(raw.url("/hang"), timeout=niquests.TimeoutConfiguration(read=0.5)),
    )
    await case(
        "TimeoutConfiguration(total=0.5)",
        sess.get(raw.url("/hang"), timeout=niquests.TimeoutConfiguration(total=0.5)),
    )
    bh = lab.BlackholeListener()
    await case(
        "connect timeout 0.5 to blackholed local port",
        sess.get(f"http://127.0.0.1:{bh.port}/", timeout=(0.5, 5)),
    )
    bh.close()
    await case(
        "drip body 8x0.3s (2.4s), read=1.0 -> expected OK (read timeout is per-read)",
        sess.get(tls.url("/drip?n=8&interval=0.3"), verify=CA, timeout=(5, 1.0)),
    )
    await case(
        "drip body 8x0.3s, TimeoutConfiguration(total=1.0) -> is total wall-clock?",
        sess.get(
            tls.url("/drip?n=8&interval=0.3"),
            verify=CA,
            timeout=niquests.TimeoutConfiguration(total=1.0),
        ),
    )

    async def with_total():
        async with asyncio.timeout(1.0):
            return await sess.get(tls.url("/drip?n=8&interval=0.3"), verify=CA)

    await case("asyncio.timeout(1.0) wrapper around same request (own total timeout)", with_total())
    await sess.close()


def timeouts() -> None:
    section("niquests item 7b: connect / read / total timeouts")
    run(timeout_cases(), 60)


if __name__ == "__main__":
    cancellations()
    timeouts()
    loop.call_soon_threadsafe(loop.stop)
    for s in (raw, h2srv, tls):
        s.close()
