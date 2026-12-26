#!/usr/bin/env python3
"""Check every resource URL (and feed URL with --feeds) and report broken ones.

Many Chinese sites block foreign IPs or bots (403/412/429/451, timeouts), so
those are reported as "blocked" warnings, not failures. 567 is the block page of
Tencent EdgeOne's firewall, so it counts as blocked too. Only 404/410 and other
5xx count as broken.

A 503 is usually temporary, so those links are retried a few times. YouTube's
feed service sometimes answers 503 for hundreds of healthy channels at once, so
a YouTube feed that still returns 503 is reported as "unavailable", a warning.
A channel that is really gone returns 404 and still counts as broken.

Usage:
    python3 scripts/check_links.py [--feeds] [--json report.json]
Exit code 1 if anything is broken.
"""
import concurrent.futures as cf
import json
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130 Safari/537.36"
BLOCKED = {401, 403, 405, 412, 418, 429, 451, 567, 999}
YOUTUBE_FEED = "https://www.youtube.com/feeds/"
RETRY_WAITS = (5, 10, 20)  # seconds before each retry of the links that returned 503


def status(url):
    for method in (["-I"], []):  # HEAD first, then GET (some servers reject HEAD)
        r = subprocess.run(
            ["curl", "-s", "-o", "/dev/null", "-L", "--max-redirs", "8", "-m", "25", "-A", UA,
             "-H", "Accept-Language: zh-CN,zh;q=0.9,en;q=0.8", "-w", "%{http_code} %{url_effective}", *method, url],
            capture_output=True, text=True)
        code, _, final = r.stdout.partition(" ")
        code = int(code or 0)
        if 200 <= code < 400:
            return code, final
    return code, final


def check_all(urls):
    """Return {url: (code, final_url)}, retrying the ones that answer 503."""
    urls = list(dict.fromkeys(urls))
    with cf.ThreadPoolExecutor(16) as ex:
        found = dict(zip(urls, ex.map(status, urls)))
        for wait in RETRY_WAITS:
            retry = [u for u in urls if found[u][0] == 503]
            if not retry:
                break
            print(f"{len(retry)} link(s) returned 503, retrying in {wait}s", flush=True)
            time.sleep(wait)
            found.update(zip(retry, ex.map(status, retry)))
    return found


def classify(code, url):
    if 200 <= code < 400:
        return "ok"
    if code in BLOCKED:
        return "blocked"
    if code == 0:
        return "unreachable"
    if code == 503 and url.startswith(YOUTUBE_FEED):
        return "unavailable"
    return "broken"


def main():
    with_feeds = "--feeds" in sys.argv
    out_json = sys.argv[sys.argv.index("--json") + 1] if "--json" in sys.argv else None
    targets = []
    for p in sorted((ROOT / "data").glob("*.json")):
        for e in json.loads(p.read_text(encoding="utf-8")):
            targets.append((e["id"], "url", e["url"]))
            if with_feeds and "feed" in e and e["feed"]["format"] != "rsshub":
                targets.append((e["id"], "feed", e["feed"]["url"]))

    found = check_all(url for _, _, url in targets)
    results = []
    for rid, field, url in targets:
        code, final = found[url]
        results.append({"id": rid, "field": field, "url": url, "status": code, "final_url": final, "result": classify(code, url)})

    summary = {}
    for r in results:
        summary[r["result"]] = summary.get(r["result"], 0) + 1
    for r in sorted(results, key=lambda r: r["result"]):
        if r["result"] != "ok":
            print(f"{r['result']:12} {r['status']:>3}  {r['id']:40} {r['url']}")
    print(summary)
    if out_json:
        Path(out_json).write_text(json.dumps(results, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    sys.exit(1 if summary.get("broken") else 0)


if __name__ == "__main__":
    main()
