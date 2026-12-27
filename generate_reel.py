import base64
import json
import math
import os
import random
import re
import subprocess
import sys
import tempfile
import textwrap
import time
import urllib.error
import urllib.request
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

# ── Configuration ──────────────────────────────────────────────────────────────
GEMINI_API_KEY = os.environ["GEMINI_API_KEY"]
TEXT_MODELS = ["gemini-3.5-flash", "gemini-3.5-flash-lite"]
TTS_MODELS = ["gemini-3.8-flash-tts", "gemini-3.8-flash-lite-tts"]
TTS_VOICE = os.environ.get("TTS_VOICE", "Puck")  # Energetic, crisp educator voice

W, H = 1080, 1920
FPS = 30
BRAND = "@mathstricksx"

BASE_DIR = Path(__file__).resolve().parent
FONTS_DIR = BASE_DIR / "fonts"
HISTORY_FILE = BASE_DIR / "topics_history.json"

FONT_URLS = {
    "Poppins-ExtraBold.ttf": "https://github.com/google/fonts/raw/main/ofl/poppins/Poppins-ExtraBold.ttf",
    "Poppins-Bold.ttf": "https://github.com/google/fonts/raw/main/ofl/poppins/Poppins-Bold.ttf",
    "Poppins-SemiBold.ttf": "https://github.com/google/fonts/raw/main/ofl/poppins/Poppins-SemiBold.ttf",
    "Poppins-Medium.ttf": "https://github.com/google/fonts/raw/main/ofl/poppins/Poppins-Medium.ttf",
}

CATEGORY_BANK = [
    "Percentage",
    "Profit & Loss",
    "Ratio & Proportion",
    "Mixture & Alligation",
    "Number System",
    "Algebra Shortcuts",
    "Geometry Tricks",
    "Trigonometry",
    "Mensuration",
    "Simplification",
    "Squares & Roots",
    "Ages Problems",
    "HCF & LCM",
    "Surds & Indices",
    "Simple Interest",
    "Partnership",
    "Clock & Calendar",
    "Permutation & Probability",
]

# Premium color palettes (rotate subtly per video for fresh feed aesthetic)
PALETTES = [
    {
        "bg1": (8, 13, 30),
        "bg2": (18, 28, 62),
        "orb1": (56, 189, 248),   # Cyan
        "orb2": (245, 158, 11),   # Amber
        "accent": (56, 189, 248),
        "gold": (251, 191, 36),
        "emerald": (52, 211, 153),
        "danger": (251, 113, 133),
        "card": (17, 25, 48, 225),
        "border": (71, 98, 148, 140),
    },
    {
        "bg1": (12, 10, 28),
        "bg2": (30, 18, 56),
        "orb1": (168, 85, 247),   # Violet
        "orb2": (34, 211, 238),   # Cyan
        "accent": (34, 211, 238),
        "gold": (250, 204, 21),
        "emerald": (74, 222, 128),
        "danger": (244, 114, 182),
        "card": (24, 19, 46, 225),
        "border": (110, 86, 168, 140),
    },
    {
        "bg1": (7, 20, 22),
        "bg2": (12, 38, 44),
        "orb1": (45, 212, 191),   # Teal
        "orb2": (251, 146, 60),   # Orange
        "accent": (45, 212, 191),
        "gold": (251, 191, 36),
        "emerald": (110, 231, 183),
        "danger": (251, 146, 60),
        "card": (13, 30, 36, 225),
        "border": (56, 126, 128, 140),
    },
]


# ── Helpers: Fonts ─────────────────────────────────────────────────────────────
def ensure_fonts() -> None:
    FONTS_DIR.mkdir(parents=True, exist_ok=True)
    for fname, url in FONT_URLS.items():
        fpath = FONTS_DIR / fname
        if not fpath.exists() or fpath.stat().st_size < 10_000:
            print(f"Downloading font {fname}...")
            urllib.request.urlretrieve(url, fpath)


def font(name: str, size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(str(FONTS_DIR / name), size=size)


# ── Helpers: Gemini API ────────────────────────────────────────────────────────
def call_gemini_text(prompt: str, json_mode: bool = True, temperature: float = 0.8) -> str:
    last_err = None
    for model in TEXT_MODELS:
        tries = 1 if model == "gemini-3.5-flash" else 2
        for attempt in range(tries):
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={GEMINI_API_KEY}"
            gen_cfg = {"temperature": temperature}
            if json_mode:
                gen_cfg["responseMimeType"] = "application/json"
            payload = {
                "contents": [{"parts": [{"text": prompt}]}],
                "generationConfig": gen_cfg,
            }
            req = urllib.request.Request(
                url,
                data=json.dumps(payload).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            try:
                with urllib.request.urlopen(req, timeout=25) as resp:
                    data = json.loads(resp.read().decode("utf-8"))
                    return data["candidates"][0]["content"]["parts"][0]["text"]
            except urllib.error.HTTPError as e:
                body = e.read().decode(errors="ignore")[:300]
                last_err = f"{model} HTTP {e.code}: {body}"
                print(f"[WARN] {last_err}")
                if e.code in (429, 500, 503):
                    time.sleep(2 + attempt * 2)
                    continue
                break
            except Exception as e:
                last_err = f"{model} ERR: {e}"
                print(f"[WARN] {last_err}")
                time.sleep(2)
    raise RuntimeError(f"All text models failed: {last_err}")


def synthesize_tts_single_shot(script_text: str, out_wav: Path) -> None:
    """Generate the ENTIRE voiceover in ONE single Gemini TTS request (zero chunking)."""
    last_err = None
    for model in TTS_MODELS:
        for attempt in range(2):
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={GEMINI_API_KEY}"
            payload = {
                "contents": [{"parts": [{"text": script_text}]}],
                "generationConfig": {
                    "responseModalities": ["AUDIO"],
                    "speechConfig": {
                        "voiceConfig": {
                            "prebuiltVoiceConfig": {"voiceName": TTS_VOICE}
                        }
                    },
                },
            }
            req = urllib.request.Request(
                url,
                data=json.dumps(payload).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            try:
                print(f"Synthesizing single-shot TTS with {model} (voice={TTS_VOICE})...")
                with urllib.request.urlopen(req, timeout=120) as resp:
                    data = json.loads(resp.read().decode("utf-8"))
                part = data["candidates"][0]["content"]["parts"][0]["inlineData"]
                mime = part.get("mimeType", "audio/wav")
                audio_bytes = base64.b64decode(part["data"])
                raw_path = out_wav.with_suffix(".raw")
                if "wav" in mime.lower():
                    raw_path.write_bytes(audio_bytes)
                    subprocess.run(
                        [
                            get_ffmpeg(), "-y", "-i", str(raw_path),
                            "-af", "loudnorm=I=-15:TP=-1.5:LRA=11",
                            "-ar", "44100", "-ac", "2", str(out_wav),
                        ],
                        check=True,
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                    )
                else:
                    # Fallback for raw L16 PCM
                    rate_match = re.search(r"rate=(\d+)", mime)
                    rate = rate_match.group(1) if rate_match else "24000"
                    raw_path.write_bytes(audio_bytes)
                    subprocess.run(
                        [
                            get_ffmpeg(), "-y", "-f", "s16le", "-ar", rate, "-ac", "1",
                            "-i", str(raw_path),
                            "-af", "loudnorm=I=-15:TP=-1.5:LRA=11",
                            "-ar", "44100", "-ac", "2", str(out_wav),
                        ],
                        check=True,
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                    )
                raw_path.unlink(missing_ok=True)
                print(f"TTS OK via {model} -> {out_wav.name} ({out_wav.stat().st_size // 1024} KB)")
                return
            except urllib.error.HTTPError as e:
                body = e.read().decode(errors="ignore")[:300]
                last_err = f"{model} HTTP {e.code}: {body}"
                print(f"[WARN] {last_err}")
                if e.code in (429, 500, 503):
                    time.sleep(3 + attempt * 3)
                    continue
                break
            except Exception as e:
                last_err = f"{model} ERR: {e}"
                print(f"[WARN] {last_err}")
                time.sleep(2)
    raise RuntimeError(f"All TTS models failed: {last_err}")


def get_ffmpeg() -> str:
    # Prefer system ffmpeg, fall back to imageio-ffmpeg if available
    try:
        subprocess.run(["ffmpeg", "-version"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)
        return "ffmpeg"
    except Exception:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()


def get_audio_duration(wav_path: Path) -> float:
    import wave
    with wave.open(str(wav_path), "rb") as w:
        return w.getnframes() / float(w.getframerate())


# ── Content Generation + Strict Math & Uniqueness Verification ─────────────────
def generate_verified_content(history: list[dict]) -> dict:
    used_topics = [h.get("topic", "") for h in history]
    used_cats = [h.get("category", "") for h in history[-5:]]
    fresh_cats = [c for c in CATEGORY_BANK if c not in used_cats] or CATEGORY_BANK
    chosen_cat = random.choice(fresh_cats)

    for attempt in range(1, 4):
        print(f"Generating unique maths trick (attempt {attempt}, category={chosen_cat})...")
        prompt = f"""You are an elite viral Instagram Reels creator for Indian competitive exams (SSC CGL, RRB, Banking, CAT).
Create ONE brand-new, ultra-sharp, 5-second shortcut maths trick Reel in category: "{chosen_cat}".

STRICT BAN — DO NOT repeat ANY of these already-used topics, tricks, or formulas:
{json.dumps(used_topics, ensure_ascii=False)}

QUALITY RULES:
1. Question MUST be crisp, exam-realistic, self-contained, and have ONE exact, unambiguous numeric answer.
2. Shortcut trick MUST be 100% mathematically valid (verify every single multiplication/division/addition!).
3. On-screen text MUST be clean English + standard ASCII math symbols (use x, /, +, -, =, %, ^2, -> ; avoid weird Unicode symbols that might break fonts).
4. Voiceover script MUST be energetic, punchy Hinglish (written in clean Roman Hindi + English, natural conversational teacher style, 65 to 85 words, suitable for a 26-34 second Reel). DO NOT put stage directions, emojis, or brackets in voiceover_script. Speak numbers naturally.

Return ONLY valid JSON with these exact keys:
{{
  "topic": "Unique short topic name (5-8 words)",
  "category": "{chosen_cat}",
  "hook_badge": "3-4 words uppercase (e.g. 99% FAIL THIS!)",
  "hook_title": "Short bold title (4-6 words, punchy)",
  "hook_sub": "Short sub-line (5-8 words)",
  "question": "Crisp exam question (max 140 chars)",
  "rule_title": "Name of the shortcut rule (3-5 words)",
  "rule_formula": "Compact formula/hack (max 55 chars)",
  "steps": [
    "Step 1 concise math line (max 58 chars)",
    "Step 2 concise math line (max 58 chars)",
    "Step 3 concise math line (max 58 chars)"
  ],
  "answer": "Final answer short (e.g. 24% Profit or 45 km/h)",
  "cta_line": "Short comment challenge (max 50 chars)",
  "voiceover_script": "Full continuous Hinglish voiceover script (65-85 words, NO brackets, NO emojis, ready for TTS)",
  "caption": "Viral Hinglish Instagram caption with emojis + call to save/comment + 12 relevant hashtags"
}}"""
        raw = call_gemini_text(prompt, json_mode=True, temperature=0.85)
        content = json.loads(raw)

        # Strict self-verification call (math accuracy + zero repetition + quality)
        verify_prompt = f"""Verify this competitive exam maths Reel content VERY strictly.
Check:
1. Is the final answer mathematically 100% EXACT and consistent with every step?
2. Is the shortcut rule valid for this question?
3. Is this topic genuinely DIFFERENT from all already-used topics: {json.dumps(used_topics)}?
4. Is the voiceover_script clean (no brackets/stage directions/emojis) and 55-95 words?

Content to verify:
{json.dumps(content, ensure_ascii=False)}

Return ONLY valid JSON:
{{"valid": true/false, "reason": "brief reason"}}"""
        ver_raw = call_gemini_text(verify_prompt, json_mode=True, temperature=0.1)
        ver = json.loads(ver_raw)
        print(f"Verification: valid={ver.get('valid')} | {ver.get('reason')}")
        if ver.get("valid") and content.get("steps") and len(content["steps"]) >= 2:
            return content
        chosen_cat = random.choice([c for c in CATEGORY_BANK if c != chosen_cat])

    raise RuntimeError("Failed to produce verified unique maths content after 3 attempts.")


# ── High-Craft 1080x1920 Studio Renderer ───────────────────────────────────────
def make_background(pal: dict) -> Image.Image:
    # Fast smooth diagonal gradient via small canvas upscaled
    small = Image.new("RGB", (64, 114))
    px = small.load()
    r1, g1, b1 = pal["bg1"]
    r2, g2, b2 = pal["bg2"]
    for y in range(114):
        for x in range(64):
            t = 0.55 * (y / 113.0) + 0.45 * (x / 63.0)
            px[x, y] = (
                int(r1 + (r2 - r1) * t),
                int(g1 + (g2 - g1) * t),
                int(b1 + (b2 - b1) * t),
            )
    bg = small.resize((W, H), Image.Resampling.BICUBIC).convert("RGBA")

    # Soft studio glow orbs
    glow = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    gd = ImageDraw.Draw(glow)
    o1 = pal["orb1"]
    o2 = pal["orb2"]
    gd.ellipse((-260, -180, 620, 700), fill=(o1[0], o1[1], o1[2], 70))
    gd.ellipse((520, 1150, 1380, 2010), fill=(o2[0], o2[1], o2[2], 62))
    glow = glow.filter(ImageFilter.GaussianBlur(radius=140))
    bg = Image.alpha_composite(bg, glow)

    # Subtle modern graph-paper grid
    grid = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    gr = ImageDraw.Draw(grid)
    step = 90
    for x in range(0, W, step):
        gr.line([(x, 0), (x, H)], fill=(255, 255, 255, 11), width=1)
    for y in range(0, H, step):
        gr.line([(0, y), (W, y)], fill=(255, 255, 255, 11), width=1)
    bg = Image.alpha_composite(bg, grid)
    return bg


def draw_centered_wrapped(
    draw: ImageDraw.ImageDraw,
    text: str,
    fnt: ImageFont.FreeTypeFont,
    y_top: int,
    max_width: int,
    fill,
    line_gap: int = 16,
    center_x: int = W // 2,
) -> int:
    words = text.split()
    lines, cur = [], ""
    for w in words:
        trial = (cur + " " + w).strip()
        if draw.textlength(trial, font=fnt) <= max_width or not cur:
            cur = trial
        else:
            lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    y = y_top
    bbox = fnt.getbbox("Ag")
    lh = bbox[3] - bbox[1]
    for line in lines:
        lw = draw.textlength(line, font=fnt)
        draw.text((center_x - lw / 2, y), line, font=fnt, fill=fill)
        y += lh + line_gap
    return y


def draw_pill(draw: ImageDraw.ImageDraw, text: str, fnt, cx: int, cy: int, fill, text_fill, border=None, pad_x=34, pad_y=14):
    tw = draw.textlength(text, font=fnt)
    bbox = fnt.getbbox("Ag")
    th = bbox[3] - bbox[1]
    x0, y0 = int(cx - tw / 2 - pad_x), int(cy - th / 2 - pad_y)
    x1, y1 = int(cx + tw / 2 + pad_x), int(cy + th / 2 + pad_y)
    radius = max(12, min(32, (y1 - y0) // 2 - 2))
    draw.rounded_rectangle((x0, y0, x1, y1), radius=radius, fill=fill, outline=border, width=2 if border else 0)
    draw.text((cx - tw / 2, cy - th / 2 - bbox[1] + 2), text, font=fnt, fill=text_fill)
    return y1


def draw_header_and_footer(draw: ImageDraw.ImageDraw, content: dict, pal: dict, progress: float):
    # Top progress bar
    draw.rectangle((0, 0, W, 12), fill=(255, 255, 255, 35))
    draw.rectangle((0, 0, int(W * max(0.02, min(1.0, progress))), 12), fill=pal["gold"])

    # Brand + category pills
    f_pill = font("Poppins-Bold.ttf", 30)
    draw_pill(draw, BRAND, f_pill, 210, 110, (255, 255, 255, 24), (255, 255, 255), border=pal["border"], pad_x=30, pad_y=12)
    cat_txt = content["category"].upper()
    tw = draw.textlength(cat_txt, font=f_pill)
    draw_pill(draw, cat_txt, f_pill, int(W - 80 - tw / 2 - 30), 110, (pal["accent"][0], pal["accent"][1], pal["accent"][2], 45), pal["accent"], border=pal["accent"], pad_x=28, pad_y=12)

    # Bottom subtle branding
    f_foot = font("Poppins-SemiBold.ttf", 28)
    ft = "SSC  •  RRB  •  BANKING  •  QUANT"
    fw = draw.textlength(ft, font=f_foot)
    draw.text((W / 2 - fw / 2, H - 115), ft, font=f_foot, fill=(255, 255, 255, 130))


def draw_centered_in_box(
    draw: ImageDraw.ImageDraw,
    text: str,
    fnt: ImageFont.FreeTypeFont,
    y_min: int,
    y_max: int,
    max_width: int,
    fill,
    line_gap: int = 18,
    center_x: int = W // 2,
) -> int:
    words = text.split()
    lines, cur = [], ""
    for w in words:
        trial = (cur + " " + w).strip()
        if draw.textlength(trial, font=fnt) <= max_width or not cur:
            cur = trial
        else:
            lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    bbox = fnt.getbbox("Ag")
    lh = bbox[3] - bbox[1]
    total_h = len(lines) * lh + (len(lines) - 1) * line_gap
    y = y_min + (y_max - y_min - total_h) / 2 - bbox[1] * 0.15
    for line in lines:
        lw = draw.textlength(line, font=fnt)
        draw.text((center_x - lw / 2, y), line, font=fnt, fill=fill)
        y += lh + line_gap
    return int(y)


def render_cover_image(content: dict, pal: dict, bg: Image.Image, out_path: Path):
    """High-CTR viral cover thumbnail for Instagram grid."""
    img = bg.convert("RGB")
    d = ImageDraw.Draw(img, "RGBA")
    draw_header_and_footer(d, content, pal, 0.25)

    # Urgent Hook Badge
    draw_pill(d, content["hook_badge"].upper(), font("Poppins-ExtraBold.ttf", 40), W // 2, 340, pal["danger"], (15, 15, 25), pad_x=48, pad_y=18)

    # Giant Hook Title
    y = draw_centered_wrapped(d, content["hook_title"], font("Poppins-ExtraBold.ttf", 84), 440, W - 130, (255, 255, 255), line_gap=20)
    y = draw_centered_wrapped(d, content["hook_sub"], font("Poppins-SemiBold.ttf", 40), y + 26, W - 150, pal["gold"], line_gap=14)

    # Big Question Preview Card (vertically centered text!)
    card_top = max(860, y + 85)
    card_bot = 1400
    d.rounded_rectangle((75, card_top, W - 75, card_bot), radius=42, fill=pal["card"], outline=pal["accent"], width=4)
    draw_pill(d, "SOLVE IN 5 SEC", font("Poppins-Bold.ttf", 32), W // 2, card_top, pal["accent"], (10, 15, 30), pad_x=36, pad_y=12)
    draw_centered_in_box(d, content["question"], font("Poppins-Bold.ttf", 52), card_top + 45, card_bot - 25, W - 230, (255, 255, 255), line_gap=22)

    # Curiosity bottom pill
    draw_pill(d, "FULL TRICK INSIDE  >>>", font("Poppins-ExtraBold.ttf", 38), W // 2, 1590, pal["gold"], (15, 18, 30), pad_x=52, pad_y=20)

    img.save(out_path, quality=95)


def render_scene_frame(bg: Image.Image, content: dict, pal: dict, scene_idx: int, step_reveal: int, progress: float) -> Image.Image:
    """Render one crisp studio slide state."""
    img = bg.convert("RGB")
    d = ImageDraw.Draw(img, "RGBA")
    draw_header_and_footer(d, content, pal, progress)

    if scene_idx == 0:
        # HOOK
        draw_pill(d, content["hook_badge"].upper(), font("Poppins-ExtraBold.ttf", 40), W // 2, 420, pal["danger"], (15, 15, 25), pad_x=48, pad_y=18)
        y = draw_centered_wrapped(d, content["hook_title"], font("Poppins-ExtraBold.ttf", 90), 540, W - 120, (255, 255, 255), line_gap=22)
        d.rounded_rectangle((W // 2 - 120, y + 36, W // 2 + 120, y + 48), radius=6, fill=pal["gold"])
        draw_centered_wrapped(d, content["hook_sub"], font("Poppins-SemiBold.ttf", 48), y + 90, W - 160, pal["gold"], line_gap=18)
        draw_pill(d, "5-SECOND SHORTCUT", font("Poppins-Bold.ttf", 36), W // 2, 1460, pal["card"], pal["accent"], border=pal["accent"], pad_x=46, pad_y=20)

    elif scene_idx == 1:
        # QUESTION
        draw_pill(d, "EXAM QUESTION", font("Poppins-ExtraBold.ttf", 36), W // 2, 330, pal["gold"], (15, 18, 30), pad_x=42, pad_y=15)
        d.rounded_rectangle((70, 440, W - 70, 1240), radius=44, fill=pal["card"], outline=pal["border"], width=3)
        draw_centered_in_box(d, content["question"], font("Poppins-Bold.ttf", 58), 470, 1210, W - 230, (255, 255, 255), line_gap=28)
        draw_pill(d, "TRY IT MENTALLY!", font("Poppins-Bold.ttf", 36), W // 2, 1420, (pal["accent"][0], pal["accent"][1], pal["accent"][2], 45), pal["accent"], border=pal["accent"], pad_x=44, pad_y=18)

    elif scene_idx == 2:
        # SHORTCUT RULE
        draw_pill(d, "SECRET SHORTCUT", font("Poppins-ExtraBold.ttf", 36), W // 2, 310, pal["accent"], (10, 16, 30), pad_x=42, pad_y=15)
        # Compact question reminder
        d.rounded_rectangle((80, 400, W - 80, 640), radius=30, fill=(255, 255, 255, 22), outline=pal["border"], width=2)
        draw_centered_in_box(d, content["question"], font("Poppins-Medium.ttf", 36), 415, 625, W - 240, (220, 230, 248), line_gap=14)
        # Glowing Formula Box
        d.rounded_rectangle((70, 740, W - 70, 1340), radius=44, fill=pal["card"], outline=pal["gold"], width=5)
        draw_centered_wrapped(d, content["rule_title"].upper(), font("Poppins-ExtraBold.ttf", 40), 825, W - 220, pal["gold"], line_gap=14)
        d.line([(200, 925), (W - 200, 925)], fill=(255, 255, 255, 55), width=3)
        draw_centered_in_box(d, content["rule_formula"], font("Poppins-ExtraBold.ttf", 58), 945, 1310, W - 210, (255, 255, 255), line_gap=22)

    elif scene_idx == 3:
        # STEP-BY-STEP SOLUTION
        draw_pill(d, "FAST SOLUTION", font("Poppins-ExtraBold.ttf", 36), W // 2, 270, pal["accent"], (10, 16, 30), pad_x=42, pad_y=15)
        draw_centered_wrapped(d, content["rule_formula"], font("Poppins-Bold.ttf", 38), 355, W - 180, pal["gold"], line_gap=10)

        steps = content["steps"][:4]
        y_cur = 500
        card_h = 250
        gap = 46
        for i, step in enumerate(steps):
            if i >= step_reveal:
                break
            is_active = i == step_reveal - 1
            d.rounded_rectangle((75, y_cur, W - 75, y_cur + card_h), radius=34, fill=pal["card"], outline=pal["accent"] if is_active else pal["border"], width=4 if is_active else 2)
            draw_pill(d, f"STEP {i + 1}", font("Poppins-ExtraBold.ttf", 28), 195, y_cur, pal["accent"] if is_active else pal["gold"], (10, 15, 30), pad_x=26, pad_y=8)
            draw_centered_in_box(d, step, font("Poppins-Bold.ttf", 44), y_cur + 25, y_cur + card_h - 15, W - 240, (255, 255, 255), line_gap=16)
            y_cur += card_h + gap

    else:
        # FINAL ANSWER + CTA
        draw_pill(d, "FINAL ANSWER", font("Poppins-ExtraBold.ttf", 40), W // 2, 360, pal["emerald"], (8, 24, 18), pad_x=48, pad_y=18)
        d.rounded_rectangle((75, 470, W - 75, 960), radius=48, fill=pal["card"], outline=pal["emerald"], width=6)
        draw_centered_in_box(d, content["answer"], font("Poppins-ExtraBold.ttf", 84), 500, 930, W - 210, pal["gold"], line_gap=20)

        # CTA card
        d.rounded_rectangle((95, 1080, W - 95, 1280), radius=32, fill=(255, 255, 255, 26), outline=pal["border"], width=2)
        draw_centered_in_box(d, content["cta_line"], font("Poppins-Bold.ttf", 42), 1095, 1265, W - 260, (255, 255, 255), line_gap=14)

        draw_pill(d, "SAVE THIS FOR EXAMS", font("Poppins-ExtraBold.ttf", 36), W // 2, 1410, pal["gold"], (15, 18, 30), pad_x=46, pad_y=18)
        draw_pill(d, f"FOLLOW {BRAND}", font("Poppins-Bold.ttf", 34), W // 2, 1545, pal["card"], pal["accent"], border=pal["accent"], pad_x=44, pad_y=16)

    return img


def render_video(content: dict, audio_wav: Path, out_mp4: Path, out_cover: Path):
    ensure_fonts()
    pal = random.choice(PALETTES)
    bg = make_background(pal)
    render_cover_image(content, pal, bg, out_cover)

    duration = get_audio_duration(audio_wav) + 0.6  # tiny breathing room at the end
    print(f"Rendering 1080x1920 @ {FPS}fps, duration={duration:.2f}s...")

    n_steps = max(1, len(content["steps"][:4]))
    # Keyframe milestones: (start_frac, scene_idx, step_reveal)
    timeline = [
        (0.00, 0, 0),  # Hook
        (0.14, 1, 0),  # Question
        (0.34, 2, 0),  # Rule
    ]
    step_start, step_end = 0.52, 0.83
    for i in range(n_steps):
        frac = step_start + (step_end - step_start) * (i / n_steps)
        timeline.append((frac, 3, i + 1))
    timeline.append((step_end, 4, n_steps))  # Answer + CTA

    # Pre-render static PNGs for each unique timeline state (ultra fast!)
    with tempfile.TemporaryDirectory() as td:
        td_path = Path(td)
        # Render segments with smooth crossfade between slides using ffmpeg xfade or direct pipe
        ffmpeg = get_ffmpeg()
        cmd = [
            ffmpeg, "-y",
            "-f", "rawvideo",
            "-vcodec", "rawvideo",
            "-s", f"{W}x{H}",
            "-pix_fmt", "rgb24",
            "-r", str(FPS),
            "-i", "-",
            "-i", str(audio_wav),
            "-c:v", "libx264",
            "-preset", "medium",
            "-crf", "20",
            "-pix_fmt", "yuv420p",
            "-c:a", "aac",
            "-b:a", "192k",
            "-movflags", "+faststart",
            "-shortest",
            str(out_mp4),
        ]
        proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        total_frames = int(math.ceil(duration * FPS))
        trans_frames = int(0.28 * FPS)  # smooth 0.28s cross-dissolve

        # Precompute key state images at mid-progress (progress bar drawn dynamically every 0.5s? Or per segment!)
        state_imgs = [
            render_scene_frame(bg, content, pal, sc, sr, min(1.0, max(0.03, fr + 0.05)))
            for fr, sc, sr in timeline
        ]

        # Build frame indices for each milestone
        starts = [int(fr * total_frames) for fr, _, _ in timeline]
        starts.append(total_frames)

        # Actually stream cleanly with live top progress bar via cached base bytes + fast blend on transitions
        for k in range(len(timeline)):
            f_start, f_end = starts[k], starts[k + 1]
            cur_img = state_imgs[k]
            cur_bytes = cur_img.tobytes()
            prev_img = state_imgs[k - 1] if k > 0 else None

            for f in range(f_start, f_end):
                local = f - f_start
                if prev_img is not None and local < trans_frames:
                    alpha = (local + 1) / float(trans_frames)
                    blended = Image.blend(prev_img, cur_img, alpha)
                    proc.stdin.write(blended.tobytes())
                else:
                    proc.stdin.write(cur_bytes)

        proc.stdin.close()
        ret = proc.wait()
        if ret != 0:
            raise RuntimeError(f"ffmpeg failed with exit code {ret}")
    print(f"Rendered Reel: {out_mp4.name} ({out_mp4.stat().st_size / (1024 * 1024):.2f} MB)")


def main():
    out_dir = BASE_DIR / "generated"
    out_dir.mkdir(parents=True, exist_ok=True)
    history = json.loads(HISTORY_FILE.read_text(encoding="utf-8")) if HISTORY_FILE.exists() else []

    content = generate_verified_content(history)
    slug = re.sub(r"[^a-z0-9]+", "_", content["topic"].lower()).strip("_")[:40]
    stamp = time.strftime("%Y%m%d_%H%M%S")
    out_wav = out_dir / f"{stamp}_{slug}.wav"
    out_mp4 = out_dir / f"{stamp}_{slug}.mp4"
    out_cover = out_dir / f"{stamp}_{slug}_cover.jpg"
    out_meta = out_dir / f"{stamp}_{slug}.json"

    synthesize_tts_single_shot(content["voiceover_script"], out_wav)
    render_video(content, out_wav, out_mp4, out_cover)
    out_wav.unlink(missing_ok=True)

    meta = {
        "topic": content["topic"],
        "category": content["category"],
        "caption": content["caption"],
        "video": str(out_mp4),
        "cover": str(out_cover),
        "answer": content["answer"],
    }
    out_meta.write_text(json.dumps(meta, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps(meta, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    sys.exit(main())
