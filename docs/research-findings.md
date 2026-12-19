# Reddit no-API crawler research — findings (2026-12-19)

## TL;DR
- Reddit shut anonymous access in 2026: `.json` → 403 "blocked by network security" (announced 2026-05-28 per vendor blogs), RSS ends 2026-11-13 / 429s, public Data API closing by Mar 2027 (per TechCrunch/TechRepublic reports, not verified at primary source).
- **From this machine's IP (a residential connection) every direct Reddit route is blocked**: curl, curl_cffi (chrome131 + safari18), real Playwright browser, all hit 403 or the reCAPTCHA page ("Prove your humanity"). old.reddit.com 302s to login. RSS → 429.
- So all `.json`-based repos fail here. That proves nothing about their code — it proves the IP/fingerprint is the gate, not the parser. A clean IP test is still needed.
- **Only route that works today, keyless: Arctic Shift archive API** (tested live, data ~2 days fresh). Wrapper BAScraper works after a 3-line patch.

## Live test results (this IP)
| Route | Result |
|---|---|
| www.reddit.com/r/python/hot.json (curl, UA spoof) | 403 block page |
| same, curl_cffi chrome131 / safari18_0 | 403 |
| same, real Chromium via Playwright | 403 |
| www.reddit.com/r/python/ HTML (chrome131 TLS) | 200 but reCAPTCHA interstitial, 0 posts |
| old.reddit.com | 302 → /login |
| .rss | 429 |
| arctic-shift.photon-reddit.com/api/{posts,comments,subreddits}/search | 200, ~2s, newest post 2026-12-17 |
| YARS (live) | 403 → returns `[]` silently (swallows error) |
| BAScraper (live, unpatched) | crashes: asserts `X-RateLimit-Remaining` header, server only sends `x-ratelimit-reset` |
| BAScraper (patched) | works, returned posts; throttle is crude (1 req/min) because of my placeholder patch |

## Update: mobile hotspot test (mobile carrier connection)
| Route | Result |
|---|---|
| `.json` via curl | 403 block page (same as home IP) |
| `.json` via fetch() inside a real Chromium page on the same IP | 403 |
| `/r/python/` HTML via curl_cffi (chrome131/safari) | reCAPTCHA page ("Prove your humanity") |
| `/r/python/` HTML via real Chromium (Playwright) | **200, real content, `<shreddit-post>` elements with id/title/score/comment-count attrs** |
| `.rss` | 404 in browser; other probes timed out (flaky hotspot DNS) |

Conclusions:
- `.json` is dead **everywhere**, even from a mobile IP inside a real browser. It is a policy block, not IP reputation. Every `.json`-based repo (YARS, ScrapiReddit, proxidize, easy-reddit-downloader, etc.) is broken regardless of proxy.
- Plain-HTTP clients, even with Chrome TLS impersonation, get the captcha page. A real browser gets the page. So tier 2 needs a real (stealth) browser, not just curl_cffi.
- Not yet tested: real browser on the home IP (only `.json` was tried there), so we cannot say whether the home IP is flagged or only the non-browser clients were.

## Update 2: live runs of browser-era repos (mobile hotspot, ~12 requests total)
**omkarcloud/reddit-scraper = only direct-Reddit tool that worked.** It does not scrape HTML or `.json`. It mints an anonymous OAuth token via Reddit's Android-app identity (`installed_client` grant, hardcoded app client id + app UA, no login, no key) and calls `oauth.reddit.com` legacy JSON paths with it. Its own docs (dated Sept-Oct 2026) say all of www/old/api `.json` and all HTML are walled for every client and egress, incl. residential and datacenter proxies in six countries; only the app-token route is open.

| Call (via local omkarcloud server, 127.0.0.1) | Result |
|---|---|
| /subreddits/posts hot (limit 3) | 200, 2.0s, full structured JSON (post, author, flair, stats, flags) |
| /subreddits/details python, learnpython | 200, <1s, subreddit info + 11 rules |
| /subreddits/posts top week | 200, 0.4s |
| /subreddits/posts new | **500: "network-security wall"**, persisted across 5 min cooldown + retries with fresh tokens |
| /search/posts | **500: wall** |
| reddrix (camoufox, r/python new, max 3, no comments) | exit 0, **zero items, no error** (silent failure; ran concurrently with omkarcloud on same IP so cause unconfirmed; also auto-downloaded ~54 MB GeoIP + fpgen model) |

Notes from omkarcloud source (author claims, partly confirmed by our run):
- Rate limit: 100 oauth requests / 10 min **per client IP** (bucket is per IP, not per token); token mint and www pages have separate 200/10min counters. Not independently measured by us.
- Walls are per-path and per-token/exit and shift over time (they document /api/info, /api/morechildren, /comments/<id> walled since Oct 2026; /search walled for hours). Our `/new` and `/search` walls match that pattern.
- Comment trees need a real headed Chrome on www.reddit.com (headless is walled), not the JSON API.
- Caveat: the token route impersonates Reddit's own Android app; same ToS problem as any scraping, and Reddit can kill it by rotating the app client id.

Updated verdict: tier 2 = app-token oauth client (copy omkarcloud's `fetch.py` approach) + headed browser only for comment trees. Proxies = per-IP bucket multiplier (each new IP gets a fresh 100/10 min), not a way around the wall.

## Repo triage (cloned to `repos/`)
| Repo | Stars | Last push | Method | Proxy | Verdict |
|---|---|---|---|---|---|
| datavorous/yars | 249 | 2026-08 | `.json` + requests | basic | Dead on blocked IP; silent empty result on 403 |
| josephrcox/easy-reddit-downloader | 182 | 2026-12 | `.json` | none | Untested live; same dependency on `.json` |
| JosephLai241/URS | 1056 | 2026-07 | PRAW (needs API key) | none | Out of scope (needs creds) |
| socius-org/RedditHarbor | 100 | 2026-12 | PRAW | none | Needs API key |
| Coding-Doctor-Omar/reddrix | 168 | 2026-11 | camoufox stealth browser | 1 file | Most promising direct-Reddit; needs browser download, not run yet |
| omkarcloud/reddit-scraper | 7 | 2026-11 | curl_cffi + patchright + /svc/shreddit partials, proxy + 429 handling (most complete) | yes | Best design to borrow; not run yet |
| proxidize/reddit-scraper | 22 | 2026-06 | `.json`, proxy + UA rotation | yes (12 files) | Good proxy layer to borrow; `.json` itself dead |
| vewaxio/ScrapiReddit | 18 | 2026-08 | `.json`, resume support | none | Good CLI/resume ideas; `.json` dead |
| maxjo020418/BAScraper | 24 | 2026-02 | Arctic Shift + PullPush wrapper | none needed | **Works** after header patch |
| Akhan521/Reddit-Crawler | 2 | 2026-12 | PRAW/`.json` + Lucene index + Flask | none | Low value; only the indexing/search idea is useful |
| 0anxt, mothivenkatesh, glowfi, reddit2text, ojytebuwolakoru | <170 | various | `.json`/OAuth | none | Skip |

## Ban-avoidance facts (sourced vs claimed)
- Observed here: IP-level block; not fixable by UA, headers, or TLS impersonation.
- Claimed by vendors (unverified, many sell proxies): datacenter IP ranges blocked, residential IPs pass; a JS challenge also needs a real browser; TLS fingerprint and IP reputation both matter; anonymous limit ~10 req/min.
- Treat all rate numbers as unverified until measured from a clean IP.

## Proposed own tool (combine pieces)
1. **Tier 1 – Archive**: Arctic Shift API via fixed BAScraper logic (bulk/historical, no ban risk). Torrent dumps for huge pulls.
2. **Tier 2 – Direct Reddit**: curl_cffi (chrome TLS) client from omkarcloud's approach, with fallback to camoufox/patchright browser when challenged.
3. **Proxy layer** (from proxidize): pool, per-IP cooldown, sticky sessions, rotate on 403/429, residential/mobile only.
4. **Safety**: token-bucket per IP (start ≤ 1 req/5 s), exponential backoff + jitter, circuit breaker on 403 (never retry-loop a block page), loud errors (YARS-style silent `[]` is the anti-pattern), resume/checkpoint (from ScrapiReddit).

## Open decisions / not yet done
- Clean-IP live test of tier 2 repos (reddrix, omkarcloud, proxidize, ScrapiReddit, easy-reddit-downloader).
- Browser binaries for camoufox/patchright need download (not done, needs approval).
- ToS: scraping Reddit anonymously violates its terms; fine for personal research, risky for commercial use.
