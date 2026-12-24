# Page-fetch guard: security fix, tests and limits

2026-12-24. Applies to the Phase 1.5 verification scripts only (`scripts/fetch.py`, `scripts/fix.py`). No engine code is involved.

## The problem

**Reported** by an automated security review: the script checked only the first URL, so a redirect could lead the fetch to this machine
or the local network. The URLs come from model web research, so they are untrusted.

**Found while testing the first fix**, in two places:
- The browser sent WebRTC traffic over UDP **around** the filtering proxy. A test page reached a local UDP listener. My earlier statement
  that the fix covered all headless-browser traffic was wrong.
- IPv6 forms that lead to private IPv4 addresses (NAT64, `64:ff9b::/96`) and multicast addresses passed the address check.

## The fix (`scripts/safefetch.py`)

| Layer | Rule |
|---|---|
| Address | Only globally routable, non-multicast addresses. IPv4-mapped, 6to4 and NAT64 forms are judged by the IPv4 address inside |
| Connection | The name is resolved once; if **any** answer is not public, refused; the socket connects to the checked address, not to the name |
| Scope | HTTPS on port 443 only; `reddit.com` refused |
| Static fetch | Own URL opener with only the guarded HTTPS handler: no plain HTTP, file, ftp, data or environment proxy. Each redirect hop connects through the same guard |
| Browser | All HTTP(S) and WebSocket traffic through a local proxy using the same connect function; loopback not exempt; WebRTC limited to the proxy; QUIC off; service workers blocked by `fetch.py` |

## Tests

```bash
uv run --no-project --with playwright python docs/phase1.5/scripts/test_safefetch.py
```

Result on 2026-12-24: **65 passed, 0 failed** (headless Chromium, Python 3.13). Listeners on `127.0.0.1` and `::1` (TCP) and
`127.0.0.1` (UDP) stand in for local services. Every guarded browser case has a control showing the same attack reaches the listener
without the guard.

| Area | What was tried | How it was simulated |
|---|---|---|
| Address rules | 22 non-public addresses refused, 3 public allowed (one through NAT64) | DNS answers and sockets faked |
| DNS rebinding | Second answer points to loopback; mixed public and private answer | Faked DNS. No real rebinding name server |
| Static redirects | To IPv4 and IPv6 loopback, IPv4-mapped, `localhost`, plain HTTP, file, ftp | A stand-in first response, then the real redirect and connection handlers |
| Browser navigation | Direct, IPv4, IPv6, `localhost` | Real |
| Browser redirects | HTTPS IPv4, HTTPS IPv6, plain HTTP | Real 302 over the network, sent by a stand-in remote site inside the test proxy |
| Browser subresources | preconnect, stylesheet, image, script, iframe, fetch, WebSocket (`ws`, `wss`), beacon | Real requests from a test page |
| WebRTC | STUN over UDP, TURN over TCP | Real |
| Public access | `example.com`, static and browser | Real |

## Is every connection covered?

**Every connection these scripts make, as far as the design and the tests show:** yes for static fetches, which have one way to open a
socket. For the browser, yes for the kinds tested above. This is not a proof.

Not covered, or not tested:
- **Browser paths not tried:** WebTransport, HTTP authentication schemes, downloads, extensions. QUIC is switched off but was not tested.
  A future Chromium or a changed launch flag could open a new path. The guard relies on the browser honouring its proxy and WebRTC settings.
- **A browser compromised by a hostile page** ignores all of this. The guard is not a sandbox.
- **"Public" is by address only.** A device on your own network with a globally routable address (common with IPv6) would be allowed on
  port 443. This machine had no global IPv6 address when tested.
- **Name lookups still leave the machine:** the guard stops connections, not DNS queries.
- A network with its own translation prefix (not `64:ff9b::/96`) is not recognised.

A stronger setup would run fetching in a container or with firewall rules that block private ranges. Not done.

## Current verification and past runs are separate

**Now:** the guard behaves as above, and the cited pages load or are refused by their sites (none refused by the guard).

**Past runs: unknown.** Before the fix these scripts fetched the cited pages several times without protection on redirects, and the
browser pass ran those pages' JavaScript with only the first and final address of the page checked (nothing on subresources or WebRTC).
An interim version had the WebRTC gap; it was run only against local test listeners and, without the browser, against the cited pages.
**No redirect or connection logs were kept**, so it cannot be shown that nothing local was contacted. The pages loading normally today is
not evidence about what happened then.

The claim-check results were not re-collected with the guard.
