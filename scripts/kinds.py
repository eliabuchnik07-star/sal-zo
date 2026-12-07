"""Product kinds for the basket comparison, fresh/frozen for meat, fish and poultry, and badatz kashrut.

Owner's request (2026-12-07):
- A shopper who puts "fresh chicken breast" in the basket wants the cheapest fresh chicken breast in each
  chain, not one exact barcode. So meat, poultry and fish products get a KIND ("חזה עוף", "אנטריקוט",
  "פילה סלמון"...) and a STATE (fresh / frozen). In the basket each chain is priced with its cheapest
  product of the same kind and the same state, per kilo, for the same amount.
  Fresh and frozen never replace each other.
- Meat, fish and poultry are split into fresh and frozen on the category page.
- "Badatz only": the price files have no kashrut field, so badatz is detected only where the chain writes
  it in the product name (or the manufacturer field). Hechsherim counted (owner's list): בד"ץ in general,
  הרב מחפוד (בד"ץ יורה דעה), עטרה, חב"ד, הרב עדני, הרב רובין, תפארת ישראל, חסלט.
  "בד"ץ in general" includes the named badatz courts: העדה החרדית, בית יוסף, קהילות, בעלז (מחזיקי הדת),
  שארית ישראל. Not counted: "מהדרין" alone (also the Rabbanut's mehadrin) and private hechsherim not on the list.
- 2026-12-07 (owner: "everything that is badatz should appear"): a barcode is badatz when ANY chain's name for it
  says so (one product, one barcode: chains write the same product differently), or when it is listed with a
  documented source in scripts/badatz_list.json (barcodes, or a whole manufacturer / product line).
  A wrong badatz mark is worse than a missing one: nothing is guessed.

Run directly to test one name:  python3 scripts/kinds.py "חזה עוף טרי בד"ץ 1 ק"ג" "1 ק\"ג"
"""
import re, sys

# ---------- text ----------
def _norm(s):
    s = (s or "").lower()
    s = re.sub(r"[\"'`״׳]", "", s)
    s = re.sub(r"(\d)([א-ת])", r"\1 \2", s)
    s = re.sub(r"([א-ת])(\d)", r"\1 \2", s)
    s = re.sub(r"\.(?!\d)", " ", s)              # "קפוא." -> "קפוא", keeps 0.5
    s = re.sub(r"[^\w%.]+", " ", s)
    return " " + " ".join(s.split()) + " "


# ---------- badatz ----------
# בד"ץ / בד"צ (chains write both the final and the regular tsadi), the owner's list, and the named badatz courts
BADATZ = re.compile(
    r" (ב?בדץ|ב?בדצ|בד ץ|בד צ|מחפוד|יורה דעה|עטרה|ב?חבד|עדני|רובין|תפארת ישראל|חסלט"
    r"|העדה החרדית|העדה|בית יוסף|קהילות|בעלז|מחזיקי הדת|שארית ישראל) ")


def is_badatz(name, manufacturer=""):
    return bool(BADATZ.search(_norm(name)) or BADATZ.search(_norm(manufacturer)))


# ---------- documented list (scripts/badatz_list.json) ----------
_LIST = None


def _load_list():
    global _LIST
    if _LIST is None:
        import json, os
        try:
            with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "badatz_list.json"), encoding="utf-8") as f:
                d = json.load(f)
        except (OSError, ValueError):
            d = {}
        makers = []
        for m in d.get("makers", []):
            if m.get("source"):  # no source, no mark
                makers.append((re.compile(m["maker"]), re.compile(m["line"]) if m.get("line") else None))
        _LIST = ({c for c, v in d.get("barcodes", {}).items() if v.get("source")}, makers)
    return _LIST


def listed_badatz(code, name="", manufacturer=""):
    codes, makers = _load_list()
    if code in codes:
        return True
    return any(mk.search(manufacturer or "") and (ln is None or ln.search(name or "")) for mk, ln in makers)


# ---------- fresh / frozen ----------
FROZEN = re.compile(r" (קפוא|קפואה|קפואים|קפואות|מוקפא|מוקפאת|מוקפאים|מוקפאות|קפ|קפו|iqf|בהקפאה) ")
FRESH = re.compile(r" (טרי|טריה|טריים|טריות|מצונן|מצוננת|מצוננים) ")


def state(name, manufacturer=""):
    """'f' frozen, 't' fresh, '' unknown (the name doesn't say)"""
    n = _norm(name)
    if FROZEN.search(n) or "קפוא" in n or "מוקפא" in n or "קפוא" in _norm(manufacturer):
        return "f"
    if FRESH.search(n):
        return "t"
    return ""


# ---------- kinds (meat, poultry, fish) ----------
# (kind, pattern that must appear in the name). Checked in order, first match wins.
_K = [
    # poultry
    ("שניצל עוף", r"שניצל (עוף|מחזה)|שניצלונים|שניצל טרי|שניצל דק"),
    ("שניצל הודו", r"שניצל הודו"),
    ("חזה הודו", r"חזה הודו|פילה הודו"),
    ("חזה עוף עם עצם", r"(חזה עוף|חזה) (שלם|עם עצם)|חזה עוף טרי שלם|חזה עוף טרי עם עצם|חזה עוף קפוא שלם|חזה עוף קפוא עם עצם"),
    ("חזה עוף", r"חזה עוף|חזות עוף|פילה חזה|פילה עוף|חזה פרוס|חזה עוף פרוס|חזה ללא עור"),
    ("פרגית", r"פרגית|פרגיות|סטייק פרגית"),
    ("שוקיים", r"שוקיים|שוק עוף|שוקי עוף|שוקיות"),
    ("כרעיים", r"כרעיים|כרע עוף|כרעי עוף|כרע שלם|כרעים"),
    ("ירכיים", r"ירכיים|ירך עוף|ירכי עוף"),
    ("כנפיים", r"כנפיים|כנף עוף|כנפי עוף"),
    ("עוף שלם", r"עוף שלם|עוף טרי שלם|עוף לצלייה|עוף בתפזורת|עוף מנוקה|עוף פרוק|עוף מפורק"),
    ("כבד עוף", r"כבד עוף|כבדי עוף"),
    ("לבבות עוף", r"לבבות עוף|לבבות"),
    ("קורקבנים", r"קורקבנים|קורקבן"),
    ("שוק הודו", r"שוק הודו|שוקי הודו"),
    ("עוף שלם", r"^ עוף (טרי|קפוא|ארוז|מס|בתפזורת|שלם|גלאט|כשר)"),
    ("טחון עוף", r"טחון עוף|עוף טחון"),
    ("טחון הודו", r"טחון הודו|הודו טחון"),
    ("גרונות הודו", r"גרונות הודו|גרון הודו|צוואר הודו|צווארי הודו"),
    # beef / lamb
    ("בשר טחון", r"^ טחון|בשר טחון|טחון בקר|בקר טחון|טחון עגל|טחון בשר|בשר בקר טחון|טחון מעורב"),
    ("אנטריקוט", r"אנטריקוט|אנטרקוט|סטייק עין|עין ורד|ריב איי|ריבאיי|דלמוניקו"),
    ("סטייק עם עצם", r"סטייק עם עצם|סטייק ע ע|סטייק עע|סטייק צלעות|טי בון|טיבון|טומהוק|סטייק זוגות"),
    ("פיקניה", r"פיקניה|פיקנייה|פיקאניה"),
    ("סינטה", r"סינטה|סינטא"),
    ("פילה בקר", r"פילה בקר|פילה עגל|פילה מדומה"),
    ("שייטל", r"שייטל"),
    ("צלי כתף", r"^ כתף(?! טלה| כבש)|צלי כתף|כתף בקר|כתף עגל|צלי בקר|צלי עגל"),
    ("אסאדו", r"אסאדו|אסדו|שפונדרה"),
    ("צלעות", r"^ צלעות(?! טלה| כבש)|צלעות בקר|צלעות עגל|צלע בקר|ספריבס"),
    ("חזה בקר", r"חזה בקר|בריסקט|חזה עגל"),
    ("אוסובוקו", r"אוסובוקו|אוסבוקו"),
    ("בשר לגולש", r"לגולש|גולש|בשר לבישול|קוביות בקר|בשר בקר קוביות"),
    ("כבד בקר", r"כבד בקר|כבד עגל"),
    ("שריר", r"שריר"),
    ("צוואר בקר", r"צוואר בקר|צוואר עגל"),
    ("לשון", r"לשון בקר|לשון עגל"),
    ("טלה", r"טלה|כבש"),
    # fish
    ("סלמון", r"סלמון|סלומון"),
    ("אמנון", r"אמנון|מושט"),
    ("דניס", r"דניס"),
    ("לברק", r"לברק"),
    ("בורי", r"בורי"),
    ("בקלה", r"בקלה|מרלוזה"),
    ("הייק", r"הייק|נסיכה|נסיכת הנילוס"),
    ("טונה טרייה", r"טונה אדומה|סטייק טונה|פילה טונה"),
    ("קרפיון", r"קרפיון"),
    ("ברמונדי", r"ברמונדי|ברמונדה"),
    ("פורל", r"פורל|טרוטה"),
    ("הליבוט", r"הליבוט"),
    ("פלמידה", r"פלמידה"),
    ("מקרל", r"מקרל"),
    ("סרדינים", r"סרדינים|סרדין"),
    ("שרימפס", r"שרימפס|חסילון|חסילונים"),
    # a steak with no cut in its name (last, so "סטייק פרגית" / "סטייק טונה" keep their own kind)
    ("סטייק בקר", r"^ סטייק|סטייק בקר|סטייק עגל|סטייק אנגוס"),
]
KINDS = [(k, re.compile(r" (" + p.replace("^ ", "(?<=^ )") + r") ")) for k, p in _K]
# names that look like a kind but are another (processed) product
NOT_RAW = re.compile(
    r" (מעושן|מעושנת|מעושנים|מבושל|מבושלת|ממולא|ממולאת|ממולאים|מטוגן|מטוגנים|בציפוי|מצופה|פריך|פריכים|צלוי|צלויה|"
    r"מוכן|מוכנה|כבוש|כבושה|במרינדה|ברוטב|בשמן|במים|שימורים|נקניק|נקניקיות|פסטרמה|נאגטס|קציצות|בטעם|תיבול|מתובל|"
    r"מתובלת|מתובלים|בתיבול|במילוי|בצק|פשטידה|מאפה|מרק|ציר|אבקת|חטיף|לכלב|לחתול|כלבים|חתולים|גור|סלט|ממרח|כרוכים|"
    r"מעובד|מעובדת|מועבד|בורגר|סטייקבורגר|עישון|נקנקיות|קריספי|מעושנות|צמחוני|צמחונית|צמחי|טבעוני|סויה|טבעול|הצומח|מהצומח|המבורגר|המבורגרים|בורגר|קבב|לחמנית|לחמניות|"
    r"בפירורי|פירורי|שווארמה|פסטרמת|קרפצו|ביצי|טבעות|אצבעות|דגיגונים|סושי|גפילטע|מגורר|מעדן|סלמי) ")


# fruit and vegetables sold by the kilo: the same vegetable under another name or code in another chain.
# Only loose / per-kilo produce (amount exactly 1 kg) and only names that START with the produce word;
# varieties that cost differently (cherry tomatoes, baladi lemons, organic...) stay out.
_PRODUCE = [
    ("עגבניות", r"עגבניה|עגבניות|עגבנייה"),
    ("מלפפונים", r"מלפפון|מלפפונים"),
    ("בצל סגול", r"בצל (סגול|אדום)"),
    ("בצל יבש", r"בצל|בצל יבש|בצל לבן|בצל צהוב"),
    ("תפוחי אדמה אדומים", r"(תפוא|תפוחי אדמה|תפוח אדמה) אדום"),
    ("תפוחי אדמה", r"תפוא|תפוחי אדמה|תפוח אדמה"),
    ("גזר", r"גזר"),
    ("בננות", r"בננה|בננות"),
    ("אבוקדו", r"אבוקדו"),
    ("לימון", r"לימון|לימונים"),
    ("פלפל אדום", r"פלפל אדום|גמבה אדומה|גמבה"),
    ("פלפל צהוב", r"פלפל צהוב"),
    ("פלפל כתום", r"פלפל כתום"),
    ("קישואים", r"קישוא|קישואים"),
    ("חצילים", r"חציל|חצילים"),
    ("בטטה", r"בטטה|בטטות"),
    ("כרוב אדום", r"כרוב אדום|כרוב סגול"),
    ("כרוב לבן", r"כרוב לבן|כרוב"),
    ("כרובית", r"כרובית"),
    ("ברוקולי", r"ברוקולי"),
    ("תפוזים", r"תפוז|תפוזים"),
    ("קלמנטינות", r"קלמנטינה|קלמנטינות|מנדרינה"),
    ("אגסים", r"אגס|אגסים"),
    ("מנגו", r"מנגו"),
    ("סלק", r"סלק|סלק אדום"),
    ("צנון", r"צנון"),
    ("דלורית", r"דלורית"),
    ("אבטיח", r"אבטיח"),
    ("מלון", r"מלון"),
    ("קולורבי", r"קולורבי"),
    ("שומר", r"שומר"),
    ("אשכולית", r"אשכולית|אשכוליות"),
]
PRODUCE = [(k, re.compile(r"^ (" + p + r")( |$)")) for k, p in _PRODUCE]
NOT_LOOSE = re.compile(
    r" (שרי|תמר|מיני|בייבי|בלאדי|אורגני|אורגנית|אורגניים|ביו|רומא|לבבות|קלוף|קלופים|קלופה|חתוך|חתוכה|חתוכים|קצוץ|קצוצה|"
    r"מגורר|פרוס|פרוסות|קוביות|מבושל|מבושלים|ואקום|בוואקום|מוחמץ|חמוץ|חמוצים|כבוש|מיובש|מיובשים|קפוא|מוקפא|רסק|מיץ|"
    r"ממרח|סלט|צלוי|קלוי|לבישול|גמדי|ננסי|ירוק|שאמוטי|ספרדי|מעורב|מיקס|צבעוני|צבעוניים|תאילנדי|שיפקה|צילי|חריף|"
    r"קנדי|אדמונד|מארז|מגש|סלסלה|סלסלת|"
    r"ירוקה|ירוקות|חמוציות|פנינה|שאלוט|שלוט|ליים|סיני|לאפיה|לאפייה|קטן|קטנים|קטנה|גורמה|פרימיום|למילוי|בולגרי|שטוח) |"
    r" \d+ (יח|יחידות|יחי) ")
_LEAD = re.compile(r"^ (טרי|טריה|טריים|מובחר|מובחרת|איכות|סוג א|סוג) ")


def produce_kind(name):
    n = _norm(name)
    n = re.sub(r" \d[\d.]* (קג|קילו|גרם|גר|ג) ", " ", n)
    n = _LEAD.sub(" ", n)
    if NOT_LOOSE.search(n):
        return ""
    for k, rx in PRODUCE:
        if rx.search(n):
            return k
    return ""


def kind(name):
    n = _norm(name)
    if NOT_RAW.search(n):
        return ""
    for k, rx in KINDS:
        if rx.search(n):
            return k
    return ""


# ---------- amount in kilos ----------
_KG = re.compile(r" (\d+(?:\.\d+)?) ?(קג|קילו|קילוגרם|kg|ק ג) ")
_G = re.compile(r" (\d+(?:\.\d+)?) ?(גרם|גר|ג|gr|g|גרמים) ")


def kilos(name, unit):
    """Kilos in one priced unit: 1 for a product priced per kilo, 0.5 for a 500 g pack, 0 if unknown."""
    u = _norm(unit)
    order = (_norm(name), u) if u.strip() in ("1 קילוגרם", "1 קג", "1 ק ג", "1 קילו") else (u, _norm(name))
    for s in order:
        m = _KG.search(s)
        if m:
            v = float(m.group(1))
            if 0.05 <= v <= 10:
                return round(v, 3)
        m = _G.search(s)
        if m:
            v = float(m.group(1)) / 1000
            if 0.05 <= v <= 10:
                return round(v, 3)
    if re.search(r" (לקג|לקילו|לק ג|במשקל|שקילה) ", _norm(name)):
        return 1.0
    return 0


def _median(v):
    v = sorted(v)
    return v[len(v) // 2] if v else 0


def annotate(products, prices=None, bz_codes=()):
    """products: [[code, name, manufacturer, unit, category], ...] after quality.fix_city.
    Returns the extra city fields:
      sub:  {index: 't'|'f'} for meat/poultry/fish (fresh / frozen, missing = not marked)
      kind: {index: [kind, kilos]} for raw meat, poultry and fish whose amount is known
      bz:   [index, ...] badatz products: named so by any chain (bz_codes: barcodes whose name at some chain
            says badatz), or listed in badatz_list.json"""
    sub, kinds, bz = {}, {}, []
    for i, p in enumerate(products):
        name, manu, unit = p[1], p[2], p[3]
        cat = p[4] if len(p) > 4 else None
        if is_badatz(name, manu) or p[0] in bz_codes or listed_badatz(p[0], name, manu):
            bz.append(i)
        # only meat, fish and poultry are merged by kind (owner, 2026-12-07: not cottage cheese and the like);
        # produce_kind() is kept but not used
        if cat != "meat":
            continue
        st = state(name, manu)
        if st:
            sub[i] = st
        k = kind(name)
        kg = kilos(name, unit) if k else 0
        if k and kg:
            kinds[i] = [k + "|" + (st or "?"), kg]  # "?": the name doesn't say fresh or frozen
    # a price per kilo far from the usual for its kind means the amount was misread (or it is another
    # product): such products are left out of substitutes, they are still compared by barcode
    if prices:
        per = {}
        for row in prices:
            for r in row:
                if r[0] in kinds:
                    per.setdefault(r[0], []).append(r[1] / kinds[r[0]][1])
        own = {i: _median(v) for i, v in per.items()}
        by_kind = {}
        for i, m in own.items():
            by_kind.setdefault(kinds[i][0].split("|")[0], []).append(m)
        kmed = {k: _median(v) for k, v in by_kind.items()}
        for i in list(kinds):
            m, km = own.get(i), kmed.get(kinds[i][0].split("|")[0])
            if not m or not km or m < km * 0.35 or m > km * 3:
                del kinds[i]
    return sub, kinds, bz


if __name__ == "__main__":
    nm = sys.argv[1]
    un = sys.argv[2] if len(sys.argv) > 2 else ""
    print({"badatz": is_badatz(nm), "state": state(nm), "kind": kind(nm), "kilos": kilos(nm, un)})
