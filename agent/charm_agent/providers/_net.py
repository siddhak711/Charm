"""Which web addresses the agent may reach: public http and https only. Never this machine or its network."""

import asyncio
import contextlib
import ipaddress
import os
import socket
import urllib.request
from collections.abc import Callable
from urllib.parse import urlsplit, urlunsplit

LOCAL = "addresses on this machine or its private network are not allowed"
_LOCAL_NAMES = (".localhost", ".local", ".internal", ".lan", ".home.arpa")


def public_ip(text: str) -> bool:
    ip = ipaddress.ip_address(text)
    mapped = getattr(ip, "ipv4_mapped", None)
    return (mapped or ip).is_global


def trusted_private(host: str, address: str) -> bool:
    """Whether a host the person named in CHARM_AGENT_PRIVATE_HOSTS may be reached at this private address.

    A university's sign-in host resolves to a private address from inside its own network. Names are
    separated by commas, and one that starts with a dot covers every host under it. This machine itself
    and link-local addresses, where cloud credentials are served, stay out of reach for every name.
    """
    host = host.rstrip(".").lower()
    names = [name.strip().lower() for name in os.environ.get("CHARM_AGENT_PRIVATE_HOSTS", "").split(",")]
    if not any(host.endswith(name) if name.startswith(".") else host == name for name in names if name.strip(".")):
        return False
    ip = ipaddress.ip_address(address)
    ip = getattr(ip, "ipv4_mapped", None) or ip
    return ip.is_private and not (ip.is_loopback or ip.is_link_local or ip.is_unspecified)


def _literal(host: str) -> str | None:
    """The address a host stands for when it is written as a number, in any spelling a browser accepts."""
    try:
        return str(ipaddress.ip_address(host))
    except ValueError:
        pass
    if host and all(c in "0123456789abcdefx." for c in host):
        try:  # 127.1, 2130706433 and 0x7f.0.0.1 all mean 127.0.0.1.
            return socket.inet_ntoa(socket.inet_aton(host))
        except OSError:
            return None
    return None


def proxied(scheme: str = "https") -> bool:
    return bool(urllib.request.getproxies().get(scheme))


def refuse_url(url: str, resolve: bool = True) -> str | None:
    """Why this address may not be reached, or None when it may."""
    try:
        parts = urlsplit(url)
        host = (parts.hostname or "").rstrip(".").lower()
    except ValueError:
        return "the address is not valid"
    if parts.scheme not in ("http", "https"):
        return "only http and https addresses are allowed"
    if not host:
        return "the address has no host"
    if host == "localhost" or host.endswith(_LOCAL_NAMES):
        return LOCAL
    literal = _literal(host)
    if literal:
        return None if public_ip(literal) else LOCAL
    if not resolve:
        return None
    try:
        found = socket.getaddrinfo(host, None, type=socket.SOCK_STREAM)
    except OSError:
        # Behind a proxy the proxy looks the name up, and it cannot reach this machine's network.
        return None if proxied(parts.scheme) else "the host name does not resolve"
    if any(not public_ip(info[4][0]) and not trusted_private(host, info[4][0]) for info in found):
        return LOCAL
    return None


class Gatekeeper:
    """A forwarding proxy on this machine that the agent's browser is made to use.

    The browser's own request hook does not see the later hops of a redirect, so a public page
    could send the browser on to this machine. Here every connection is checked at the moment it
    is made, against the address actually connected to, so a redirect, a web socket or a host
    name that changes what it resolves to cannot reach a private address either.
    """

    def __init__(self, refuse: Callable[[str, bool], str | None] = refuse_url) -> None:
        self._refuse = refuse
        self._server: asyncio.Server | None = None
        self._open: set[asyncio.Task[None]] = set()
        self.refused: list[str] = []  # Hosts turned away, for the browser to report.

    async def start(self) -> str:
        self._server = await asyncio.start_server(self._serve, "127.0.0.1", 0, limit=1 << 20)
        return f"http://127.0.0.1:{self._server.sockets[0].getsockname()[1]}"

    async def stop(self) -> None:
        if self._server:
            self._server.close()
            self._server = None
        open_now = list(self._open)
        for task in open_now:
            task.cancel()
        await asyncio.gather(*open_now, return_exceptions=True)

    async def _connect(self, url: str, host: str, port: int, tunnel: bool) -> tuple[asyncio.StreamReader, asyncio.StreamWriter, bool]:
        """A connection towards the host, and whether it goes through another proxy. PermissionError when refused."""
        why = self._refuse(url, False)
        if why:
            raise PermissionError(why)
        scheme = "https" if tunnel else "http"
        onward = None if urllib.request.proxy_bypass(host) else urllib.request.getproxies().get(scheme)
        if onward:
            # Another proxy makes the connection. Check what the name resolves to here, as far as it does.
            why = await asyncio.to_thread(self._refuse, url, True)
            if why:
                raise PermissionError(why)
            via = urlsplit(onward)
            reader, writer = await asyncio.open_connection(via.hostname, via.port or 80)
            if tunnel:
                writer.write(f"CONNECT {host}:{port} HTTP/1.1\r\nHost: {host}:{port}\r\n\r\n".encode("latin-1"))
                answer = await reader.readuntil(b"\r\n\r\n")
                if b" 200" not in answer.split(b"\r\n", 1)[0]:
                    writer.close()
                    raise OSError(answer.split(b"\r\n", 1)[0].decode("latin-1"))
            return reader, writer, True
        found = await asyncio.get_running_loop().getaddrinfo(host, port, type=socket.SOCK_STREAM)
        failure: Exception = PermissionError(LOCAL)
        for info in found:
            address = info[4][0]
            # Connect to the very address that was checked, never to the name again.
            refused = self._refuse(f"http://{f'[{address}]' if ':' in address else address}:{port}/", False)
            if refused and not trusted_private(host, address):
                continue
            try:
                reader, writer = await asyncio.open_connection(address, port)
            except OSError as error:
                failure = error
                continue
            return reader, writer, False
        raise failure

    @staticmethod
    async def _pipe(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            while data := await reader.read(1 << 16):
                writer.write(data)
                await writer.drain()
        except (OSError, asyncio.IncompleteReadError):
            pass
        finally:
            with contextlib.suppress(Exception):
                writer.close()

    async def _serve(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        onward: asyncio.StreamWriter | None = None
        task = asyncio.current_task()
        if task:
            self._open.add(task)
            task.add_done_callback(self._open.discard)
        try:
            head = (await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), 60)).decode("latin-1")
            first, *headers = head.split("\r\n")
            method, target, version = first.split(" ", 2)
            tunnel = method.upper() == "CONNECT"
            if tunnel:
                host, _, number = target.rpartition(":")
                host, port, url = host.strip("[]"), int(number), f"https://{target}/"
            else:
                parts = urlsplit(target)
                host, port, url = parts.hostname or "", parts.port or 80, target
            try:
                far, onward, proxied_on = await self._connect(url, host, port, tunnel)
            except PermissionError as error:
                self.refused.append(f"{host}: {error}")
                writer.write(b"HTTP/1.1 403 Forbidden\r\nConnection: close\r\nContent-Length: 0\r\n\r\n")
                return
            except (OSError, asyncio.IncompleteReadError):
                writer.write(b"HTTP/1.1 502 Bad Gateway\r\nConnection: close\r\nContent-Length: 0\r\n\r\n")
                return
            if tunnel:
                writer.write(b"HTTP/1.1 200 Connection established\r\n\r\n")
            else:
                # One request per connection: the next one may be for a different host and is checked afresh.
                path = target if proxied_on else urlunsplit(("", "", parts.path or "/", parts.query, ""))
                kept = [h for h in headers if h and not h.lower().startswith(("proxy-connection:", "connection:", "proxy-authorization:"))]
                onward.write("\r\n".join([f"{method} {path} {version}", *kept, "Connection: close", "", ""]).encode("latin-1"))
            await writer.drain()
            await asyncio.gather(self._pipe(reader, onward), self._pipe(far, writer))
        except (OSError, ValueError, asyncio.IncompleteReadError, asyncio.LimitOverrunError, asyncio.TimeoutError):
            pass
        finally:
            for end in (writer, onward):
                with contextlib.suppress(Exception):
                    if end:
                        end.close()
