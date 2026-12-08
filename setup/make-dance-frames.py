"""Draws "Ace", the little dancing mascot on Setup's installing page, as setup/dance/frame0.bmp ... frame7.bmp.

An original character in the app's green (no borrowed memes or characters). Run with any Python that has Pillow:
    python setup/make-dance-frames.py [--preview out.gif]
Inno Setup shows 24-bit BMPs, so the frames are drawn on the wizard's white page colour. Rebuild Setup.exe afterwards.
"""
import math
import sys
from pathlib import Path

from PIL import Image, ImageDraw

FRAMES, SIZE, SCALE = 8, 160, 4  # drawn 4x larger, then scaled down for smooth edges
GREEN, GREEN_DARK, CREAM = (37, 77, 61), (25, 54, 43), (247, 244, 236)
INK, WHITE, CHEEK, NOTE = (35, 52, 46), (255, 255, 255), (238, 150, 140), (52, 99, 78)
OUT = Path(__file__).resolve().parent / 'dance'


def frame(i: int) -> Image.Image:
    s = SIZE * SCALE
    img = Image.new('RGB', (s, s), WHITE)
    d = ImageDraw.Draw(img)
    t = i / FRAMES * 2 * math.pi
    bounce = abs(math.sin(t)) * 34          # hops twice per loop
    sway = math.sin(t) * 26                 # leans left and right
    squash = 1 + 0.06 * math.cos(2 * t)     # a little squash on landing
    cx, ground = s / 2 + sway * 0.4, s * 0.86

    # Shadow: smaller while in the air.
    w = 150 - bounce * 1.4
    d.ellipse((cx - w, ground - 16, cx + w, ground + 16), fill=(226, 230, 226))

    # Body: the app's rounded green tile, a little taller than wide.
    bh, bw = 330 * squash, 140 / squash ** 0.5
    bottom = ground - 110 - bounce
    top = bottom - bh
    body = (cx - bw, top, cx + bw, bottom)

    # Legs and shoes, kicking in turn.
    kick = math.sin(t * 2)
    for side, phase in ((-1, kick), (1, -kick)):
        hip = (cx + side * 62, bottom - 20)
        foot = (cx + side * (88 + 35 * phase), ground - 18 - max(0, phase) * 40)
        d.line((hip, foot), fill=GREEN_DARK, width=30)
        d.ellipse((foot[0] - 44 + side * 14, foot[1] - 22, foot[0] + 44 + side * 14, foot[1] + 22), fill=INK)

    # Arms: one up, one down, swapping each beat; round hands. Drawn before the body so they start behind it.
    wave = math.sin(t * 2)
    for side, lift in ((-1, wave), (1, -wave)):
        shoulder = (cx + side * (bw - 20), top + bh * 0.58)
        hand = (shoulder[0] + side * 120, shoulder[1] - 105 * lift)
        d.line((shoulder, hand), fill=GREEN_DARK, width=28)
        d.ellipse((hand[0] - 26, hand[1] - 26, hand[0] + 26, hand[1] + 26), fill=CREAM)

    d.rounded_rectangle(body, radius=80, fill=GREEN)
    d.rounded_rectangle((body[0] + 40, body[1] + 22, body[2] - 40, body[1] + 46), radius=12, fill=(52, 99, 78))

    # Face: eyes look the way it leans, a happy mouth, cheeks.
    look = sway * 0.25
    eye_y = top + bh * 0.33
    for ex in (cx - 56, cx + 56):
        d.ellipse((ex - 32, eye_y - 36, ex + 32, eye_y + 36), fill=WHITE)
        d.ellipse((ex - 15 + look, eye_y - 12, ex + 17 + look, eye_y + 20), fill=INK)
        d.ellipse((ex - 6 + look, eye_y - 6, ex + 4 + look, eye_y + 4), fill=WHITE)
    for chx in (cx - 100, cx + 100):
        d.ellipse((chx - 20, eye_y + 44, chx + 20, eye_y + 66), fill=CHEEK)
    d.chord((cx - 46, eye_y + 22, cx + 46, eye_y + 96), 0, 180, fill=INK)
    d.chord((cx - 22, eye_y + 62, cx + 22, eye_y + 94), 0, 180, fill=CHEEK)
    # The app's "a." on the tummy.
    bx, by = cx - 10, top + bh * 0.76
    d.ellipse((bx - 30, by - 30, bx + 30, by + 30), outline=CREAM, width=14)
    d.line((bx + 27, by - 30, bx + 27, by + 30), fill=CREAM, width=14)
    d.ellipse((bx + 44, by + 16, bx + 60, by + 32), fill=CREAM)

    # Music notes floating up, one on each side, half a loop apart.
    for k, side in ((0, -1), (FRAMES // 2, 1)):
        p = ((i + k) % FRAMES) / FRAMES
        nx = s / 2 + side * (230 + 18 * math.sin(p * 6))
        ny = s * 0.62 - p * 330
        shade = tuple(int(c + (255 - c) * p ** 1.5) for c in NOTE)  # fades as it rises
        d.ellipse((nx - 26, ny - 18, nx + 26, ny + 18), fill=shade)
        d.line((nx + 22, ny, nx + 22, ny - 110), fill=shade, width=10)
        d.line((nx + 22, ny - 110, nx + 62, ny - 80), fill=shade, width=10)
    return img.resize((SIZE, SIZE), Image.LANCZOS)


def main() -> None:
    OUT.mkdir(exist_ok=True)
    frames = [frame(i) for i in range(FRAMES)]
    for i, img in enumerate(frames):
        img.save(OUT / f'frame{i}.bmp')
    if '--preview' in sys.argv:
        target = sys.argv[sys.argv.index('--preview') + 1]
        frames[0].save(target, save_all=True, append_images=frames[1:], duration=130, loop=0)
        sheet = Image.new('RGB', (SIZE * FRAMES, SIZE), WHITE)
        for i, img in enumerate(frames):
            sheet.paste(img, (i * SIZE, 0))
        sheet.save(Path(target).with_suffix('.png'))
    print(f'{FRAMES} frames in {OUT}')


if __name__ == '__main__':
    main()
