"""httpx2 item 7: AsyncClient in its own thread/loop, cancellation, timeouts (+ DNS-timing backend)."""

import asyncio
import ssl
import threading
import time
import warnings

import httpx2
import lab
from harness import section

raw = lab.RawServer(lambda h, b, cn: lab.Hang(30) if b"/hang" in h else lab.http_response(b"ok"))
c = lab.Certs()
tls = lab.AsgiServer(ssl_files=(c.server_crt, c.server_key))
CTX = ssl.create_default_context(cafile=str(c.ca_pem))

loop = asyncio.new_event_loop()
loop.set_debug(True)
threading.Thread(target=loop.run_forever, daemon=True).start()


def run(coro, timeout=40):
    return asyncio.run_coroutine_threadsafe(coro, loop).result(timeout)


async def cancel_test(url: str, label: str, srv_conns=None, before=0) -> None:
    async with httpx2.AsyncClient(verify=CTX, http2=True) as cl:
        task = asyncio.ensure_future(cl.get(url, timeout=30))
        await asyncio.sleep(0.4)
        t0 = time.perf_counter()
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            print(
                f"  {label}: CancelledError {1000 * (time.perf_counter() - t0):.1f} ms after cancel()"
            )
        await asyncio.sleep(0.3)
        if srv_conns:
            conns = srv_conns()[before:]
            print(
                f"     server: connections={len(conns)} closed_by_peer={[x.closed_by_peer_at is not None for x in conns]}"
            )
        r = await cl.get(raw.url("/ok"))
        print(f"     same client usable after cancel: {r.status_code}")


async def cancel_body(label: str, url: str) -> None:
    async with httpx2.AsyncClient(verify=CTX, http2=True) as cl:
        got = 0

        async def reader():
            nonlocal got
            async with cl.stream("GET", url) as r:
                async for chunk in r.aiter_bytes(65536):
                    got += len(chunk)

        task = asyncio.ensure_future(reader())
        await asyncio.sleep(0.5)
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            print(f"  {label}: cancelled mid-body after {got} bytes")
        await asyncio.sleep(0.3)
        r = await cl.get(tls.url("/echo"))
        print(f"     client usable afterwards: {r.status_code}")


async def timeouts() -> None:
    async def case(label, coro):
        t0 = time.perf_counter()
        try:
            r = await coro
            res = r.status_code
        except BaseException as e:  # noqa: BLE001
            res = f"!! {type(e).__name__}"
        print(f"  {label}: {res} after {time.perf_counter() - t0:.2f}s")

    async with httpx2.AsyncClient(verify=CTX, http2=True) as cl:
        await case(
            "Timeout(connect=5, read=0.5) vs hanging server",
            cl.get(raw.url("/hang"), timeout=httpx2.Timeout(5, read=0.5)),
        )
        bh = lab.BlackholeListener()
        await case(
            "connect timeout 0.5 to blackholed local port",
            cl.get(f"http://127.0.0.1:{bh.port}/", timeout=httpx2.Timeout(5, connect=0.5)),
        )
        bh.close()
        await case(
            "drip 8x0.3s read=1.0 (per-read) -> expect OK",
            cl.get(tls.url("/drip?n=8&interval=0.3"), timeout=httpx2.Timeout(5, read=1.0)),
        )

        async def with_total():
            async with asyncio.timeout(1.0):
                return await cl.get(tls.url("/drip?n=8&interval=0.3"))

        await case("asyncio.timeout(1.0) total wall-clock wrapper", with_total())
        print("  httpx2.Timeout has no `total`; params: connect/read/write/pool")


async def dns_backend() -> None:
    """Demonstrate a custom async network backend that times getaddrinfo separately."""
    import socket

    import httpcore2

    class TimedBackend(httpcore2.AnyIOBackend):
        last: dict[str, float] = {}

        async def connect_tcp(
            self, host, port, timeout=None, local_address=None, socket_options=None
        ):
            t0 = time.perf_counter()
            infos = await asyncio.get_running_loop().getaddrinfo(
                host, port, type=socket.SOCK_STREAM
            )
            TimedBackend.last["dns_ms"] = (time.perf_counter() - t0) * 1000
            # prefer IPv4 first to avoid the ::1 stall (sketch of a poor-man's happy eyeballs)
            infos.sort(key=lambda i: i[0] != socket.AF_INET)
            return await super().connect_tcp(
                infos[0][4][0], port, timeout, local_address, socket_options
            )

    transport = httpx2.AsyncHTTPTransport()
    transport._pool._network_backend = TimedBackend()
    async with httpx2.AsyncClient(transport=transport) as cl:
        t0 = time.perf_counter()
        r = await cl.get(f"http://localhost:{raw.port}/ok")
        print(
            f"  localhost via TimedBackend: {r.status_code} in {1000 * (time.perf_counter() - t0):.1f} ms, dns={TimedBackend.last}"
        )


if __name__ == "__main__":
    section("httpx2 item 7a: cancellation (asyncio debug on)")
    with warnings.catch_warnings(record=True) as w:
        warnings.simplefilter("always")
        n = len(raw.conns)
        run(cancel_test(raw.url("/hang"), "cancel waiting for headers (h1)", lambda: raw.conns, n))
        run(cancel_test(tls.url("/slow?delay=5"), "cancel waiting (h2)"))
        run(cancel_body("cancel streamed h2 body (slow drip)", tls.url("/drip?n=100&interval=0.1")))
        run(
            cancel_body(
                "cancel streamed h2 big body", tls.url("/stream?size=500000000&chunk=1000000")
            )
        )
    print("  Python warnings:", [str(x.message)[:100] for x in w] or "none")
    section("httpx2 item 7b: timeouts")
    run(timeouts(), 60)
    section("httpx2 item 5b: DNS phase via custom network backend")
    try:
        run(dns_backend())
    except Exception as e:  # noqa: BLE001
        print("  !!", type(e).__name__, e)
    loop.call_soon_threadsafe(loop.stop)
    raw.close()
    tls.close()
