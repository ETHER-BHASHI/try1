"""One-off helper that renders nkrc/assets/letterhead.png (Hindi needs real text shaping,
which ReportLab cannot do, so the static institute heading is pre-rendered as an image).
Re-run only if the heading text changes:  python tools_make_letterhead.py <NotoSansDevanagari.ttf>"""
import sys
from PIL import Image, ImageDraw, ImageFont

DEV = sys.argv[1] if len(sys.argv) > 1 else "NotoSansDevanagari.ttf"
SERIF_B = "fonts/LiberationSerif-Bold.ttf"
DPI = 600
PT = DPI / 72.0
W = int(17.4 / 2.54 * DPI)

def dev(sz):
    f = ImageFont.truetype(DEV, int(sz * PT), layout_engine=ImageFont.Layout.RAQM)
    f.set_variation_by_axes([700, 100])
    return f

def lat(sz):
    return ImageFont.truetype(SERIF_B, int(sz * PT), layout_engine=ImageFont.Layout.RAQM)

LINES = [
    ([("सीएसआईआर- राष्ट्रीय विज्ञान संचार एवं नीति अनुसंधान संस्थान", "dev")], 15.5, 5),
    ([("CSIR-National Institute of Science Communication and Policy Research", "lat")], 11.5, 4),
    ([("विज्ञान सूचना भवन", "dev"), (" / Vigyan Suchna Bhawan", "lat")], 12, 3),
    ([("14, सत्संग विहार मार्ग, नई दिल्ली - 110067", "dev"), (" / 14, Satsang Vihar Marg, New Delhi - 110067", "lat")], 7, 2),
]
img = Image.new("RGBA", (W, int(2.6 / 2.54 * DPI)), (255, 255, 255, 0))
d = ImageDraw.Draw(img)
y = 0
for segs, size, gap in LINES:
    fonts = [(t, dev(size) if k == "dev" else lat(size)) for t, k in segs]
    widths = [d.textlength(t, font=f) for t, f in fonts]
    x = (W - sum(widths)) / 2
    asc = max(f.getmetrics()[0] for _, f in fonts)
    desc = max(f.getmetrics()[1] for _, f in fonts)
    for (t, f), w in zip(fonts, widths):
        d.text((x, y + asc - f.getmetrics()[0]), t, font=f, fill=(0, 0, 0, 255))
        x += w
    y += asc + desc + int(gap * PT)
img = img.crop((0, 0, W, y))
bbox = img.getbbox()
img = img.crop((max(bbox[0] - 10, 0), 0, min(bbox[2] + 10, W), y))
img.save("nkrc/assets/letterhead.png", dpi=(DPI, DPI), optimize=True)
print("saved", img.size, "->", round(img.size[0] / DPI * 2.54, 2), "cm wide")
