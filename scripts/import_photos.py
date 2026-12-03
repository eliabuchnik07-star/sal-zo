#!/usr/bin/env python3
"""Add product photos that visitors sent and the site owner approved.

The photo inbox (photo-inbox/Code.gs, a free Google Apps Script under the site's Google account) lists
the approved photos of the last two weeks. Each one is saved once as site/images/u/<barcode>.jpg and
recorded in site/data/images.json as "images/u/<barcode>.jpg?v=<id>" (the id also tells the next run
that this photo is already in).

Photos the inbox already cleaned (white background, no price sticker or hand) are only trimmed and
framed. Photos it could not clean get a white background here (rembg, free), then the same framing.

Exit code is always 0 unless something unexpected breaks; nothing here may stop the price update.
"""
import base64, io, json, os, subprocess, sys, urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SITE = os.path.join(ROOT, "site")
CFG = os.path.join(SITE, "data", "photo-upload.json")
IMAGES = os.path.join(SITE, "data", "images.json")
OUT_DIR = os.path.join(SITE, "images", "u")
SIZE = 800


def fetch_approved(url):
    req = urllib.request.Request(url + ("&" if "?" in url else "?") + "a=approved", headers={"User-Agent": "salsa-site-update"})
    with urllib.request.urlopen(req, timeout=120) as r:
        return json.load(r).get("items", [])


def white_background(im):
    """Free background removal for photos the inbox did not clean."""
    try:
        from rembg import remove, new_session
    except ImportError:
        subprocess.run([sys.executable, "-m", "pip", "install", "-q", "rembg[cpu]"], check=True)
        from rembg import remove, new_session
    from PIL import Image
    cut = remove(im, session=new_session("birefnet-general-lite"))
    out = Image.new("RGB", cut.size, "white")
    out.paste(cut, mask=cut.split()[3])
    return out


def frame(im):
    """Trim the white around the product and centre it on a white square with a small margin."""
    from PIL import Image, ImageChops
    im = im.convert("RGB")
    diff = ImageChops.difference(im, Image.new("RGB", im.size, "white")).convert("L").point(lambda v: 255 if v > 12 else 0)
    box = diff.getbbox()
    if box:
        im = im.crop(box)
    side = int(max(im.size) * 1.08)
    sq = Image.new("RGB", (side, side), "white")
    sq.paste(im, ((side - im.width) // 2, (side - im.height) // 2))
    if side > SIZE:
        sq = sq.resize((SIZE, SIZE), Image.LANCZOS)
    return sq


def main():
    try:
        url = json.load(open(CFG, encoding="utf-8")).get("url", "").strip()
    except FileNotFoundError:
        url = ""
    if not url:
        print("photo inbox not set up yet (site/data/photo-upload.json)")
        return
    try:
        items = fetch_approved(url)
    except Exception as e:  # the inbox being down must not stop the price update
        print("could not reach the photo inbox:", e)
        return
    images = json.load(open(IMAGES, encoding="utf-8"))
    from PIL import Image, ImageOps
    added = 0
    for it in items:
        code, pid = str(it.get("barcode", "")), str(it.get("id", ""))
        if not code or not pid or not code.replace("-", "").replace("_", "").isalnum():
            continue
        if str(images.get(code, "")).endswith("?v=" + pid):
            continue
        try:
            im = ImageOps.exif_transpose(Image.open(io.BytesIO(base64.b64decode(it["image"])))).convert("RGB")
            if not it.get("cleaned"):
                im = white_background(im)
            im = frame(im)
            os.makedirs(OUT_DIR, exist_ok=True)
            im.save(os.path.join(OUT_DIR, code + ".jpg"), "JPEG", quality=85, optimize=True, progressive=True)
        except Exception as e:
            print("skipped", code, pid, e)
            continue
        images[code] = f"images/u/{code}.jpg?v={pid}"
        added += 1
        print("added photo for", code, it.get("name", ""))
    if added:
        with open(IMAGES, "w", encoding="utf-8") as f:
            json.dump(images, f, ensure_ascii=False, indent=0, sort_keys=True)
            f.write("\n")
    print(f"{added} new approved photo(s)")


if __name__ == "__main__":
    main()
