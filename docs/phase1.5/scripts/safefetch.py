"""Fetch untrusted URLs without reaching this machine or its network.

The address is checked at the moment of connecting, so redirects, subresources and changing DNS answers are all covered.
Only HTTPS on port 443 to public addresses; reddit.com is never contacted. What this does not cover: SAFEFETCH.md."""
import http.client
import ipaddress
import select
import socket
import socketserver
import ssl
import threading
import urllib.request


_NAT64 = ipaddress.ip_network("64:ff9b::/96")
_GLOBAL_V6 = ipaddress.ip_network("2000::/3")             # the only IPv6 space handed out for the public internet


def is_public(address):
    ip = ipaddress.ip_address(address.split("%")[0])
    if ip.version == 6:                                  # judge the IPv4 address an IPv6 form would actually reach
        inner = ip.ipv4_mapped or ip.sixtofour
        if ip in _NAT64:
            inner = ipaddress.IPv4Address(int(ip) & 0xFFFFFFFF)
        if inner:
            ip = inner
    return ip.is_global and not ip.is_multicast and (ip.version == 4 or ip in _GLOBAL_V6)


def connect_public(host, port, timeout=20):
    host = host.strip("[]").rstrip(".").lower()
    if port != 443 or host == "reddit.com" or host.endswith(".reddit.com"):
        raise OSError(f"refused: {host}:{port}")
    infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    if not infos or not all(is_public(i[4][0]) for i in infos):
        raise OSError(f"refused non-public address for {host}")
    last = None
    for family, kind, proto, _, addr in infos:           # connect to the address just checked, not to the name
        s = socket.socket(family, kind, proto)
        s.settimeout(timeout)
        try:
            s.connect(addr)
            return s
        except OSError as e:
            s.close()
            last = e
    raise last


class _Connection(http.client.HTTPSConnection):
    def connect(self):
        self.sock = ssl.create_default_context().wrap_socket(connect_public(self.host, self.port, self.timeout), server_hostname=self.host)


class _Https(urllib.request.HTTPSHandler):
    def https_open(self, req):
        return self.do_open(_Connection, req)


def opener():
    o = urllib.request.OpenerDirector()                  # no http, file, ftp, data or environment proxy handlers
    for h in (_Https(), urllib.request.HTTPRedirectHandler(), urllib.request.HTTPDefaultErrorHandler(),
              urllib.request.HTTPErrorProcessor(), urllib.request.UnknownHandler()):
        o.add_handler(h)
    return o


class _Tunnel(socketserver.BaseRequestHandler):
    def handle(self):
        head = b""
        while b"\r\n\r\n" not in head and len(head) < 8192:
            chunk = self.request.recv(4096)
            if not chunk:
                return
            head += chunk
        try:
            method, target = head.split()[:2]
            host, port = target.decode().rsplit(":", 1)
            if method != b"CONNECT":
                raise OSError("only CONNECT")
            up = connect_public(host, int(port))
        except (OSError, ValueError):
            self.request.sendall(b"HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\n\r\n")
            return
        with up:
            self.request.sendall(b"HTTP/1.1 200 Connection established\r\n\r\n")
            peers = {self.request: up, up: self.request}
            while True:
                ready = select.select(list(peers), [], [], 30)[0]
                if not ready:
                    return
                for s in ready:
                    data = s.recv(65536)
                    if not data:
                        return
                    peers[s].sendall(data)


class _Server(socketserver.ThreadingTCPServer):
    daemon_threads = True

    def handle_error(self, request, client_address):     # a tunnel closed mid-transfer is normal
        pass


def browser_proxy():
    """Start a local filtering proxy; returns the value for Playwright's launch(proxy=...)."""
    server = _Server(("127.0.0.1", 0), _Tunnel)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    # <-loopback> stops Chromium from sending localhost traffic around the proxy
    return {"server": f"http://127.0.0.1:{server.server_address[1]}", "bypass": "<-loopback>"}


def launch_options():
    """Arguments for Playwright's chromium.launch()."""
    # WebRTC sends UDP around any HTTP proxy unless told not to; QUIC is UDP too
    return {"proxy": browser_proxy(), "chromium_sandbox": True,            # Playwright leaves it off by default
            "args": ["--force-webrtc-ip-handling-policy=disable_non_proxied_udp", "--disable-quic"]}
