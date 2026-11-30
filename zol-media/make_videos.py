import os, re, subprocess, sys
from PIL import Image, ImageDraw, ImageFont

W, H, FPS = 1080, 1920, 30
F = "/home/claude/fonts/package/files/"
OUT = "/home/claude/promo/out"
TMP = "/home/claude/promo/tmp"
os.makedirs(OUT, exist_ok=True); os.makedirs(TMP, exist_ok=True)

BG = (13, 20, 38)
BG2 = (24, 36, 66)
ORANGE = (255, 106, 0)
YELLOW = (255, 210, 63)
WHITE = (255, 255, 255)
GREY = (170, 182, 205)
GREEN = (46, 204, 113)
TG = (42, 171, 238)

_cache = {}
def font(size, weight=900, script="hebrew"):
    k = (size, weight, script)
    if k not in _cache:
        _cache[k] = ImageFont.truetype(f"{F}rubik-{script}-{weight}-normal.woff", size)
    return _cache[k]

SYM_FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"

def cls(ch):
    if "\u0590" <= ch <= "\u05FF": return "heb"
    if ch in "₪★": return "sym"
    return "lat"

def fnt(c, size, weight):
    if c == "sym":
        k = ("sym", size)
        if k not in _cache: _cache[k] = ImageFont.truetype(SYM_FONT, int(size * 0.9))
        return _cache[k]
    return font(size, weight, "hebrew" if c == "heb" else "latin")

def subruns(tok):
    out = []
    for ch in tok:
        c = cls(ch)
        if out and out[-1][1] == c: out[-1][0] += ch
        else: out.append([ch, c])
    return out

def run_w(t, c, size, weight):
    return fnt(c, size, weight).getlength(t, direction="rtl" if c == "heb" else "ltr")

def tok_w(tok, size, weight):
    return sum(run_w(t, c, size, weight) for t, c in subruns(tok))

def has_heb(t): return any(cls(ch) == "heb" for ch in t)

def layout(text, size, weight):
    """returns list of (x_offset_from_left, run_text, cls) and total width"""
    sp = font(size, weight, "latin").getlength(" ")
    toks = text.split(" ")
    if not has_heb(text):
        items, x = [], 0
        for i, tok in enumerate(toks):
            for t, c in subruns(tok):
                items.append((x, t, c)); x += run_w(t, c, size, weight)
            if i < len(toks) - 1: x += sp
        return items, x
    groups = []
    for tok in toks:
        h = has_heb(tok)
        if groups and not h and not groups[-1][0]: groups[-1][1].append(tok)
        else: groups.append([h, [tok]])
    gw = []
    for h, ts in groups:
        gw.append(sum(tok_w(t, size, weight) for t in ts) + sp * (len(ts) - 1))
    total = sum(gw) + sp * (len(groups) - 1)
    items, right = [], total
    for (h, ts), w in zip(groups, gw):
        left = right - w
        if h:
            r = right
            for tok in ts:
                for t, c in subruns(tok):
                    rw = run_w(t, c, size, weight); r -= rw; items.append((r, t, c))
                r -= sp
        else:
            x = left
            for tok in ts:
                for t, c in subruns(tok):
                    items.append((x, t, c)); x += run_w(t, c, size, weight)
                x += sp
        right = left - sp
    return items, total

def text_w(text, size, weight):
    return layout(text, size, weight)[1]

def draw_text(d, text, cx, y, size, color, weight=900, anchor="c", rtl=True):
    items, tw = layout(text, size, weight)
    left = cx - tw / 2 if anchor == "c" else cx - tw
    for x, t, c in items:
        dy = int(size * 0.12) if c == "sym" else 0
        d.text((left + x, y + dy), t, font=fnt(c, size, weight), fill=color,
               direction="rtl" if c == "heb" else "ltr")
    return tw

def base(glow=ORANGE):
    im = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(im)
    for i in range(H):  # vertical gradient
        t = i / H
        c = tuple(int(BG[j] * (1 - t) + BG2[j] * t) for j in range(3))
        d.line([(0, i), (W, i)], fill=c)
    # brand bar
    d.rounded_rectangle([340, 90, 740, 170], 40, fill=ORANGE)
    draw_text(d, "Zol Deals IL", 540, 102, 52, WHITE, 900)
    return im, d

def footer(d, line="@ZolDealsIL_bot  |  t.me/ZolDealsIL"):
    draw_text(d, line, 540, 1790, 40, GREY, 700)

def phone(d, x0=190, y0=430, x1=890, y1=1500):
    d.rounded_rectangle([x0, y0, x1, y1], 60, fill=(8, 12, 24), outline=(70, 85, 120), width=6)
    d.rounded_rectangle([x0 + 20, y0 + 20, x1 - 20, y1 - 20], 46, fill=(17, 27, 44))
    d.rounded_rectangle([x0 + 20, y0 + 20, x1 - 20, y0 + 130], 46, fill=(28, 42, 68))
    d.ellipse([x1 - 130, y0 + 40, x1 - 60, y0 + 110], fill=TG)
    draw_text(d, "Z", x1 - 95, y0 + 48, 44, WHITE, 900)
    draw_text(d, "Zol Deals IL", x1 - 150, y0 + 45, 40, WHITE, 700, anchor="r")
    draw_text(d, "בוט", x1 - 150, y0 + 88, 28, GREY, 400, anchor="r")

def bubble_user(d, text, y, x1=850):
    w = text_w(text, 46, 700) + 70
    d.rounded_rectangle([x1 - w, y, x1, y + 90], 30, fill=(43, 82, 120))
    draw_text(d, text, x1 - w / 2, y + 18, 46, WHITE, 700)

def bubble_bot(d, lines, y, x0=230, x1=800):
    h = 30 + 62 * len(lines)
    d.rounded_rectangle([x0, y, x1, y + h], 30, fill=(32, 44, 66))
    for i, (txt, col) in enumerate(lines):
        draw_text(d, txt, x1 - 35, y + 22 + i * 62, 40, col, 700, anchor="r")
    return y + h

def save(im, name):
    p = f"{TMP}/{name}.png"; im.save(p); return p

# ---------- scenes ----------
def title_scene(lines, sub=None, color=YELLOW):
    im, d = base()
    y = 760 - 80 * len(lines)
    for t in lines:
        draw_text(d, t, 540, y, 110, color if t == lines[-1] else WHITE, 900); y += 150
    if sub:
        y += 40
        for s in sub:
            draw_text(d, s, 540, y, 58, GREY, 700); y += 85
    footer(d)
    return im

def cta_scene(main, handle, sub, color=TG):
    im, d = base()
    draw_text(d, main, 540, 620, 104, WHITE, 900)
    d.rounded_rectangle([110, 830, 970, 1010], 90, fill=color)
    draw_text(d, handle, 540, 870, 76, WHITE, 900)
    y = 1110
    for s in sub:
        draw_text(d, s, 540, y, 60, YELLOW, 700); y += 90
    draw_text(d, "* פרסומת | קישורי שותפים", 540, 1720, 34, GREY, 400)
    return im

def chat_scene(user_text, steps):
    """returns list of images: chat building up"""
    ims = []
    rows = [("1.  ₪12.90  ★ 4.8", WHITE), ("2.  ₪14.50  ★ 4.7", WHITE), ("3.  ₪15.20  ★ 4.9", WHITE),
            ("4.  ₪17.00  ★ 4.6", WHITE), ("5.  ₪18.40  ★ 4.8", WHITE)]
    for k in range(steps):
        im, d = base()
        phone(d)
        if k >= 0: bubble_user(d, user_text, 610)
        if k >= 1:
            lines = [("5 ההצעות הזולות ביותר:", YELLOW)] + rows[:max(0, (k - 1) * 2 + 1)]
            if k == steps - 1:
                lines = [("5 ההצעות הזולות ביותר:", YELLOW)] + rows + [("כולל משלוח לישראל", GREEN)]
            bubble_bot(d, lines, 740)
        draw_text(d, "המחירים להמחשה", 540, 1540, 34, GREY, 400)
        ims.append(im)
    return ims

def photo_scene():
    ims = []
    for k in range(3):
        im, d = base(); phone(d)
        # photo bubble
        d.rounded_rectangle([500, 600, 850, 900], 30, fill=(43, 82, 120))
        d.rounded_rectangle([525, 625, 825, 875], 20, fill=(60, 70, 95))
        # camera icon
        d.rounded_rectangle([600, 700, 750, 800], 18, fill=WHITE)
        d.rectangle([640, 685, 700, 705], fill=WHITE)
        d.ellipse([645, 720, 705, 780], fill=(60, 70, 95)); d.ellipse([660, 735, 690, 765], fill=WHITE)
        if k >= 1:
            bubble_bot(d, [("זיהיתי: מנורת לילה LED", YELLOW), ("מחפש את הזולים ביותר...", WHITE)], 950)
        if k >= 2:
            bubble_bot(d, [("נמצאו 5 הצעות:", GREEN), ("1.  ₪19.90  ★ 4.8", WHITE),
                           ("2.  ₪21.40  ★ 4.7", WHITE), ("3.  ₪23.00  ★ 4.9", WHITE)], 1150)
        draw_text(d, "המחירים להמחשה", 540, 1540, 34, GREY, 400)
        ims.append(im)
    return ims

def deals_scene():
    im, d = base()
    draw_text(d, "3 דילים ביום", 540, 330, 100, YELLOW, 900)
    for i, (t, s) in enumerate([("נבחרים לפי ביקורות", "רק מוצרים עם דירוג גבוה"),
                                ("מחיר כולל משלוח", "נשלח לישראל"),
                                ("בלי ספאם", "רק מציאות אמיתיות")]):
        y = 560 + i * 340
        d.rounded_rectangle([110, y, 970, y + 280], 40, fill=(30, 44, 74), outline=ORANGE, width=4)
        d.ellipse([820, y + 85, 930, y + 195], fill=ORANGE)
        draw_text(d, str(i + 1), 875, y + 100, 70, WHITE, 900)
        draw_text(d, t, 780, y + 60, 70, WHITE, 900, anchor="r")
        draw_text(d, s, 780, y + 160, 50, GREY, 700, anchor="r")
    footer(d)
    return im

# ---------- encode ----------
def enc_still(png, dur, name, fade_in=0.3, fade_out=0.3):
    out = f"{TMP}/{name}.mp4"; part = f"{TMP}/{name}.part.mp4"
    vf = f"format=yuv420p,loop=-1:1,trim=duration={dur}"
    if fade_in: vf += f",fade=t=in:st=0:d={fade_in}"
    if fade_out: vf += f",fade=t=out:st={dur - fade_out}:d={fade_out}"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-framerate", str(FPS), "-i", png, "-vf", vf,
                    "-r", str(FPS), "-c:v", "libx264", "-crf", "20", "-preset", "veryfast",
                    "-pix_fmt", "yuv420p", part], check=True)
    os.replace(part, out); return out

def build(name, segments):
    files = []
    for i, (im, dur, fi, fo) in enumerate(segments):
        png = save(im, f"{name}_{i}")
        files.append(enc_still(png, dur, f"{name}_{i}", fi, fo))
    lst = f"{TMP}/{name}.txt"
    open(lst, "w").write("".join(f"file '{f}'\n" for f in files))
    silent = f"{TMP}/{name}_v.mp4"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", lst,
                    "-c", "copy", silent], check=True)
    part = f"{OUT}/{name}.part.mp4"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", silent, "-f", "lavfi",
                    "-i", "anullsrc=r=44100:cl=stereo", "-map", "0:v", "-map", "1:a", "-c:v", "copy",
                    "-c:a", "aac", "-shortest", "-movflags", "+faststart", part], check=True)
    os.replace(part, f"{OUT}/{name}.mp4")
    # cover image
    segments[0][0].save(f"{OUT}/{name}_cover.jpg", quality=90)
    print("built", name)

def video_search():
    chat = chat_scene("פנס", 4)
    return [
        (title_scene(["מחפשים משהו", "באליאקספרס?"], ["ולא יודעים מה הכי זול?"]), 2.6, 0.3, 0.3),
        (chat[0], 1.2, 0.3, 0), (chat[1], 1.0, 0, 0), (chat[2], 1.0, 0, 0), (chat[3], 2.6, 0, 0.3),
        (title_scene(["כותבים מוצר", "מקבלים 5 זולים"], ["כולל משלוח לישראל", "עם ביקורות טובות"]), 2.8, 0.3, 0.3),
        (cta_scene("חפשו עכשיו בבוט", "@ZolDealsIL_bot", ["חינם בטלגרם", "עברית או אנגלית"]), 3.2, 0.3, 0.3),
    ]

def video_photo():
    ph = photo_scene()
    return [
        (title_scene(["ראיתם מוצר", "ולא יודעים", "איך קוראים לו?"]), 2.8, 0.3, 0.3),
        (ph[0], 1.3, 0.3, 0), (ph[1], 1.4, 0, 0), (ph[2], 2.6, 0, 0.3),
        (title_scene(["שולחים תמונה", "לבוט"], ["והוא מוצא את המוצר", "במחיר הכי זול"]), 2.8, 0.3, 0.3),
        (cta_scene("נסו עכשיו", "@ZolDealsIL_bot", ["שלחו תמונה בטלגרם", "חינם"]), 3.2, 0.3, 0.3),
    ]

def video_channel():
    return [
        (title_scene(["דילים חמים", "מאליאקספרס"], ["כל יום בטלגרם"]), 2.6, 0.3, 0.3),
        (deals_scene(), 4.0, 0.3, 0.3),
        (cta_scene("הצטרפו לערוץ", "t.me/ZolDealsIL", ["דילים כל יום", "חיפוש בבוט @ZolDealsIL_bot"]), 3.6, 0.3, 0.3),
    ]

if __name__ == "__main__":
    which = sys.argv[1] if len(sys.argv) > 1 else "all"
    vids = {"promo-search": video_search, "promo-photo": video_photo, "promo-channel": video_channel}
    if which == "frames":
        for n, fn in vids.items():
            segs = fn()
            for i, s in enumerate(segs):
                s[0].save(f"{TMP}/preview_{n}_{i}.jpg", quality=80)
        print("frames saved")
    else:
        for n, fn in vids.items():
            build(n, fn())
