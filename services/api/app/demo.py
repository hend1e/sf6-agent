"""Generate a small, original training visualization with labeled example events."""

import math
from functools import lru_cache
from pathlib import Path

import imageio_ffmpeg as video
from PIL import Image, ImageDraw, ImageFont

DEMO_EVENTS = [
    (2.25, "anti_air", "mistake", "failure", "对手跳入，地面动作来不及收回。"),
    (5.50, "throw_tech", "good", "failure", "选择防守，结果被投。保留这个判断。"),
    (9.00, "anti_air", "mistake", "success", "起跳后反应偏晚，对手落点偏远。"),
    (12.25, "punish", "good", "success", "防住后及时确反。"),
    (15.75, "anti_air", "good", "success", "观察到起跳后及时对空。"),
    (19.25, "corner", "mistake", "failure", "连续后退，进入版边。"),
    (22.00, "anti_air", "mistake", "failure", "起跳前已有地面动作，错过对空窗口。"),
]


def examples(retest=False):
    result = []
    for second, rule, decision, outcome, note in DEMO_EVENTS:
        if retest and decision == "mistake" and second < 20:
            decision, outcome, note = "good", "success", "复测示例中这一处已及时调整。"
        result.append(
            {
                "frame": round(30 * second),
                "rule_id": rule,
                "decision": decision,
                "outcome": outcome,
                "note": note,
                "source": "demo",
            }
        )
    return result


@lru_cache
def font(size):
    return ImageFont.load_default(size=size)


def draw_figure(draw, x, y, facing, color, reach, jump):
    def point(dx, dy):
        return (round(x + facing * dx), round(y + dy))

    def line(points, width, fill):
        draw.line([point(*p) for p in points], fill=fill, width=width, joint="curve")

    shadow = "#14151d"
    line([(-8, -78), (-47, -41), (-64, -4), (-40, -4)], 18, shadow)
    line(
        [(8, -78), (43, -53), (36 + jump * 49, -7 - jump * 54), (60 + jump * 49, -7 - jump * 54)],
        18,
        color,
    )
    line([(-9, -82), (0, -129), (12, -149)], 42, shadow)
    line([(8, -75), (5, -124), (13, -141)], 28, color)
    line([(-19, -133), (-42, -105), (-13, -155)], 14, color)
    line(
        [(12, -136), (42 + reach * 26, -109 - reach * 28), (46 + reach * 67, -148 - reach * 13)],
        15,
        color,
    )
    draw.ellipse([x - 15, y - 184, x + 22, y - 147], fill=color)
    line([(4, -170), (23, -170)], 5, shadow)


def make_demo(path: Path, retest=False):
    width, height = 960, 540
    base = Image.new("RGB", (width, height), "#17191e")
    canvas = ImageDraw.Draw(base)
    for y in range(height):
        k = math.exp(-(((y - 335) / 155) ** 2))
        canvas.line((0, y, width, y), fill=(int(27 + 22 * k), int(29 + 22 * k), int(36 + 24 * k)))
    for x in range(0, width, 48):
        canvas.line((x, 0, x, 410), fill="#383b44")
        canvas.line((x, 410, 480 + (x - 480) * 1.9, height), fill="#454751")
    for y in range(26, 411, 48):
        canvas.line((0, y, width, y), fill="#393c45")
    for y in [410, 425, 450, 488, 536]:
        canvas.line((0, y, width, y), fill="#494b54")
    canvas.line((480, 95, 480, 410), fill="#686a72", width=2)
    canvas.text((480, 220), "TRAINING", font=font(108), anchor="mm", fill="#42454f")
    canvas.text(
        (480, 286), "R E P L A Y    /    S I M U L A T I O N", font=font(18), anchor="mm", fill="#696c76"
    )
    colors = ["#d5fc47", "#ff745b"]
    writer = video.write_frames(
        str(path),
        (width, height),
        fps=30,
        codec="libx264",
        quality=7,
        macro_block_size=1,
        output_params=["-preset", "veryfast", "-threads", "2", "-movflags", "+faststart"],
    )
    writer.send(None)
    try:
        for n in range(720):
            t = n / 30
            frame = base.copy()
            d = ImageDraw.Draw(frame)
            moment, rule, decision, _, _ = min(DEMO_EVENTS, key=lambda e: abs(e[0] - t))
            dt = t - moment
            leap = max(0, math.cos(dt * 3)) if abs(dt) < 0.52 and rule == "anti_air" else 0
            strike = max(0, 1 - abs(dt) * 4)
            for i, color in enumerate(colors):
                left = 46 if i == 0 else 533
                d.rectangle((left, 48, left + 381, 64), fill="#101116")
                health = 1 - (0.06 if retest else 0.09) * sum(
                    1 for e in DEMO_EVENTS if e[0] < t and (e[2] == "mistake") == (i == 0)
                )
                d.rectangle((left, 48, left + round(381 * health), 64), fill=color)
                d.text(
                    (left, 19), "P1  /  TRAINING" if i == 0 else "P2  /  CPU", font=font(17), fill=color
                )
                x = 480 + (1 if i else -1) * (136 + 30 * math.sin(t * 2.3) - 66 * strike)
                d.ellipse((x - 74, 400, x + 74, 423), fill="#202027")
                draw_figure(
                    d,
                    x,
                    410 + 3 * math.sin(t * 7 + i) - i * leap * 123,
                    1 if i == 0 else -1,
                    color,
                    strike * (1 if i or retest or decision == "good" else 0),
                    i * leap,
                )
            d.text((480, 48), str(99 - int(t)), font=font(41), anchor="mm", fill="#ffffff")
            d.text((44, 493), f"FRAME  {n:04d}", font=font(17), fill="#d5d6d9")
            d.text(
                (914, 493), "RETEST" if retest else "DEMO", font=font(17), anchor="ra", fill="#d5d6d9"
            )
            writer.send(frame.tobytes())
    finally:
        writer.close()
