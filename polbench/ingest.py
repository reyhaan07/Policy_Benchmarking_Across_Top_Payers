"""Fetch public policy documents: robots.txt check, per-host rate limit, content-hash versioning."""
import concurrent.futures as cf
import datetime as dt
import hashlib
import json
import time
import urllib.parse
import urllib.robotparser
from pathlib import Path

import requests
import yaml
from bs4 import BeautifulSoup

ROOT = Path(__file__).resolve().parent.parent
RAW = ROOT / "data" / "raw"
MANIFEST = ROOT / "data" / "manifest.json"
AGENT = "policy-benchmark-research/1.0"
HEADERS = {"User-Agent": f"Mozilla/5.0 (compatible; {AGENT})"}
DELAY = 2.0  # seconds between requests to one host
MCD = "https://downloads.cms.gov/medicare-coverage-database/downloads/exports/"
CMS_FILES = {"ncd": MCD + "ncd.zip", "lcd": MCD + "current_lcd.zip", "article": MCD + "current_article.zip"}


def load_config():
    return yaml.safe_load((ROOT / "config" / "sources.yaml").read_text())


def load_manifest():
    return json.loads(MANIFEST.read_text()) if MANIFEST.exists() else {}


def robots_for(host):
    """A missing robots.txt (404) allows everything; an unreadable one (5xx, network) blocks the host."""
    rp = urllib.robotparser.RobotFileParser()
    r = requests.get(f"https://{host}/robots.txt", headers=HEADERS, timeout=30)
    if r.status_code >= 500:
        rp.disallow_all = True
    elif r.status_code >= 400:
        rp.allow_all = True
    else:
        rp.parse(r.text.splitlines())
    return rp


def fingerprint(content, suffix):
    """Hash of the file, or of the visible text for HTML: page markup carries tokens that change on every request."""
    if suffix == ".html":
        soup = BeautifulSoup(content, "lxml")
        for tag in soup(["script", "style", "noscript"]):
            tag.decompose()
        content = " ".join(soup.get_text(" ").split()).encode()
    return hashlib.sha256(content).hexdigest()


def record_version(manifest, key, meta, content, suffix):
    """Append a version only when the content differs from the last one stored. Returns True if new.

    The log is in the repository but the documents are not, so a file that is logged but absent is written again.
    """
    digest = fingerprint(content, suffix)
    entry = manifest.setdefault(key, {**meta, "versions": []})
    entry.update(meta)
    today = dt.date.today().isoformat()
    entry["last_checked"] = today
    path = RAW / f"{key}__{digest[:12]}{suffix}"
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
    if entry["versions"] and entry["versions"][-1]["sha256"] == digest:
        return False
    entry["versions"].append({"sha256": digest, "fetched": today, "file": path.name, "bytes": len(content)})
    return True


def fetch_host(host, jobs):
    """Serial within a host so the delay holds; hosts run in parallel."""
    try:
        rp = robots_for(host)
    except requests.RequestException as e:
        return [(j, None, f"robots.txt unreadable: {e}") for j in jobs]
    out = []
    for j in jobs:
        if not rp.can_fetch(AGENT, j["url"]):
            out.append((j, None, "blocked by robots.txt"))
            continue
        try:
            r = requests.get(j["url"], headers=HEADERS, timeout=60)
            err = None if r.ok else f"HTTP {r.status_code}"
            if r.ok and j["format"] == "pdf" and not r.content.startswith(b"%PDF"):
                err = "expected a PDF"
            out.append((j, None if err else r.content, err))
        except requests.RequestException as e:
            out.append((j, None, str(e)))
        time.sleep(DELAY)
    return out


def run(only=None):
    cfg, manifest = load_config(), load_manifest()
    jobs = [{"key": f"{d['payer']}__{d['topic']}", **d} for d in cfg["documents"]]
    jobs += [{"key": f"cms__{k}", "payer": "cms", "topic": k, "format": "zip", "url": u} for k, u in CMS_FILES.items()]
    jobs += [{"key": f"history__{h['topic']}__{h['ncd']}v{h['version']}", "payer": "history", "topic": h["topic"], "format": "html",
              "url": h["url"]} for h in cfg.get("history", [])]
    if only:
        jobs = [j for j in jobs if only in j["key"]]
    hosts = {}
    for j in jobs:
        hosts.setdefault(urllib.parse.urlsplit(j["url"]).netloc, []).append(j)
    failures = []
    with cf.ThreadPoolExecutor(max_workers=len(hosts) or 1) as pool:
        for results in pool.map(lambda kv: fetch_host(*kv), hosts.items()):
            for j, content, err in results:
                if err:
                    failures.append((j["key"], err))
                    print(f"  FAILED {j['key']}: {err}")
                    continue
                meta = {k: j[k] for k in ("payer", "topic", "format", "url")}
                new = record_version(manifest, j["key"], meta, content, "." + j["format"])
                print(f"  {'new version' if new else 'unchanged  '} {j['key']}")
    MANIFEST.write_text(json.dumps(manifest, indent=1, sort_keys=True))
    return failures
