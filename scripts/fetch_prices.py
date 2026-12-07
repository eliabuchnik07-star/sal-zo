"""Download supermarket price files (Israeli price transparency law) and build the site's data.

Run: python3 scripts/fetch_prices.py
Writes site/data/index.json (cities list) and site/data/city/<n>.json (all products and
branch prices for one city). Supported chains: Shufersal. Others are added as new fetchers.
"""
import gzip, json, os, re, sys, time, html, datetime as dt
import urllib.request, urllib.parse, http.cookiejar
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
try:  # the computer in Israel downloads only this file and local_fetch.py, and needs neither
    import categorize, quality
except ImportError:
    categorize = quality = None
try:
    import kinds
except ImportError:
    kinds = None

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, "site", "data")
UA = {"User-Agent": "Mozilla/5.0 (basket-compare)"}

# Israeli CBS locality codes used in the chains' store files.
CITY = {
    "5000": "תל אביב-יפו", "3000": "ירושלים", "4000": "חיפה", "9000": "באר שבע", "8300": "ראשון לציון",
    "7900": "פתח תקווה", "70": "אשדוד", "7400": "נתניה", "6100": "בני ברק", "6600": "חולון",
    "8400": "רחובות", "6400": "הרצליה", "8600": "רמת גן", "6200": "בת ים", "8700": "רעננה",
    "6900": "כפר סבא", "7100": "אשקלון", "6500": "חדרה", "2610": "בית שמש", "1200": "מודיעין-מכבים-רעות",
    "2630": "קרית גת", "2640": "ראש העין", "7000": "לוד", "8500": "רמלה", "2600": "אילת",
    "9700": "הוד השרון", "6300": "גבעתיים", "2530": "באר יעקב", "1304": "שוהם", "2650": "רמת השרון",
    "1247": "חריש", "7700": "עפולה", "7800": "פרדס חנה-כרכור", "6800": "קרית אתא", "1139": "כרמיאל",
    "8200": "קרית מוצקין", "9100": "נהריה", "8000": "צפת", "9400": "יהוד-מונוסון", "2660": "יבנה",
    "2800": "קרית שמונה", "1263": "כפר ורדים",
    "3616": "מעלה אדומים", "1015": "מבשרת ציון", "6700": "טבריה", "2500": "נשר", "9300": "זכרון יעקב",
    "195": "קדימה-צורן", "246": "נתיבות", "3570": "אריאל", "31": "אופקים", "1031": "שדרות", "2400": "אור יהודה",
    "240": "יקנעם עילית", "28": "מזכרת בתיה", "666": "עומר", "1063": "מעלות-תרשיחא", "4100": "קצרין",
    "1161": "רהט", "2034": "חצור הגלילית", "831": "ירוחם", "168": "כפר יונה", "2300": "קרית טבעון",
    "1309": "אלעד", "3797": "מודיעין עילית", "922": "רכסים", "2550": "גדרה", "2200": "דימונה",
    "874": "מגדל העמק", "3780": "ביתר עילית", "1020": "אור עקיבא", "2620": "קרית אונו", "1167": "קיסריה",
    "9500": "קרית ביאליק", "2100": "טירת כרמל", "9600": "קרית ים", "1061": "נוף הגליל", "681": "גבעת שמואל",
    "182": "אבן יהודה", "7200": "נס ציונה", "9800": "בנימינה-גבעת עדה", "2560": "ערד", "7600": "עכו",
    "154": "תל מונד", "166": "גן יבנה", "469": "קרית עקרון", "1268": "מיתר", "171": "פרדסיה",
    "1137": "קרית יערים", "565": "אזור", "26": "ראש פינה", "1113": "צור הדסה",
}

MAIN_CITIES = dict(CITY)  # guess_city looks for these names only (short village names would match by mistake)
UNKNOWN = {}  # city codes we have no name for (printed for maintenance)

# Codes missing above are looked up in the CBS list of all localities (data.gov.il), so no branch is dropped only
# because its town is not in CITY. If that site cannot be reached, these codes (each read from a branch whose name
# says the town, 2026-12-07) still work.
CBS_URL = "https://data.gov.il/api/3/action/datastore_search?resource_id=5c78e9fa-c2e2-4771-93ff-7f400a12f7ba&limit=5000"
CITY_FALLBACK = {
    "47": "כפר תבור", "9200": "בית שאן", "99": "מצפה רמון", "2720": "טירה", "8800": "שפרעם", "7500": "סח'נין",
    "502": "ירכא", "386": "דרורים", "194": "משמר השרון", "1165": "שילת", "2730": "טייבה", "654": "כפר קרע",
    "139": "עין שמר", "1271": "להבים", "1319": "בת חפר", "587": "סביון", "1050": "בית חשמונאי", "276": "צור משה",
    "316": "כפר נטר", "1306": "צור יגאל", "155": "באר טוביה", "2006": "כנות",
}
_CBS = None


def _clean_city(name):
    return " ".join(name.replace("קריית", "קרית").split()).replace(" - ", "-").replace(" -", "-").replace("- ", "-")


def cbs_city(code):
    """CBS locality code -> name, for codes that are not in CITY. Adds it to CITY so the branch is kept."""
    global _CBS
    if _CBS is None:
        _CBS = {}
        try:
            with urllib.request.urlopen(urllib.request.Request(CBS_URL, headers=UA), timeout=40) as resp:
                recs = json.loads(resp.read())["result"]["records"]
            for r in recs:
                k = next((k for k in r if "סמל" in k), None)
                n = next((k for k in r if k.startswith("שם_ישוב") and "לועזי" not in k), None)
                if k and n and str(r[k]).strip().isdigit() and str(r[n]).strip():
                    _CBS[str(int(r[k]))] = _clean_city(str(r[n]))
            print(f"CBS locality list: {len(_CBS)} names", file=sys.stderr)
        except Exception as e:
            print("CBS locality list not available:", e, file=sys.stderr)
    name = _CBS.get(code) or CITY_FALLBACK.get(code)
    if name:
        CITY[code] = name
    return name

# Online stores (StoreType 2 in the store files). They get a delivery fee added to the basket total.
ONLINE_RE = re.compile(r"אונליין|און ?-? ?ליין|ONLINE|אינטרנט|ליקוט|משלוחים", re.I)
DELIVERY_FEE = 35.9  # most chains charge 35.90 for a supermarket delivery (TheMarker, July 2026; Victory, Hazi Hinam terms)
# online stores that deliver to most of the country: shown in every city
NATIONAL_ONLINE = {"shufersal-413", "ramilevi-39"}

# Online stores that publish one price file but deliver to many cities (checked on the chains' own sites, 2026-11-27).
# A list = the cities in the chain's published delivery areas. "chain" = every city where the chain has a branch
# (used when the chain does not publish its delivery areas).
_CARREFOUR_AREAS = [  # carrefour.co.il /v2/retailers/1540/branches: delivery areas of its 13 online branches
    "חולון", "בת ים", "ראשון לציון", "נס ציונה", "קרית אונו", "אור יהודה", "יהוד-מונוסון",
    "אור עקיבא", "זכרון יעקב", "חדרה", "חריש", "פרדס חנה-כרכור", "בנימינה-גבעת עדה", "נתניה", "אילת",
    "אשקלון", "נתיבות", "אופקים", "שדרות", "קרית גת", "אשדוד", "באר שבע", "עומר", "בית שמש",
    "רמת גן", "גבעתיים", "בני ברק", "תל אביב-יפו", "יקנעם עילית", "קרית טבעון", "קרית אתא", "קרית ביאליק",
    "קרית מוצקין", "קרית ים", "חיפה", "טירת כרמל", "רמת השרון", "ירושלים", "מבשרת ציון",
    "הוד השרון", "כפר סבא", "רעננה", "הרצליה", "כפר יונה", "תל מונד", "פתח תקווה", "ראש העין",
    "עפולה", "נוף הגליל", "מגדל העמק", "טבריה",
    "רמלה", "לוד", "מודיעין-מכבים-רעות", "רחובות", "יבנה", "קרית עקרון", "גדרה", "שוהם"]
ONLINE_COVER = {
    "carrefour-471": _CARREFOUR_AREAS,
    "carrefour-472": [c for c in _CARREFOUR_AREAS if c not in ("באר שבע", "עומר")],  # ybitan.co.il, retailer 1131
    "carrefour-473": [c for c in _CARREFOUR_AREAS if c not in ("באר שבע", "עומר", "בית שמש")],  # quik.co.il, 1541
    # shop.hazi-hinam.co.il delivery policy page: list of delivery towns, minimum order 500
    "hazihinam-103": ["אור יהודה", "אריאל", "אשדוד", "באר יעקב", "בני ברק", "בת ים", "גבעת שמואל", "גבעתיים",
                      "גדרה", "גן יבנה", "הוד השרון", "הרצליה", "חולון", "יבנה", "יהוד-מונוסון", "כפר סבא", "לוד",
                      "מודיעין-מכבים-רעות", "מזכרת בתיה", "נס ציונה", "נתניה", "פתח תקווה", "קרית אונו",
                      "קרית עקרון", "ראש העין", "ראשון לציון", "רחובות", "רמלה", "רמת גן", "רמת השרון", "רעננה",
                      "תל אביב-יפו"],
    "victory-97": "chain",  # victoryonline.co.il: areas only in its sign-up form; minimum order 250
    "mahsaneihashuk-97": "chain",
}
# online stores whose names don't say so, and brands that publish under another chain's files
ONLINE_IDS = {"carrefour-472", "carrefour-473", "keshet-314"}
ONLINE_CHAIN = {"carrefour-472": "יינות ביתן", "carrefour-473": "קוויק"}
ONLINE_FEE = {"keshet-314": 14.9}  # Keshet's store on Wolt: Wolt fee estimate, like Wolt Market


def is_online(store_type, name, sid=""):
    return sid in ONLINE_IDS or (store_type.strip() == "2" and bool(ONLINE_RE.search(name)))


def get(url, tries=4):
    for i in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=120) as r:
                return r.read()
        except Exception:
            if i == tries - 1:
                raise
            time.sleep(3 * (i + 1))


def text(data):
    if data[:2] == b"PK":  # some files are zip archives despite the .gz name
        import io, zipfile
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            data = z.read(z.namelist()[0])
    try:
        data = gzip.decompress(data)
    except OSError:
        pass
    for enc in ("utf-8-sig", "utf-16"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            pass
    return data.decode("utf-8", "replace")


def parse_items(xml):
    items = {}
    for it in ET.fromstring(xml).iter("Item"):
        code = (it.findtext("ItemCode") or "").strip().lstrip("0")
        try:
            price = round(float(it.findtext("ItemPrice") or 0), 2)
        except ValueError:
            continue
        if not code or price <= 0:
            continue
        q, u = (it.findtext("Quantity") or "").strip(), (it.findtext("UnitQty") or "").strip()
        items[code] = (
            price,
            (it.findtext("ItemName") or "").strip(),
            (it.findtext("ManufactureName") or it.findtext("ManufacturerName") or "").strip(),
            fmt_unit(q, u),
            (it.findtext("LastSaleDateTime") or "").strip()[:10],
        )
    return items


def _num(x):
    try:
        return float((x or "").strip())
    except ValueError:
        return None


def parse_promos(xml):
    """PromoFull file -> {item code: (min qty, total price)}: today's promotions open to every customer.
    Skips club-only deals, coupons, and deals that need a minimum purchase amount."""
    today = dt.date.today().isoformat()
    out = {}
    for p in ET.fromstring(xml).iter():
        if p.tag.lower() != "promotion":
            continue
        f = {}
        for c in p.iter():
            t = c.tag.lower()
            if t not in f and (c.text or "").strip():
                f[t] = c.text.strip()
        club = f.get("clubid", "")
        if club and not club.startswith("0"):
            continue
        start = (f.get("promotionstartdate") or f.get("promotionstartdatetime") or "")[:10]
        end = (f.get("promotionenddate") or f.get("promotionenddatetime") or "")[:10]
        if (start and start > today) or (end and end < today) or f.get("additionaliscoupon") == "1":
            continue
        if (_num(f.get("minpurchaseamnt") or f.get("minpurchaseamount")) or 0) > 0:
            continue
        total, qty = _num(f.get("discountedprice")), _num(f.get("minqty")) or 1
        if not total or total <= 0 or qty < 1 or qty > 20:
            continue
        for c in p.iter():
            if c.tag.lower() == "itemcode" and (c.text or "").strip().lstrip("0"):
                code = c.text.strip().lstrip("0")
                if code not in out or total / qty < out[code][1] / out[code][0]:
                    out[code] = (int(qty), round(total, 2))
    return out


def with_promos(items, promo_data):
    """Attach a promotion to each item it makes cheaper: items[code] gets a 6th field (qty, total)."""
    if not promo_data:
        return items
    try:
        promos = parse_promos(text(promo_data))
    except Exception as e:
        print("bad promo file", e, file=sys.stderr)
        return items
    for c, (q, t) in promos.items():
        v = items.get(c)
        if v and t / q < v[0] - 0.005:
            items[c] = tuple(v[:5]) + ((q, t),)
    return items


def latest_files(names, stores, key=lambda f: file_store_and_stamp(f.rsplit("/", 1)[-1]), fresh=None):
    """newest file per store: {store id: name}"""
    best = {}
    for f in names:
        try:
            sid, stamp = key(f)
        except (IndexError, ValueError, AttributeError):
            continue
        if sid in stores and (fresh is None or stamp[:8] >= fresh) and (sid not in best or stamp > best[sid][0]):
            best[sid] = (stamp, f)
    return {sid: f for sid, (_, f) in best.items()}


def fmt_unit(qty, unit):
    try:
        q = float(qty)
        q = int(q) if q == int(q) else q
    except ValueError:
        return unit
    if unit in ("יחידה", "יח'", "לא ידוע") and q in (0, 1):
        return ""
    return f"{q} {unit}".strip() if q else unit


# ---------- Shufersal ----------
SHUF = "https://prices.shufersal.co.il/FileObject/UpdateCategory?catID={cat}&storeId=0&page={page}"


def shufersal_links(cat, pattern):
    links, page = [], 1
    while page < 300:
        h = get(SHUF.format(cat=cat, page=page)).decode("utf-8", "replace")
        found = [html.unescape(u) for u in re.findall(r'href="(https://pricesprodpublic[^"]+)"', h) if pattern in u]
        if not found:
            break
        links += found
        page += 1
    return links


def shufersal():
    root = ET.fromstring(text(get(shufersal_links(5, "Stores")[0])))
    stores = {}
    for sub in root.iter("SubChain"):
        subname = (sub.findtext("SubChainName") or "").strip()
        chain = "BE" if "BE" in subname.upper() else "שופרסל"  # BE is Shufersal's pharmacy chain
        for s in sub.iter("Store"):
            city = (s.findtext("City") or "").strip()
            sid = str(int(s.findtext("StoreID")))
            name = (s.findtext("StoreName") or "").strip()
            online = is_online(s.findtext("StoreType") or "", name, "shufersal-" + sid)
            if online and "shufersal-" + sid in NATIONAL_ONLINE:
                city = next(iter(CITY))
            if city not in CITY:
                city = resolve_city(city, name, s.findtext("Address") or "")
            if city not in CITY:
                UNKNOWN.setdefault(city, (s.findtext("StoreName") or "") + " / שופרסל")
                continue
            stores[sid] = {"id": "shufersal-" + sid, "chain": chain, "sub": subname, "name": name,
                           "address": (s.findtext("Address") or "").strip(), "city": CITY[city]}
            if online:
                stores[sid]["online"] = DELIVERY_FEE
    # newest PriceFull file per store
    latest = {}
    for u in shufersal_links(2, "PriceFull"):
        m = re.search(r"PriceFull\d+-\d+-(\d+)-(\d+)", u)
        sid, stamp = str(int(m.group(1))), m.group(2)
        if sid in stores and (sid not in latest or stamp > latest[sid][0]):
            latest[sid] = (stamp, u)
    promo = latest_files(shufersal_links(4, "PromoFull"), stores,
                         key=lambda u: (lambda m: (str(int(m.group(1))), m.group(2)))(re.search(r"PromoFull\d+-\d+-(\d+)-(\d+)", u)))
    print(f"shufersal: {len(stores)} stores in known cities, {len(latest)} price files, {len(promo)} promo files", file=sys.stderr)

    def one(sid):
        try:
            items = parse_items(text(get(latest[sid][1])))
            return sid, with_promos(items, get(promo[sid]) if sid in promo else None)
        except Exception as e:
            print("failed store", sid, e, file=sys.stderr)
            return sid, None

    with ThreadPoolExecutor(8) as ex:
        return [(stores[sid], items) for sid, items in ex.map(one, latest) if items]



# ---------- Cerberus portal (url.publishedprices.co.il): many chains, public usernames, no password ----------
CERB = "https://url.publishedprices.co.il"
CERB_CHAINS = {"RamiLevi": "רמי לוי", "yohananof": "יוחננוף", "TivTaam": "טיב טעם",
               "doralon": "דור אלון", "freshmarket": "פרשמרקט", "Stop_Market": "סטופ מרקט", "SalachD": "סאלח דבאח",
               "osherad": "אושר עד", "politzer": "פוליצר", "Keshet": "קשת טעמים",
               "Paz_bo": "יילו", "yuda_ho": "סופר יודה"}


# chains whose portal account has a password or a sub-folder (all published on the gov.il list)
CERB_LOGIN = {"Paz_bo": ("paz468", ""), "yuda_ho": ("Yud@147", "/Yuda")}


def cerberus_session(user):
    password, folder = CERB_LOGIN.get(user, ("", ""))
    op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
    op.addheaders = list(UA.items())
    csrf = lambda h: re.search(r'name="csrftoken" content="([^"]+)"', h).group(1)
    h = op.open(CERB + "/login", timeout=60).read().decode()
    op.open(CERB + "/login/user", urllib.parse.urlencode(
        {"r": "", "username": user, "password": password, "csrftoken": csrf(h)}).encode(), timeout=60).read()
    token = csrf(op.open(CERB + "/file", timeout=60).read().decode())

    def listing(search):
        body = urllib.parse.urlencode({"iDisplayLength": 100000, "sSearch": search, "csrftoken": token, "cd": folder or "/"}).encode()
        return [x["fname"] for x in json.load(op.open(CERB + "/file/json/dir", body, timeout=120))["aaData"]
                if x.get("type", "file") == "file"]  # skip sub-folders

    def download(fname):
        for i in range(4):
            try:
                return op.open(CERB + "/file/d/" + urllib.parse.quote(folder.strip("/") + "/" + fname if folder else fname), timeout=180).read()
            except Exception:
                if i == 3:
                    raise
                time.sleep(3 * (i + 1))
    return listing, download


def file_store_and_stamp(fname):
    """PriceFull<chain>-<store>-<yyyymmddhhmm>  or  PriceFull<chain>-<sub>-<store>-<yyyymmdd>-<hhmmss>"""
    nums = re.findall(r"\d+", fname.split(".")[0])
    if len(nums) >= 5:
        return str(int(nums[2])), nums[3] + nums[4][:4]
    return str(int(nums[1])), nums[2][:12]


ALIASES = {'ת"א': "5000", "תל אביב": "5000", 'ב"ש': "9000", 'ראשל"צ': "8300", 'פ"ת': "7900", 'כ"ס': "6900",
           "מודיעין": "1200", "קריית": None, "טלזסטון": "1137", "אגמים": "7100"}

# Chains that publish their branches inside another chain's files. Super Sapir's company (ראי מרקט) also
# publishes the Neto Hisachon (נטו חיסכון) branches; their store names say "נטו". Wolt/warehouse rows stay as they are.
CHAIN_BY_NAME = {"supersapir": [(re.compile(r"נטו"), "נטו חיסכון")]}
NOT_A_BRANCH = re.compile(r"^\s*(וולט|מחסן)")


def resolve_city(city, name, address):
    """City field -> a code in CITY: a known code, a code from the CBS list, or a town found in the store's texts."""
    if city.isdigit() and int(city) > 0:
        city = str(int(city))
        if city in CITY or cbs_city(city):
            return city
    return guess_city(city + " " + name + " " + address)  # City=0, or a town name instead of a code


def guess_city(text_):
    """Some chains publish City=0. Find a known city name inside the store name or address."""
    t = " " + text_.replace("קריית", "קרית").replace("-", " ").replace("*", " ") + " "
    best = None
    for code, name in MAIN_CITIES.items():
        for variant in {name, name.split("-")[0]}:
            if f" {variant} " in t or f" {variant}," in t or t.rstrip().endswith(" " + variant):
                if best is None or len(variant) > len(CITY[best]):
                    best = code
    if best:
        return best
    for a, code in ALIASES.items():
        if code and a in t:
            return code
    return ""


def parse_stores(xml, chain_key, chain_name):
    stores = {}
    root = ET.fromstring(xml)
    for s in root.iter():
        if s.tag.lower() != "store":
            continue
        g = lambda t: next((c.text or "" for c in s if c.tag.lower() == t.lower()), "").strip()
        city = g("City")
        sid = str(int(g("StoreID") or 0))
        online = is_online(g("StoreType"), g("StoreName"), f"{chain_key}-{sid}")
        if online and (f"{chain_key}-{sid}" in NATIONAL_ONLINE or f"{chain_key}-{sid}" in ONLINE_COVER):
            city = next(iter(CITY))  # placeholder: main() places it in every city it delivers to
        if city not in CITY:
            city = resolve_city(city, g("StoreName"), g("Address"))
        if city not in CITY:
            UNKNOWN.setdefault(city, g("StoreName") + " / " + chain_name)
            continue
        stores[sid] = {"id": f"{chain_key}-{sid}", "chain": ONLINE_CHAIN.get(f"{chain_key}-{sid}", chain_name), "sub": "", "name": g("StoreName"),
                       "address": g("Address"), "city": CITY[city]}
        for rx, other in CHAIN_BY_NAME.get(chain_key, []):
            if rx.search(g("StoreName")) and not NOT_A_BRANCH.match(g("StoreName")):
                stores[sid]["chain"] = other
        if online:
            stores[sid]["online"] = ONLINE_FEE.get(f"{chain_key}-{sid}", DELIVERY_FEE)
    return stores


def cerberus(user, chain_name):
    listing, download = cerberus_session(user)
    st = sorted(listing("Stores"))
    if not st:
        return []
    stores = parse_stores(text(download(st[-1])), user.lower(), chain_name)
    fresh = (dt.date.today() - dt.timedelta(days=3)).strftime("%Y%m%d")
    latest = {}
    for f in listing("PriceFull"):
        try:
            sid, stamp = file_store_and_stamp(f)
        except (IndexError, ValueError):
            continue
        if sid in stores and stamp[:8] >= fresh and (sid not in latest or stamp > latest[sid][0]):
            latest[sid] = (stamp, f)
    promo = latest_files(listing("PromoFull"), stores, fresh=fresh)
    print(f"{user}: {len(stores)} stores in known cities, {len(latest)} fresh price files, {len(promo)} promo files", file=sys.stderr)

    def one(item):
        sid, (_, f) = item
        try:
            items = parse_items(text(download(f)))
            return stores[sid], with_promos(items, download(promo[sid]) if sid in promo else None)
        except Exception as e:
            print("failed", user, sid, e, file=sys.stderr)
    # one at a time: the portal resets connections when hit in parallel
    return [r for r in map(one, latest.items()) if r]


def make_cerberus(user, name):
    f = lambda: cerberus(user, name)
    f.__name__ = user
    return f


# ---------- binaprojects.com portals (King Store, Maayan 2000, Zol Vebegadol, ...) ----------
BINA_CHAINS = {"kingstore": "קינג סטור", "maayan2000": "מעיין 2000", "zolvebegadol": "זול ובגדול",
               "shefabirkathashem": "שפע ברכת השם", "supersapir": "סופר ספיר", "shuk-hayir": "שוק העיר",
               "superbareket": "סופר ברקת", "citymarketkiryatgat": "סיטי מרקט", "ktshivuk": "משנת יוסף",
               "goodpharm": "גוד פארם"}


def bina(sub, chain_name):
    base = f"https://{sub}.binaprojects.com"

    def listing(ftype):
        req = urllib.request.Request(base + "/MainIO_Hok.aspx", urllib.parse.urlencode(
            {"WStore": "", "WDate": "", "WFileType": ftype}).encode(), headers=UA)
        return [x["FileNm"] for x in json.load(urllib.request.urlopen(req, timeout=120))]

    def download(fname):
        req = urllib.request.Request(base + "/Download.aspx?FileNm=" + urllib.parse.quote(fname), b"", headers=UA)
        url = json.load(urllib.request.urlopen(req, timeout=60))[0]["SPath"]
        return get(url)

    st = sorted(listing(1), key=lambda f: re.findall(r"\d{8}-\d+", f)[-1])
    stores = parse_stores(text(download(st[-1])), sub, chain_name)
    fresh = (dt.date.today() - dt.timedelta(days=3)).strftime("%Y%m%d")
    latest = {}
    for f in listing(4):
        try:
            sid, stamp = file_store_and_stamp(f)
        except (IndexError, ValueError):
            continue
        if sid in stores and stamp[:8] >= fresh and (sid not in latest or stamp > latest[sid][0]):
            latest[sid] = (stamp, f)
    promo = latest_files(listing(5), stores, fresh=fresh)
    print(f"{sub}: {len(stores)} stores in known cities, {len(latest)} fresh price files, {len(promo)} promo files", file=sys.stderr)
    out = []
    for sid, (_, f) in latest.items():
        try:
            items = parse_items(text(download(f)))
            out.append((stores[sid], with_promos(items, download(promo[sid]) if sid in promo else None)))
        except Exception as e:
            print("failed", sub, sid, e, file=sys.stderr)
    return out


def make_bina(sub, name):
    f = lambda: bina(sub, name)
    f.__name__ = sub
    return f


# ---------- Wolt Market: one HTML page of files per day ----------
WOLT = "https://wm-gateway.wolt.com/isr-prices/public/v1/"
WOLT_FEE = 14.9  # estimate: Wolt's delivery fee depends on distance and order size


def wolt():
    links = []
    for d in (dt.date.today(), dt.date.today() - dt.timedelta(days=1)):
        h = get(f"{WOLT}{d.isoformat()}.html").decode("utf-8", "replace")
        links += re.findall(r'href="(download/[^"]+)"', h)
    st = sorted((u for u in links if "/Stores" in u), key=lambda u: re.findall(r"\d{8}-\d+", u)[-1])
    stores = parse_stores(text(get(WOLT + st[-1])), "wolt", "וולט מרקט")
    for s_ in stores.values():  # Wolt Market only delivers
        s_["online"] = WOLT_FEE
    latest = {}
    for u in links:
        if "/PriceFull" not in u:
            continue
        sid, stamp = file_store_and_stamp(u.rsplit("/", 1)[-1])
        if sid in stores and (sid not in latest or stamp > latest[sid][0]):
            latest[sid] = (stamp, u)
    promo = latest_files([u for u in links if "/PromoFull" in u], stores)
    print(f"wolt: {len(stores)} stores in known cities, {len(latest)} price files, {len(promo)} promo files", file=sys.stderr)

    def one(sid):
        try:
            items = parse_items(text(get(WOLT + latest[sid][1])))
            return stores[sid], with_promos(items, get(WOLT + promo[sid]) if sid in promo else None)
        except Exception as e:
            print("failed wolt", sid, e, file=sys.stderr)
            return stores[sid], {}
    with ThreadPoolExecutor(8) as ex:
        return [r for r in ex.map(one, latest) if r[1]]


# ---------- chains fetched on a computer in Israel (scripts/local_fetch.py) ----------
LOCAL_CHAINS = {"hazihinam": "חצי חינם", "carrefour": "קרפור", "victory": "ויקטורי", "mahsaneihashuk": "מחסני השוק",
                "hcohen": "ח. כהן", "superpharm": "סופר-פארם"}

# pharmacy chains: the site ranks them in their own group ("רשתות פארם"), never against supermarkets
PHARM_CHAINS = {"סופר-פארם", "גוד פארם", "BE"}
LOCAL_URL = "https://raw.githubusercontent.com/eliabuchnik07-star/sal-zo/local-data/{}.json.gz"


def local(key):
    payload = json.loads(text(get(LOCAL_URL.format(key))))
    age = dt.datetime.now() - dt.datetime.fromisoformat(payload["fetched"])
    print(f"{key}: local data from {payload['fetched']} ({payload.get('parts', 1)} parts)", file=sys.stderr)
    if age > dt.timedelta(hours=36):
        print(f"{key}: local data too old, skipped", file=sys.stderr)
        return []
    if payload.get("v") != 2:  # old format: full item tuples per store
        return [(s, {c: tuple(v) for c, v in items.items()}) for s, items in payload["rows"]]
    out = []
    for n in range(payload["parts"]):
        try:
            p = payload if n == 0 else json.loads(text(get(LOCAL_URL.format(f"{key}.{n}"))))
        except Exception as e:  # a part that has not been uploaded (yet): keep the others
            print(f"{key}: part {n} missing ({e}), skipped", file=sys.stderr)
            continue
        if p["fetched"] != payload["fetched"]:
            print(f"{key}: part {n} is from another run, skipped", file=sys.stderr)
            continue
        prods = p["products"]
        out += [(s, {c: (x[1], *prods[c], x[2]) + ((tuple(x[3]),) if len(x) > 3 else ()) for x in r for c in [x[0]]})
                for s, r in p["rows"]]
    return out


def make_local(key):
    f = lambda: local(key)
    f.__name__ = "local-" + key
    return f


FETCHERS = [shufersal, wolt] + [make_cerberus(u, n) for u, n in CERB_CHAINS.items()] + [make_bina(u, n) for u, n in BINA_CHAINS.items()] + [make_local(k) for k in LOCAL_CHAINS]


def write_city(n, city, rows, today, cats=None, report=None):
    """rows: list of (store, items). Products: only barcodes that exist in this city."""
    codes, keyed, bz_codes = {}, [], set()
    for s, items in rows:
        k = {}
        for c, v in items.items():
            if kinds and kinds.is_badatz(v[1], v[2]) and not (quality and quality.is_internal(c)):
                bz_codes.add(c)  # one chain writes "בד"ץ" in the name, another doesn't: same barcode, same product
                                 # (a chain's own short code can mean another product at another chain: not shared)
            key = c
            if quality and quality.is_internal(c) and c in codes and not quality.same_product(codes[c][1], v[1]):
                # chains' own short codes collide: 2009 is brisket at one chain and bananas at another
                key = s["id"].split("-")[0] + "." + c
            k[key] = v
            if key not in codes or (not codes[key][1].strip() and v[1].strip()):
                codes[key] = v  # first chain's details; a chain with an empty name gets another chain's
        keyed.append(k)
    rows = [(s, k) for (s, _), k in zip(rows, keyed)]
    code_list = sorted(codes)
    idx = {c: i for i, c in enumerate(code_list)}
    products = [[c, codes[c][1], codes[c][2], codes[c][3]] for c in code_list]
    stores, prices = [], []
    for s, items in rows:
        stores.append({k: s[k] for k in ("id", "chain", "sub", "name", "address", "online") if k in s})
        if s["chain"] in PHARM_CHAINS:
            stores[-1]["pharm"] = 1
        row = []
        for c, v in items.items():
            try:
                days = (today - dt.date.fromisoformat(v[4])).days
            except ValueError:
                days = -1
            row.append([idx[c], v[0], days] + ([list(v[5])] if len(v) > 5 else []))
        prices.append(row)
    # quality checker: one category per product, red-flag removal, duplicate merge (scripts/quality.py)
    products, prices, found = quality.fix_city(products, prices, cats or {})
    if report is not None:
        report[city] = {k: {"count": len(v), "examples": v[:30]} for k, v in found.items()}
    extra = {}
    if kinds:  # fresh/frozen, product kind for basket substitutes, badatz (scripts/kinds.py)
        sub, kind, bz = kinds.annotate(products, prices, bz_codes)
        extra = {"sub": sub, "kind": kind, "bz": bz}
    with open(os.path.join(DATA, "city", f"{n}.json"), "w", encoding="utf-8") as f:
        json.dump({"city": city, "products": products, "stores": stores, "prices": prices, **extra},
                  f, ensure_ascii=False, separators=(",", ":"))
    return len(products)


# A chain's portal is sometimes empty for hours (Osher Ad published no prices from midnight on 2026-12-07, so it
# vanished from the site). Each run saves every branch's prices here; a branch missing from a later run keeps its last
# prices for up to KEEP_HOURS instead of disappearing. Kept between runs by actions/cache (update.yml).
LAST_GOOD = os.environ.get("LAST_GOOD", os.path.join(ROOT, ".last-good", "stores.json.gz"))
KEEP_HOURS = 36


def carry_over(rows, now=None):
    """rows: this run's (store, items). Returns rows + recent branches this run did not get, and saves them all.
    File: one JSON line per chain's product table ({"products": {chain: {code: [name, maker, unit]}}}), then one
    line per branch: [store, last seen, [[code, price, date], ...]]."""
    now = now or dt.datetime.now()
    live = {s["id"] for s, _ in rows}
    out, kept, seen = list(rows), [], {s["id"]: now.isoformat(timespec="minutes") for s, _ in rows}
    try:
        with gzip.open(LAST_GOOD, "rt", encoding="utf-8") as f:
            prods = json.loads(f.readline())["products"]
            for line in f:
                s, when, r = json.loads(line)
                if s["id"] in live or now - dt.datetime.fromisoformat(when) > dt.timedelta(hours=KEEP_HOURS):
                    continue
                table = prods[s["id"].split("-")[0]]
                # promotions are left out: a deal from an old file may have ended
                out.append((s, {c: (p, *table[c], d) for c, p, d in r}))
                seen[s["id"]] = when
                kept.append(s["chain"])
        del prods
    except FileNotFoundError:
        pass
    except Exception as e:
        print("last-good file unreadable:", e, file=sys.stderr)
    if kept:
        print("kept last prices (not in this run):",
              json.dumps({c: kept.count(c) for c in set(kept)}, ensure_ascii=False), file=sys.stderr)
    products = {}
    for s, items in out:
        table = products.setdefault(s["id"].split("-")[0], {})
        for c, v in items.items():
            if c not in table:
                table[c] = list(v[1:4])
    try:
        os.makedirs(os.path.dirname(LAST_GOOD), exist_ok=True)
        with gzip.open(LAST_GOOD + ".tmp", "wt", encoding="utf-8", compresslevel=5) as f:
            f.write(json.dumps({"products": products}, ensure_ascii=False, separators=(",", ":")) + "\n")
            for s, items in out:
                r = [[c, v[0], v[4]] for c, v in items.items()]
                f.write(json.dumps([s, seen[s["id"]], r], ensure_ascii=False, separators=(",", ":")) + "\n")
        os.replace(LAST_GOOD + ".tmp", LAST_GOOD)
    except Exception as e:
        print("could not save last-good file:", e, file=sys.stderr)
    return out


def main():
    os.makedirs(os.path.join(DATA, "city"), exist_ok=True)
    rows = []
    def safe(fetch):
        try:
            return fetch()
        except Exception as e:  # one broken chain must not stop the update
            print("chain failed:", fetch.__name__, e, file=sys.stderr)
            return []
    with ThreadPoolExecutor(len(FETCHERS)) as ex:
        for r in ex.map(safe, FETCHERS):
            rows += r
    if not rows:
        sys.exit("no data fetched")
    rows = [(s, items) for s, items in rows if len(items) >= 300]  # skip kiosks / broken files
    rows = carry_over(rows)
    by_city = {}
    national = [(s, items) for s, items in rows if s["id"] in NATIONAL_ONLINE]
    covered = [(s, items) for s, items in rows if s["id"] in ONLINE_COVER]
    for s, items in rows:
        if s["id"] not in NATIONAL_ONLINE and s["id"] not in ONLINE_COVER:
            by_city.setdefault(s["city"], []).append((s, items))
    # regional online stores: one price file, many delivery cities (ONLINE_COVER)
    for s, items in covered:
        cover = ONLINE_COVER[s["id"]]
        if cover == "chain":
            cover = {o["city"] for o, _ in rows if o["chain"] == s["chain"] and "online" not in o}
        for city in cover:
            if city in by_city:  # only cities that have physical stores too
                by_city[city].append((s, items))
    for city in by_city:  # nationwide online stores compete in every city that has physical stores
        by_city[city] += national
    today = dt.date.today()
    names = {}
    for _, items in rows:
        for c, v in items.items():
            names.setdefault(c, set()).add((v[1], v[2]))
    cats = categorize.assign(names)
    report = {}
    cities = []
    # stable file name per city (its CBS code), so an open page never loads another city's file
    code_of = {}
    for code, name in CITY.items():  # first code wins, so a city never moves to another file
        code_of.setdefault(name, code)
    for city in sorted(by_city):
        n = code_of[city]
        count = write_city(n, city, by_city[city], today, cats, report)
        cities.append({"name": city, "file": f"city/{n}.json", "stores": len(by_city[city]), "products": count})
    with open(os.path.join(DATA, "index.json"), "w", encoding="utf-8") as f:
        chains = {}
        for s, _ in rows:  # branches per chain, checked daily by check_chains.py
            chains[s["chain"]] = chains.get(s["chain"], 0) + 1
        json.dump({"updated": dt.datetime.now().strftime("%Y-%m-%d %H:%M"), "cities": cities, "chains": chains},
                  f, ensure_ascii=False, indent=1)
    with open(os.path.join(DATA, "quality.json"), "w", encoding="utf-8") as f:
        summary = {k: sum(r[k]["count"] for r in report.values()) for k in next(iter(report.values()), {})}
        json.dump({"updated": dt.datetime.now().strftime("%Y-%m-%d %H:%M"), "summary": summary,
                   "categories": {cid: sum(1 for v in cats.values() if v == cid) for cid in categorize.CAT_IDS},
                   "cities": report}, f, ensure_ascii=False, separators=(",", ":"))
    print("quality:", json.dumps(summary, ensure_ascii=False), file=sys.stderr)
    print("unknown city codes:", json.dumps(UNKNOWN, ensure_ascii=False), file=sys.stderr)
    print(f"wrote {len(cities)} cities from {len(rows)} stores", file=sys.stderr)


if __name__ == "__main__":
    main()
