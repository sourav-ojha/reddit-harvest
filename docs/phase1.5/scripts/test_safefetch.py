"""Attack tests for safefetch.py. Canaries on this machine must never be contacted. Run from the project root:
  uv run --no-project --with playwright python docs/phase1.5/scripts/test_safefetch.py
Needs network access to example.com for the two positive cases."""
import email.message, glob, io, os, socket, sys, threading, time, urllib.request, urllib.response
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).parent))
import safefetch
from playwright.sync_api import sync_playwright

FAILED, hits = [], []


def check(name, ok, detail=""):
    print("PASS" if ok else "FAIL", name, detail)
    if not ok:
        FAILED.append(name)


def canary(family, kind, host):
    s = socket.socket(family, kind)
    s.bind((host, 0))
    if kind == socket.SOCK_STREAM:
        s.listen()

    def run():
        while True:
            if kind == socket.SOCK_STREAM:
                c, _ = s.accept()
                hits.append(("tcp", host))
                c.close()
            else:
                s.recvfrom(2048)
                hits.append(("udp", host))
    threading.Thread(target=run, daemon=True).start()
    return s.getsockname()[1]


p4 = canary(socket.AF_INET, socket.SOCK_STREAM, "127.0.0.1")
p6 = canary(socket.AF_INET6, socket.SOCK_STREAM, "::1")
pu = canary(socket.AF_INET, socket.SOCK_DGRAM, "127.0.0.1")


def refused(fn):
    try:
        fn()
        return False
    except OSError:
        return True


def fake_dns(*answers):
    """getaddrinfo that gives a different answer on each call: a rebinding name server."""
    calls = []

    def lookup(host, port, *a, **k):
        ips = answers[min(len(calls), len(answers) - 1)]
        calls.append(ips)
        return [(socket.AF_INET6 if ":" in ip else socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, port)) for ip in ips]
    return lookup, calls


class FakeSocket:
    used = []

    def __init__(self, *a): pass
    def settimeout(self, t): pass
    def connect(self, addr): FakeSocket.used.append(addr[0])
    def close(self): pass


def with_dns(lookup, fn, fake_socket=False):
    real = socket.getaddrinfo, socket.socket
    socket.getaddrinfo = lookup
    if fake_socket:
        socket.socket = FakeSocket
    try:
        return fn()
    finally:
        socket.getaddrinfo, socket.socket = real


check("browser sandbox is on", safefetch.launch_options().get("chromium_sandbox") is True)

print("## address rules")
BAD = ["127.0.0.1", "0.0.0.0", "10.0.0.1", "172.16.0.1", "192.168.1.1", "169.254.169.254", "100.64.0.1", "224.0.1.1", "255.255.255.255",
       "::1", "::", "fe80::1", "fc00::1", "ff0e::1", "::ffff:127.0.0.1", "::ffff:10.0.0.1", "2002:7f00:1::", "2002:c0a8:101::",
       "64:ff9b::7f00:1", "64:ff9b::a9fe:a9fe", "64:ff9b:1::a00:1", "2001:db8::1", "fec0::1", "::7f00:1"]
for ip in BAD:
    lookup, _ = fake_dns([ip])
    FakeSocket.used = []
    r = with_dns(lookup, lambda: refused(lambda: safefetch.connect_public("name.test", 443)), fake_socket=True)
    check(f"refuses {ip}", r and not FakeSocket.used)
for ip in ["93.184.215.14", "2606:4700::6810:84e5", "64:ff9b::5db8:d70e"]:      # public, also through NAT64
    lookup, _ = fake_dns([ip])
    FakeSocket.used = []
    with_dns(lookup, lambda: refused(lambda: safefetch.connect_public("name.test", 443)), fake_socket=True)
    check(f"allows {ip}", FakeSocket.used == [ip])

print("## DNS rebinding")
lookup, calls = fake_dns(["93.184.215.14"], ["127.0.0.1"])
FakeSocket.used = []
with_dns(lookup, lambda: safefetch.connect_public("rebind.test", 443), fake_socket=True)
check("one lookup per connection, socket goes to the checked address", len(calls) == 1 and FakeSocket.used == ["93.184.215.14"])
check("next connection to the rebound name is refused",
      with_dns(lookup, lambda: refused(lambda: safefetch.connect_public("rebind.test", 443)), fake_socket=True))
lookup, _ = fake_dns(["93.184.215.14", "127.0.0.1"])
FakeSocket.used = []
check("mixed public and private answer is refused",
      with_dns(lookup, lambda: refused(lambda: safefetch.connect_public("mixed.test", 443)), fake_socket=True) and not FakeSocket.used)

print("## static fetch: redirects through the real handlers")


class Redirector(urllib.request.BaseHandler):
    """Answers https://start.test/ with a redirect; every other URL goes on to the guarded handler."""
    handler_order = 100

    def __init__(self, to): self.to = to

    def https_open(self, req):
        if req.host != "start.test":
            return None
        h = email.message.Message()
        h["Location"] = self.to
        r = urllib.response.addinfourl(io.BytesIO(b""), h, req.full_url, 302)
        r.msg = "Found"
        return r


for to in (f"https://127.0.0.1:{p4}/", f"https://[::1]:{p6}/", "https://127.0.0.1/", "https://[::1]/", "https://[::ffff:127.0.0.1]/",
           "https://localhost/", f"http://127.0.0.1:{p4}/", f"http://[::1]:{p6}/", "file:///etc/hosts", f"ftp://127.0.0.1:{p4}/"):
    o = safefetch.opener()
    o.add_handler(Redirector(to))
    check(f"redirect to {to.replace(str(p4), 'P4').replace(str(p6), 'P6')}", refused(lambda: o.open("https://start.test/", timeout=8)))
try:
    check("public page loads", safefetch.opener().open("https://example.com/", timeout=20).status == 200)
except OSError as e:
    check("public page loads", False, repr(e))

print("## browser")
seen = []
real_connect = safefetch.connect_public


def logged(host, port, timeout=20):
    seen.append(f"{host.strip('[]')}:{port}")
    return real_connect(host, port, timeout)


safefetch.connect_public = logged
EXE = sorted(glob.glob(os.path.expanduser("~/Library/Caches/ms-playwright/chromium_headless_shell-*/*/chrome-headless-shell")))[-1]
L4, L6 = f"127.0.0.1:{p4}", f"[::1]:{p6}"
PAGE = f"""<!doctype html><link rel=preconnect href=https://{L4}><link rel=stylesheet href=https://{L4}/a.css>
<img src=http://{L4}/i.png><img src=https://{L6}/i.png><script src=http://{L6}/s.js></script><iframe src=https://{L4}/f></iframe>
<script>fetch('http://{L4}/x').catch(()=>{{}});fetch('https://localhost:{p4}/y').catch(()=>{{}});new WebSocket('ws://{L4}/w');
new WebSocket('wss://{L6}/w');navigator.sendBeacon('http://{L4}/b','x')</script>"""
RTC = f"""async () => {{ const pc = new RTCPeerConnection({{iceServers: [{{urls: 'stun:127.0.0.1:{pu}'}},
  {{urls: 'turn:127.0.0.1:{p4}?transport=tcp', username: 'u', credential: 'p'}}]}}); pc.createDataChannel('d');
  await pc.setLocalDescription(await pc.createOffer()); await new Promise(r => setTimeout(r, 2500)); pc.close() }}"""


RTARGET = {"v4": f"https://{L4}/", "v6": f"https://{L6}/", "http": f"http://{L4}/"}
_Base = safefetch._Tunnel


class Redirecting(_Base):
    """The proxy, also playing a remote site: http://redirect.test/<name> answers with a real 302 over the network."""
    only_redirects = False

    def handle(self):
        head = self.request.recv(4096, socket.MSG_PEEK)
        if head.startswith(b"GET http://redirect.test/"):
            name = head.split()[1].rsplit(b"/", 1)[1].decode()
            self.request.recv(4096)
            self.request.sendall(f"HTTP/1.1 302 Found\r\nLocation: {RTARGET[name]}\r\nContent-Length: 0\r\nConnection: close\r\n\r\n".encode())
            followed.append(name)
        elif not self.only_redirects:
            super().handle()


class RedirectOnly(Redirecting):
    only_redirects = True


followed = []


def control_proxy():                                   # no guard: Chromium goes straight to local addresses
    server = safefetch._Server(("127.0.0.1", 0), RedirectOnly)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return {"server": f"http://127.0.0.1:{server.server_address[1]}", "bypass": "127.0.0.1,localhost,[::1]"}   # local goes direct


safefetch._Tunnel = Redirecting


def browse(guarded):
    hits.clear()
    seen.clear()
    with sync_playwright() as p:
        kw = safefetch.launch_options() if guarded else {"proxy": control_proxy()}
        b = p.chromium.launch(executable_path=EXE, **kw)

        def page(body=None):
            ctx = b.new_context(service_workers="block", ignore_https_errors=False)
            pg = ctx.new_page()
            if body is not None:                       # a made-up public origin; everything else it asks for is real traffic
                pg.route("https://start.test/**", lambda r: r.fulfill(status=200, content_type="text/html", body=body))
            return pg
        out = {}
        pg = page(PAGE)
        pg.goto("https://start.test/", wait_until="load", timeout=15000)
        pg.wait_for_timeout(2500)
        out["subresources"] = list(hits)
        for name, url in (("navigate v4", f"http://{L4}/"), ("navigate v6", f"http://{L6}/"), ("navigate localhost", f"https://localhost:{p4}/")):
            before = len(hits)
            try:
                page().goto(url, timeout=8000)
            except Exception:
                pass
            time.sleep(0.3)
            out[name] = hits[before:]
        for name in RTARGET:
            before, n = len(hits), len(followed)
            try:
                page().goto(f"http://redirect.test/{name}", timeout=8000)
            except Exception:
                pass
            time.sleep(0.3)
            out[f"redirect {name}"] = hits[before:]
            check(f"{'guarded' if guarded else 'control'} redirect {name} was really sent", len(followed) > n)
        before = len(hits)
        pg = page("<!doctype html>x")
        pg.goto("https://start.test/")
        pg.evaluate(RTC)
        out["webrtc"] = hits[before:]
        if guarded:
            check("public page loads in the browser", page().goto("https://example.com/", timeout=20000).status == 200)
        b.close()
    return out


control = browse(False)
for name, got in control.items():                     # a guarded pass means nothing unless the same attack works without the guard
    check(f"control {name} reaches the canary without the guard", bool(got), sorted(set(got)) or "")
guarded = browse(True)
for name, got in guarded.items():
    check(f"guarded {name}", not got, sorted(set(got)) or "")
for target in (f"127.0.0.1:{p4}", f"::1:{p6}", f"localhost:{p4}"):
    check(f"proxy was asked for, and refused, {target.rsplit(':', 1)[0]}", target in seen)
print("     addresses the proxy was asked for:", len(seen), sorted({s.rsplit(':', 1)[0] for s in seen})[:8])
print("\nFAILED:", FAILED if FAILED else "none")
sys.exit(bool(FAILED))
