"""Runs on a computer in Israel, for chains whose price sites refuse servers abroad.

Every run: downloads the newest full price file of every branch of these chains
(Hatzi Hinam, Carrefour, Super-Pharm, and the laibcatalog chains: Victory, Machsanei HaShuk, H. Cohen), and uploads
one compact file per chain to the `local-data` branch of the repository. The hourly GitHub job
(fetch_prices.py) reads those files and merges them into the site.

Setup (Windows): see scripts/install_windows.ps1. Needs a GitHub token that can write
to this repository only, saved in the environment variable SAL_ZO_TOKEN.
"""
import base64, gzip, html, json, os, platform, re, sys, datetime as dt
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fetch_prices as fp

REPO = "eliabuchnik07-star/sal-zo"
BRANCH = "local-data"
PART = 40  # stores per uploaded file


# ---------- Hatzi Hinam ----------
def hazi_hinam():
    base = "https://shop.hazi-hinam.co.il/Prices"
    links = []
    for page in range(1, 60):
        h = fp.get(f"{base}?p={page}").decode("utf-8", "replace")
        found = [html.unescape(u) for u in re.findall(r'href="(https://[^"]+\.(?:gz|xml))"', h)]
        new = [u for u in found if u not in links]
        if not new:
            break
        links += new
        # stop once we have reached files older than 2 days
        dates = re.findall(r"-(\d{8})-\d{6}", " ".join(new))
        if dates and min(dates) < (dt.date.today() - dt.timedelta(days=2)).strftime("%Y%m%d"):
            break
    stores_files = sorted((u for u in links if "/Stores" in u), key=lambda u: re.findall(r"\d{8}", u)[-1])
    if not stores_files:
        raise RuntimeError("no stores file found on Hatzi Hinam site")
    stores = fp.parse_stores(fp.text(fp.get(stores_files[-1])), "hazihinam", "חצי חינם")
    latest = {}
    for u in links:
        name = u.rsplit("/", 1)[-1]
        if not name.startswith("PriceFull"):
            continue
        sid, stamp = fp.file_store_and_stamp(name)
        if sid in stores and (sid not in latest or stamp > latest[sid][0]):
            latest[sid] = (stamp, u)
    promo = fp.latest_files([u for u in links if u.rsplit("/", 1)[-1].startswith("PromoFull")], stores)
    print(f"hazi hinam: {len(stores)} stores, {len(latest)} price files, {len(promo)} promo files", file=sys.stderr)
    return [(stores[sid], fp.with_promos(fp.parse_items(fp.text(fp.get(u))), fp.get(promo[sid]) if sid in promo else None))
            for sid, (_, u) in latest.items()]


# ---------- Carrefour (and Yeinot Bitan) ----------
def carrefour():
    base = "https://prices.carrefour.co.il"
    h = fp.get(base + "/").decode("utf-8", "replace")
    path = re.search(r"const path = '(\d+)'", h).group(1)
    files = [f["name"] for f in json.loads(re.search(r"const files = (\[.*?\]);", h, re.S).group(1))]
    stores_files = sorted(f for f in files if f.startswith("Stores"))
    if not stores_files:
        raise RuntimeError("no stores file on Carrefour site")
    stores = fp.parse_stores(fp.text(fp.get(f"{base}/{path}/{stores_files[-1]}")), "carrefour", "קרפור")
    latest = {}
    for name in files:
        if not name.startswith("PriceFull"):
            continue
        sid, stamp = fp.file_store_and_stamp(name)
        if sid in stores and (sid not in latest or stamp > latest[sid][0]):
            latest[sid] = (stamp, name)
    promo = fp.latest_files([f for f in files if f.startswith("PromoFull")], stores)
    print(f"carrefour: {len(stores)} stores, {len(latest)} price files, {len(promo)} promo files", file=sys.stderr)
    get = lambda n: fp.get(f"{base}/{path}/{n}")
    return [(stores[sid], fp.with_promos(fp.parse_items(fp.text(get(n))), get(promo[sid]) if sid in promo else None))
            for sid, (_, n) in latest.items()]


# ---------- laibcatalog.co.il (Victory, Machsanei HaShuk, H. Cohen) ----------
def laib(chain_id, key, chain_name):
    """laibcatalog.co.il/<chain>/index.html reads a JSON list of files from /webapi/api/getfiles."""
    base = "https://laibcatalog.co.il/webapi/"
    files = json.loads(fp.get(f"{base}api/getfiles?edi={chain_id}").decode("utf-8-sig"))
    st = sorted((f for f in files if f["fileType"] == "stores"), key=lambda f: f["fileDate"])
    if not st:
        raise RuntimeError(f"{key}: no files published on laibcatalog right now")
    stores = fp.parse_stores(fp.text(fp.get(f"{base}{chain_id}/{st[-1]['fileName']}")), key, chain_name)
    latest = {}
    for f in files:
        sid = str(int(f["branchNumber"]))
        if f["fileType"] == "pricefull" and sid in stores and (sid not in latest or f["fileDate"] > latest[sid]["fileDate"]):
            latest[sid] = f
    promo = {}
    for f in files:
        sid = str(int(f["branchNumber"]))
        if f["fileType"] == "promofull" and sid in stores and (sid not in promo or f["fileDate"] > promo[sid]["fileDate"]):
            promo[sid] = f
    print(f"{key}: {len(stores)} stores, {len(latest)} price files, {len(promo)} promo files", file=sys.stderr)
    get = lambda f: fp.get(f"{base}{chain_id}/{f['fileName']}")
    return [(stores[sid], fp.with_promos(fp.parse_items(fp.text(get(f))), get(promo[sid]) if sid in promo else None))
            for sid, f in latest.items()]


# ---------- Super-Pharm (pharmacy chain; the site shows it in the separate "רשתות פארם" group) ----------
def super_pharm():
    """prices.super-pharm.co.il: a paged table of files (?Category-equals=<type>&page=N), links /Download/<file>."""
    base = "https://prices.super-pharm.co.il"
    # The site's bot protection answers servers with HTTP 492. Look like a normal browser: full browser headers,
    # and keep the cookies it sets on the first visit.
    import http.cookiejar, time, urllib.error
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
    hdr = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
                         "Chrome/131.0.0.0 Safari/537.36",
           "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
           "Accept-Language": "he-IL,he;q=0.9,en-US;q=0.8,en;q=0.7", "Referer": base + "/"}

    def sp_get(url, tries=4):
        for i in range(tries):
            try:
                with opener.open(urllib.request.Request(url, headers=hdr), timeout=120) as r:
                    return r.read()
            except urllib.error.HTTPError as e:
                if i == tries - 1:
                    body = e.read()[:300].decode("utf-8", "replace").replace("\n", " ")
                    raise RuntimeError(f"HTTP {e.code} from {url}: {body}")
            except Exception:
                if i == tries - 1:
                    raise
            time.sleep(3 * (i + 1))

    try:
        sp_get(base + "/")  # first visit: collect the site's cookies
    except Exception as e:
        print("super-pharm first visit:", e, file=sys.stderr)

    def files(cat, max_pages=80):
        out = []
        for page in range(1, max_pages + 1):
            h = sp_get(f"{base}/?Category-equals={cat}&page={page}").decode("utf-8", "replace")
            new = [html.unescape(u) for u in re.findall(r'href="(/Download/[^"]+)"', h)]
            new = [u for u in new if u not in out]
            if not new:
                break
            out += new
            dates = re.findall(r"-(\d{8})-\d{6}", " ".join(new))
            if dates and min(dates) < (dt.date.today() - dt.timedelta(days=2)).strftime("%Y%m%d"):
                break
        return out

    def download(u):
        data = sp_get(base + u)
        if data[:1] == b"{":  # some versions answer with a JSON pointer to the real file
            data = sp_get(json.loads(data)["href"])
        return data

    name = lambda u: u.split("/Download/", 1)[1].split("?", 1)[0]
    st = sorted(files("Stores", 3), key=lambda u: re.findall(r"\d{8}-\d{6}", name(u))[-1])
    if not st:
        raise RuntimeError("no stores file on Super-Pharm site")
    stores = fp.parse_stores(fp.text(download(st[-1])), "superpharm", "סופר-פארם")
    latest = {}
    for u in files("PriceFull"):
        sid, stamp = fp.file_store_and_stamp(name(u))
        if sid in stores and (sid not in latest or stamp > latest[sid][0]):
            latest[sid] = (stamp, u)
    promo = fp.latest_files(files("PromoFull"), stores, key=lambda u: fp.file_store_and_stamp(name(u)))
    print(f"super-pharm: {len(stores)} stores, {len(latest)} price files, {len(promo)} promo files", file=sys.stderr)
    out = []
    for sid, (_, u) in latest.items():
        try:
            out.append((stores[sid], fp.with_promos(fp.parse_items(fp.text(download(u))),
                                                    download(promo[sid]) if sid in promo else None)))
        except Exception as e:
            print("failed super-pharm", sid, e, file=sys.stderr)
    return out


CHAINS = {"hazihinam": hazi_hinam, "carrefour": carrefour,
          "victory": lambda: laib("7290696200003", "victory", "ויקטורי"),
          "mahsaneihashuk": lambda: laib("7290661400001", "mahsaneihashuk", "מחסני השוק"),
          "hcohen": lambda: laib("7290455000004", "hcohen", "ח. כהן"),
          "superpharm": super_pharm}  # last: the biggest and slowest, must not hold up the supermarkets


COUNTS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "store_counts.json")


def load_counts():
    """How many stores each chain had in the last upload from this computer."""
    try:
        with open(COUNTS) as f:
            return json.load(f)
    except Exception:
        return {}


def save_counts(counts):
    try:
        with open(COUNTS, "w") as f:
            json.dump(counts, f)
    except Exception as e:
        print("could not save store counts:", e, file=sys.stderr)


def upload(path, data, token):
    api = f"https://api.github.com/repos/{REPO}/contents/{path}"
    hdr = {"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json", **fp.UA}
    sha = None
    try:
        with urllib.request.urlopen(urllib.request.Request(api + f"?ref={BRANCH}", headers=hdr)) as r:
            sha = json.load(r)["sha"]
    except Exception:
        pass
    body = {"message": f"local data {path}", "branch": BRANCH, "content": base64.b64encode(data).decode()}
    if sha:
        body["sha"] = sha
    req = urllib.request.Request(api, json.dumps(body).encode(), headers=hdr, method="PUT")
    urllib.request.urlopen(req, timeout=300).read()


class _Tee:
    """Keeps a copy of everything printed to stderr, so the run log can be uploaded for checking."""
    def __init__(self, inner):
        self.inner, self.lines = inner, []

    def write(self, s):
        self.lines.append(s)
        return self.inner.write(s)

    def flush(self):
        self.inner.flush()


def upload_log(token, text):
    """Uploads this computer's run log to the local-data branch (logs/<computer>.txt), so it can be checked remotely."""
    host = re.sub(r"[^A-Za-z0-9_.-]", "_", platform.node() or "unknown")
    try:
        upload(f"logs/{host}.txt", text.encode(), token)
    except Exception as e:
        print("could not upload log:", e, file=sys.stderr)


def main():
    token = os.environ.get("SAL_ZO_TOKEN")
    if not token:
        sys.exit("missing SAL_ZO_TOKEN")
    tee = sys.stderr = _Tee(sys.stderr)
    started = dt.datetime.now().isoformat(timespec="minutes")
    upload_log(token, f"run started {started}, still running\n")
    counts = load_counts()
    for key, fetch in CHAINS.items():
        try:
            rows = fetch()
        except Exception as e:
            print("failed", key, e, file=sys.stderr)
            continue
        # Right after midnight some chain sites list only the few files of the new day. Uploading then would
        # replace a full chain with a handful of branches, so keep the previous upload when a run finds far fewer.
        before = counts.get(key, 0)
        if len(rows) < before / 2:
            print(f"skipped {key}: only {len(rows)} stores now, {before} last time; keeping the previous upload",
                  file=sys.stderr)
            counts[key] = int(before * 0.9)  # a chain that really shrank is accepted after a few runs
            save_counts(counts)
            continue
        counts[key] = len(rows)
        save_counts(counts)
        # shared product table + per-store prices, split into parts of PART stores (keeps each upload small)
        products, srows = {}, []
        for st, items in rows:
            r = []
            for c, v in items.items():
                products.setdefault(c, list(v[1:4]))
                r.append([c, v[0], v[4]] + ([list(v[5])] if len(v) > 5 else []))
            srows.append([st, r])
        parts = [srows[i:i + PART] for i in range(0, len(srows), PART)] or [[]]
        fetched = dt.datetime.now().isoformat(timespec="minutes")
        for n, chunk in enumerate(parts):
            used = {x[0] for _, r in chunk for x in r}
            payload = {"v": 2, "fetched": fetched, "part": n, "parts": len(parts),
                       "products": {c: products[c] for c in used}, "rows": chunk}
            name = f"{key}.json.gz" if n == 0 else f"{key}.{n}.json.gz"
            try:  # one failed upload must not stop the other chains
                upload(name, gzip.compress(json.dumps(payload, ensure_ascii=False).encode()), token)
            except Exception as e:
                try:
                    upload(name, gzip.compress(json.dumps(payload, ensure_ascii=False).encode()), token)
                except Exception as e:
                    print("upload failed", name, e, file=sys.stderr)
        print("uploaded", key, len(rows), "stores", file=sys.stderr)
    # ask GitHub to rebuild the site now (GitHub's own hourly timer is unreliable)
    try:
        req = urllib.request.Request(f"https://api.github.com/repos/{REPO}/dispatches",
                                     json.dumps({"event_type": "local-prices"}).encode(), method="POST",
                                     headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json", **fp.UA})
        urllib.request.urlopen(req, timeout=60).read()
        print("asked GitHub to update the site", file=sys.stderr)
    except Exception as e:
        print("could not trigger site update:", e, file=sys.stderr)
    upload_log(token, f"run started {started}, finished {dt.datetime.now().isoformat(timespec='minutes')}\n" + "".join(tee.lines))


if __name__ == "__main__":
    main()
