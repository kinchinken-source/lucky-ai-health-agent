"""Create the documentation media from the synthetic Valley browser captures."""
import argparse
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

SCREENSHOTS = {
    "01-home": "home",
    "05-health": "health",
    "06-chat": "chat",
    "08-plan": "plan",
    "09-evidence": "evidence",
    "12-shop": "shop",
    "13-travel": "travel",
    "14-mobile": "mobile",
}

SEQUENCE = (
    ("01-home", 2350, "伙伴小屋"),
    ("02-pet", 250, "轻拍 Lucky"),
    *((f"02-pet-{i}", 230, "轻拍 Lucky") for i in range(1, 5)),
    ("03-run", 1420, "在山谷里跑两步"),
    ("04-log-entry", 2350, "录入今天的健康记录"),
    ("05-health", 2470, "保存步数、活动和睡眠"),
    ("06-chat", 3050, "请 Lucky 查询已录入的记录"),
    ("07-goal", 2480, "提出一个七日活动目标"),
    ("08-plan", 3140, "检查七日草稿，等待本人确认"),
    ("09-evidence", 4010, "查看证据、来源范围和适用人群"),
    ("10-execution", 3110, "人工审批后记录实际执行"),
    ("11-next-cycle", 3180, "复盘后生成下一周期候选"),
    ("14-mobile", 2230, "同一流程也可在手机查看"),
)


def verify_glyphs(font: ImageFont.FreeTypeFont) -> None:
    text = "Lucky Valley · 合成环境实录" + "".join(caption for _, _, caption in SEQUENCE)
    missing = bytes(font.getmask("\U0010ffff"))
    unsupported = sorted({char for char in text if not char.isspace() and bytes(font.getmask(char)) == missing})
    if unsupported:
        raise ValueError("The caption font is missing: " + ", ".join(unsupported))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("captures", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--font", type=Path, required=True, help="A local font supporting Chinese and Latin glyphs")
    parser.add_argument("--font-index", type=int, default=0, help="Face index when using a font collection")
    args = parser.parse_args()
    font = ImageFont.truetype(str(args.font), 20, index=args.font_index)
    verify_glyphs(font)
    args.output.mkdir(parents=True, exist_ok=True)
    for source, name in SCREENSHOTS.items():
        image = Image.open(args.captures / f"{source}.png").convert("RGB")
        image.save(args.output / f"{name}.webp", quality=88, method=6)

    frames = []
    durations = []
    for source, duration, text in SEQUENCE:
        image = Image.open(args.captures / f"{source}.png").convert("RGB")
        image.thumbnail((1040, 730), Image.Resampling.LANCZOS)
        frame = Image.new("RGB", (1040, 770), "#f7ecd3")
        frame.paste(image, ((1040 - image.width) // 2, (730 - image.height) // 2))
        draw = ImageDraw.Draw(frame)
        draw.rectangle((0, 728, 1039, 769), fill="#482f21")
        draw.text((20, 749), f"Lucky Valley  ·  {text}", fill="#fff0cc", font=font, anchor="lm")
        draw.text((1018, 749), "合成环境实录", fill="#ffcb71", font=font, anchor="rm")
        frames.append(frame.quantize(colors=192))
        durations.append(duration)

    frames[0].save(
        args.output / "workflow.gif", save_all=True, append_images=frames[1:],
        duration=durations, loop=0, optimize=True, disposal=1,
    )
    print(f"{sum(durations) / 1000:.2f} seconds")


if __name__ == "__main__":
    main()
