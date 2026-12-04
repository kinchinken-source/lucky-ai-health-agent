"""Draw the original Lucky Valley sprites on a 64px grid. Requires Pillow."""
from pathlib import Path

from PIL import Image, ImageDraw

SIZE = 64
FRAMES = 6
POSES = ("idle", "sit", "walk", "run", "sleep", "happy", "pet", "reward")
OUT = Path(__file__).resolve().parents[1] / "frontend/src/assets/valley"

INK = "#23212b"
CREAM = "#fff5d7"
SHADE = "#d8d3be"
WHITE = "#fffbec"
PINK = "#e29382"
MOSS = "#32664c"
GOLD = "#ffca68"


def frame(species: str, pose: str, tick: int) -> Image.Image:
    """All poses reuse the coat, eyes, ears and collar at the same scale."""
    cell = Image.new("RGBA", (SIZE, SIZE))
    draw = ImageDraw.Draw(cell)
    cat = species == "cat"
    coat = "#93563c" if cat else "#363433"
    dark = "#684036" if cat else "#292626"
    highlight = "#ba7d51" if cat else "#56504a"
    sleeping = pose == "sleep"
    seated = pose == "sit"
    moving = pose in ("walk", "run")
    jumping = pose in ("happy", "reward")
    lift = ((0, 2, 5, 6, 3, 0)[tick] if jumping
            else (0, 1, 2, 2, 1, 0)[tick] if moving
            else (0, 0, 1, 1, 0, 0)[tick] if pose in ("idle", "pet")
            else 0)
    dy = (8 if sleeping else 2 if seated else 0) - lift
    dx = (0, -1, 0, 1, 0, 0)[tick] if pose == "pet" else 0

    def poly(shape, fill, x=0, y=0, outline=None):
        draw.polygon([(a + x, b + y) for a, b in shape], fill, outline)

    def box(bounds, fill, x=0, y=0):
        a, b, c, d = bounds
        draw.rectangle((a + x, b + y, c + x, d + y), fill=fill)

    wag = (0, -3, -5, -3, 0, 2)[tick] if not sleeping else 3
    poly([(21, 37), (13, 36), (8, 30), (6, 22 + wag), (2, 24 + wag),
          (3, 33 + wag), (8, 41), (17, 44)], dark, y=dy, outline=INK)
    if cat:
        poly([(2, 24 + wag), (3, 22 + wag), (6, 22 + wag), (7, 27 + wag),
              (4, 28 + wag)], highlight, y=dy)
    else:
        poly([(2, 24 + wag), (3, 21 + wag), (6, 22 + wag), (7, 27 + wag),
              (4, 28 + wag)], SHADE, y=dy, outline=INK)

    if sleeping:
        poly([(9, 44), (15, 36), (24, 33), (39, 35), (47, 41), (52, 48),
              (49, 50), (12, 50)], coat, y=dy, outline=INK)
        poly([(11, 44), (20, 37), (29, 36), (27, 39), (16, 42), (14, 47)],
             highlight, y=dy)
    else:
        stride = ((0, 3, 5, 0, -3, -5) if pose == "walk"
                  else (0, 5, 8, 1, -5, -7) if pose == "run"
                  else (0, 0, 0, 0, 0, 0))[tick]
        bend = -2 if jumping or pose == "run" and tick in (2, 3) else 0
        def leg(hip, foot, ground, fur, sock, short=False):
            top = 45 if short else 41
            poly([(hip - 2, top + 1), (hip + 5, top),
                  (foot + 4, ground - 6), (foot + 6, ground - 3),
                  (foot + 8, ground - 3), (foot + 8, ground),
                  (foot, ground), (foot - 1, ground - 2),
                  (hip - 2, top + 5)], fur, y=dy, outline=INK)
            poly([(foot, ground - 4), (foot + 4, ground - 4),
                  (foot + 5, ground - 2), (foot + 7, ground - 2),
                  (foot + 7, ground - 1), (foot, ground - 1)], sock, y=dy)

        # Place the far paws above and to the right of the near paws.
        # Offsetting the ground line keeps the two pairs readable in a small sprite.
        leg(23, 24 + stride, 53 + bend, dark, SHADE)
        leg(45, 47 - stride, 53 + bend, dark, SHADE)
        body = ([(13, 41), (22, 31), (34, 32), (43, 38), (42, 47),
                 (34, 54), (14, 53), (11, 48)] if seated else
                [(12, 36), (17, 32), (30, 31), (43, 33), (49, 39),
                 (45, 46), (28, 47), (15, 46), (11, 42)])
        poly(body, coat, y=dy, outline=INK)
        poly([(15, 37), (20, 34), (28, 34), (35, 36), (29, 37), (18, 38),
              (16, 43), (14, 41)], highlight, y=dy)
        leg(17, 13 - stride, 57 + bend, coat, CREAM, short=seated)
        leg(39, 36 + stride, 57 + bend, coat, CREAM)
        poly([(34, 35), (42, 36), (47, 39), (45, 42), (47, 44), (43, 44),
              (43, 46), (41, 46), (41, 48), (38, 48), (38, 46), (35, 46),
              (36, 44), (33, 43), (36, 41), (33, 40)], CREAM, y=dy)

    face_y = dy + (10 if sleeping else -1 if moving else 0)
    face_x = dx + (2 if moving or sleeping else 0)
    left_ear = ([(26, 23), (25, 10), (27, 6), (37, 17)] if cat else
                [(27, 25), (23, 23), (20, 19), (20, 14), (23, 11),
                 (30, 9), (34, 10), (36, 15), (32, 21)])
    right_ear = ([(42, 16), (49, 6), (52, 9), (53, 24)] if cat else
                 [(41, 15), (44, 10), (49, 8), (54, 10), (58, 13),
                  (59, 18), (56, 22), (50, 24)])
    for ear in (left_ear, right_ear):
        poly(ear, coat, face_x, face_y, INK)
    poly([(23, 14), (28, 12), (32, 12), (31, 15), (26, 19), (23, 20)],
         highlight, face_x, face_y)
    poly([(45, 13), (49, 10), (53, 12), (56, 15), (53, 15), (49, 17)],
         highlight, face_x, face_y)
    poly([(28, 19), (34, 15), (44, 14), (51, 17), (54, 22), (55, 31),
          (51, 37), (46, 40), (34, 39), (27, 34), (25, 27)],
         coat, face_x, face_y, INK)
    poly([(29, 21), (35, 17), (40, 17), (38, 21), (32, 23), (30, 29),
          (27, 28)], highlight, face_x, face_y)
    poly([(38, 16), (44, 16), (44, 20), (43, 21), (44, 25), (46, 29),
          (50, 30), (52, 33), (51, 35), (47, 38), (38, 38), (34, 36),
          (32, 33), (34, 31), (37, 29), (38, 24)], CREAM, face_x, face_y)
    poly([(34, 34), (38, 32), (46, 32), (49, 34), (47, 37), (38, 37)],
         WHITE, face_x, face_y)
    smiling = pose in ("pet", "happy", "reward")
    for eye in (33, 48):
        if sleeping or tick == 4 and pose in ("sit", "idle"):
            box((eye, 26, eye + 3, 26), INK, face_x, face_y)
        else:
            box((eye, 23, eye + 3, 27), INK, face_x, face_y)
            box((eye + 1, 23, eye + 1, 24), WHITE, face_x, face_y)
    poly([(40, 29), (45, 29), (45, 31), (43, 33), (42, 33), (40, 31)],
         INK, face_x, face_y)
    if smiling:
        box((41, 34, 45, 35), INK, face_x, face_y)
        box((42, 35, 44, 37), PINK, face_x, face_y)
    else:
        box((41, 34, 44, 34), INK, face_x, face_y)
    if cat:
        for x in (28, 50):
            box((x, 31, x + 4, 31), SHADE, face_x, face_y)
    poly([(30, 36), (35, 39), (42, 40), (48, 37), (47, 41), (43, 43),
          (36, 42), (31, 40)], MOSS, face_x, face_y, INK)
    box((41, 40, 43, 43), GOLD, face_x, face_y)

    if pose in ("pet", "reward") and tick not in (0, 5):
        x, y = 15 + tick * 2, 21 - tick * 2
        if pose == "pet":
            poly([(x, y + 2), (x + 2, y), (x + 4, y + 2), (x + 6, y),
                  (x + 8, y + 2), (x + 8, y + 4), (x + 4, y + 8),
                  (x, y + 4)], PINK, outline=INK)
        else:
            poly([(x + 3, y), (x + 4, y + 3), (x + 7, y + 4),
                  (x + 4, y + 5), (x + 3, y + 8), (x + 2, y + 5),
                  (x, y + 4), (x + 2, y + 3)], GOLD)
    if sleeping and tick in (2, 3, 4):
        x, y = 54, 17 - tick
        poly([(x, y), (x + 5, y), (x + 5, y + 1), (x + 2, y + 4),
              (x + 5, y + 4), (x + 5, y + 5), (x, y + 5),
              (x, y + 4), (x + 3, y + 1), (x, y + 1)], CREAM)
    return cell


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    for species in ("dog", "cat"):
        sheet = Image.new("RGBA", (SIZE * FRAMES, SIZE * len(POSES)))
        for row, pose in enumerate(POSES):
            for col in range(FRAMES):
                sheet.alpha_composite(frame(species, pose, col), (col * SIZE, row * SIZE))
        sheet.save(OUT / f"{species}-sprites.png", optimize=True)
    frame("dog", "sit", 0).save(OUT / "lucky-mark.png", optimize=True)


if __name__ == "__main__":
    main()
