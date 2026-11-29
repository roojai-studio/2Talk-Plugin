"""Convert every .woff2/.woff in the fonts folder to .ttf/.otf (Windows/tkinter can't load web fonts)
and save the font's family name to fonts/fontname.txt so the app can pick it up automatically.
Run by build.bat. Needs: pip install fonttools brotli
"""
import os
import sys

from fontTools.ttLib import TTFont

FONT_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fonts")


def family_name(font):
    name = font["name"]
    for nid in (1, 16, 4):  
        rec = name.getName(nid, 3, 1, 0x409) or name.getName(nid, 1, 0, 0)
        if rec:
            return rec.toUnicode()
    return None


def main():
    first_name = None
    for fn in sorted(os.listdir(FONT_DIR)):
        stem, ext = os.path.splitext(fn)
        if ext.lower() not in (".woff2", ".woff"):
            continue
        font = TTFont(os.path.join(FONT_DIR, fn))
        font.flavor = None
        out_ext = ".otf" if "CFF " in font else ".ttf"
        out = os.path.join(FONT_DIR, stem + out_ext)
        font.save(out)
        fam = family_name(font)
        first_name = first_name or fam
        print("Converted %s -> %s (family: %s)" % (fn, os.path.basename(out), fam))
    if first_name:
        with open(os.path.join(FONT_DIR, "fontname.txt"), "w", encoding="utf-8") as f:
            f.write(first_name)


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        print("Font conversion failed:", e)
        sys.exit(1)
