"""Draws Ace, the character on Setup's installing page, and the step checklist icons into setup/ace/.

Ace is the app's green "a." tile with two eyes. Setup builds each picture at run time from these pieces (Canvas.Draw
and BitBlt in setup/ace-assistant.iss), so no picture needs transparency:
  body.bmp     the tile with its eyes looking straight ahead, 160x146
  faces.bmp    80x40 cells cut from the same drawing (the face area at FACE), 10 a row, in the order of face_list()
  shadows.bmp  8 shadows under the tile, 160x24 each in one column, smaller as Ace rises
  pending.bmp, done.bmp, failed.bmp, spin0.bmp ... spin7.bmp   20x20 checklist icons
Everything is drawn on the wizard page's white, 4 times larger, then scaled down for smooth edges.
Run with any Python that has Pillow, then rebuild Setup.exe:
    python setup/make-ace-frames.py [--preview sheet.png]
"""
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

W, H, X4 = 160, 146, 4
FACE = (40, 46, 120, 86)                      # face cell area in body coordinates
EYES = ((58, 66), (102, 66))
GRID = 9                                      # pupil positions per axis
REACH_X, REACH_Y = 5.0, 5.5                   # furthest pupil offset
WHITE, PUPIL, GREEN = (255, 255, 255), (16, 35, 26), (37, 77, 61)
TOP, BOTTOM = (52, 111, 87), (31, 67, 52)
OUT = Path(__file__).resolve().parent / 'ace'
FONTS = ('C:/Windows/Fonts/segoeuib.ttf', '/System/Library/Fonts/Supplemental/Arial Bold.ttf',
         '/Library/Fonts/Arial Bold.ttf', '/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf')


def face_list():
    """(scale, lid, pupil x, pupil y, kind) per face cell. The Face* constants in ace-assistant.iss use the same order."""
    faces = []
    for scale in (1.0, 1.1):                                     # 0-80 normal, 81-161 hovered
        for iy in range(GRID):
            for ix in range(GRID):
                px = -REACH_X + 2 * REACH_X * ix / (GRID - 1)
                py = -REACH_Y + 2 * REACH_Y * iy / (GRID - 1)
                faces.append((scale, 1.0, px, py, 'open'))
    for scale in (1.0, 1.1):                                     # 162-165 blinking, half then closed
        faces += [(scale, 0.35, 0, 0, 'open'), (scale, 0.08, 0, 0, 'open')]
    faces.append((1.0, 0.45, 0, 2, 'open'))                      # 166 sleepy
    faces.append((1.28, 1.0, 0, 0, 'open'))                      # 167 surprised
    faces.append((1.1, 1.0, 0, 0, 'happy'))                      # 168 happy
    faces.append((1.1, 1.0, 0, 0, 'wink'))                       # 169 wink
    return faces


def font(size):
    for path in FONTS:
        if Path(path).exists():
            return ImageFont.truetype(path, size)
    return ImageFont.load_default(size)


def tile():
    """The green tile with its soft top light and thin edge, on white, at 4x."""
    img = Image.new('RGB', (W * X4, H * X4), WHITE)
    box = tuple(v * X4 for v in (20, 18, 140, 138))
    grad = Image.new('RGB', (1, 256))
    for y in range(256):
        t = y / 255
        grad.putpixel((0, y), tuple(round(a + (b - a) * t) for a, b in zip(TOP, BOTTOM)))
    grad = grad.resize((box[2] - box[0], box[3] - box[1]))
    mask = Image.new('L', grad.size, 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, *grad.size), radius=38 * X4, fill=255)
    # soft light from the upper left
    light = Image.new('L', grad.size, 0)
    ld = ImageDraw.Draw(light)
    cx, cy, r = grad.size[0] * 0.35, grad.size[1] * 0.15, grad.size[0] * 0.7
    for k in range(40, 0, -1):
        rr = r * k / 40
        ld.ellipse((cx - rr, cy - rr, cx + rr, cy + rr), fill=round(46 * (1 - k / 40)))
    grad = Image.composite(Image.new('RGB', grad.size, WHITE), grad, light)
    img.paste(grad, box[:2], mask)
    d = ImageDraw.Draw(img)
    d.rounded_rectangle(tuple(v + (3 if i < 2 else -3) for i, v in enumerate(box)), radius=37 * X4,
                        outline=(78, 129, 108), width=X4 + 2)
    d.text((80 * X4, 119 * X4), 'a.', font=font(26 * X4), fill=(240, 244, 242), anchor='ms')
    return img


def eyes(img, scale, lid, px, py, kind):
    d = ImageDraw.Draw(img)
    for n, (ex, ey) in enumerate(EYES):
        cx, cy = ex * X4, ey * X4
        sx, sy = scale * X4, scale * lid * X4
        if kind == 'happy' or (kind == 'wink' and n == 0):
            # a closed, smiling eye: an arc
            w, h = 10 * sx, 9 * scale * X4
            d.arc((cx - w, cy - h + 4 * X4, cx + w, cy + h + 4 * X4), 200, 340, fill=WHITE, width=4 * X4)
            continue
        if lid < 0.2:
            # closed for a blink: a thin rounded line
            d.line((cx - 10 * sx, cy, cx + 10 * sx, cy), fill=WHITE, width=3 * X4)
            continue
        if kind == 'wink':
            px = py = 0
        d.ellipse((cx - 12 * sx, cy - 14 * sy, cx + 12 * sx, cy + 14 * sy), fill=WHITE)
        qx, qy = cx + px * sx, cy + py * sy
        d.ellipse((qx - 6.5 * sx, qy - 6.5 * sy, qx + 6.5 * sx, qy + 6.5 * sy), fill=PUPIL)
        hx, hy = qx - 2 * sx, qy - 2.5 * sy
        d.ellipse((hx - 2 * sx, hy - 2 * sy, hx + 2 * sx, hy + 2 * sy), fill=WHITE)


def small(img):
    return img.resize((img.width // X4, img.height // X4), Image.LANCZOS)


def icons():
    out = {}
    s = 20 * X4
    pending = Image.new('RGB', (s, s), WHITE)
    ImageDraw.Draw(pending).ellipse((6, 6, s - 6, s - 6), outline=(205, 214, 210), width=6)
    out['pending'] = pending
    done = Image.new('RGB', (s, s), WHITE)
    d = ImageDraw.Draw(done)
    d.ellipse((2, 2, s - 2, s - 2), fill=GREEN)
    d.line(((s * .29, s * .52), (s * .44, s * .66), (s * .72, s * .36)), fill=WHITE, width=9, joint='curve')
    out['done'] = done
    failed = Image.new('RGB', (s, s), WHITE)
    d = ImageDraw.Draw(failed)
    d.ellipse((2, 2, s - 2, s - 2), fill=(192, 43, 43))
    d.line(((s / 2, s * .25), (s / 2, s * .58)), fill=WHITE, width=9)
    d.ellipse((s / 2 - 5, s * .70 - 5, s / 2 + 5, s * .70 + 5), fill=WHITE)
    out['failed'] = failed
    for k in range(8):
        spin = Image.new('RGB', (s, s), WHITE)
        d = ImageDraw.Draw(spin)
        d.ellipse((6, 6, s - 6, s - 6), outline=(227, 232, 229), width=7)
        d.arc((6, 6, s - 6, s - 6), k * 45, k * 45 + 100, fill=GREEN, width=7)
        out[f'spin{k}'] = spin
    return {name: small(img) for name, img in out.items()}


def main():
    OUT.mkdir(exist_ok=True)
    base = tile()
    body = base.copy()
    eyes(body, 1.0, 1.0, 0, 0, 'open')
    small(body).save(OUT / 'body.bmp')

    faces = face_list()
    cw, ch = FACE[2] - FACE[0], FACE[3] - FACE[1]
    sheet = Image.new('RGB', (cw * 10, ch * ((len(faces) + 9) // 10)), WHITE)
    for i, face in enumerate(faces):
        img = base.copy()
        eyes(img, *face)
        cell = small(img).crop(FACE)
        sheet.paste(cell, ((i % 10) * cw, (i // 10) * ch))
    sheet.save(OUT / 'faces.bmp')

    shadows = Image.new('RGB', (W, 24 * 8), WHITE)
    for level in range(8):
        h = 1 - level * 0.05
        img = Image.new('RGB', (W * X4, 24 * X4), WHITE)
        shade = round(255 - (255 - 16) * 0.14 * h)
        rx, ry = 42 * h * X4, 6 * X4
        ImageDraw.Draw(img).ellipse((80 * X4 - rx, 10 * X4 - ry, 80 * X4 + rx, 10 * X4 + ry),
                                    fill=(shade, round(255 - (255 - 35) * 0.14 * h), round(255 - (255 - 26) * 0.14 * h)))
        shadows.paste(small(img), (0, 24 * level))
    shadows.save(OUT / 'shadows.bmp')

    for name, img in icons().items():
        img.save(OUT / f'{name}.bmp')

    if '--preview' in sys.argv:
        target = sys.argv[sys.argv.index('--preview') + 1]
        preview = Image.new('RGB', (sheet.width + W + 16, max(sheet.height, H + 200)), WHITE)
        preview.paste(sheet, (0, 0))
        preview.paste(small(body), (sheet.width + 16, 0))
        preview.paste(shadows, (sheet.width + 16, H + 8))
        preview.save(target)
    print(f'{len(faces)} faces written to {OUT}')


if __name__ == '__main__':
    main()
