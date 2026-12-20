import os
import json
import asyncio
import subprocess
import textwrap
from datetime import datetime
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont
import edge_tts
import requests

# =========================
# 1. CONFIG & ENV
# =========================
TOPIC = os.getenv("TOPIC", "မြန်မာ့ရိုးရာအစားအစာ")
DURATION = int(os.getenv("DURATION", "20"))
ACTION = os.getenv("ACTION", "generate")
GEMINI_KEY = os.getenv("GEMINI_API_KEY", "").strip()
PEXELS_KEY = os.getenv("PEXELS_API_KEY", "").strip()

Path("preview").mkdir(exist_ok=True)
Path("queue").mkdir(exist_ok=True)

# =========================
# 2. MYANMAR TEXT HELPERS
# =========================
def clean_mm_text(text: str) -> str:
    """Replace unsupported symbols like '!' with Myanmar punctuation to avoid missing glyph boxes."""
    replacements = {
        "!": "။",
        "?": "။",
        "…": "။",
    }
    for k, v in replacements.items():
        text = text.replace(k, v)
    return text.strip()

def wrap_mm(text: str, max_chars: int = 18) -> str:
    """Wrap Burmese text safely without cutting inside syllables/words."""
    text = clean_mm_text(text)
    # Split by spaces/phrases first; if a phrase is too long, fall back to textwrap without breaking words
    phrases = text.split()
    lines = []
    current = ""

    for phrase in phrases:
        candidate = f"{current} {phrase}".strip() if current else phrase
        if len(candidate) <= max_chars:
            current = candidate
        else:
            if current:
                lines.append(current)
            # If single phrase is longer than max_chars, keep it intact or split at safe punctuation
            if len(phrase) <= max_chars:
                current = phrase
            else:
                subparts = textwrap.wrap(phrase, width=max_chars, break_long_words=False, break_on_hyphens=False)
                lines.extend(subparts[:-1])
                current = subparts[-1] if subparts else ""
    if current:
        lines.append(current)

    return "\n".join(lines)

# =========================
# 3. SCRIPT GENERATION
# =========================
def gen_script(topic: str):
    topic = topic.strip() or "မြန်မာ့ရိုးရာအစားအစာ"
    title = clean_mm_text(f"{topic} အကြောင်း သိကောင်းစရာ")[:100]
    hook = clean_mm_text(f"{topic} နဲ့ပတ်သက်ပြီး သင်မသိသေးတဲ့ အချက် ၃ ချက် ရှိပါတယ်။")[:140]
    script = clean_mm_text(
        f"{hook} {topic} ဟာ ထင်ထားတာထက် ပိုပြီး စိတ်ဝင်စားဖို့ကောင်းပါတယ်။ အဆုံးထိကြည့်ပေးပါဦးနော်။"
    )

    if GEMINI_KEY:
        try:
            import google.generativeai as genai
            genai.configure(api_key=GEMINI_KEY)
            model = genai.GenerativeModel("gemini-1.5-flash")
            prompt = f"""Write a short vertical video script about '{topic}' in Burmese.
Return strict JSON only:
{{"title":"မြန်မာလို 90 လုံးအောက်","hook":"မြန်မာလို 130 လုံးအောက်","script":"မြန်မာလို ၃ ကြောင်းသာ"}}"""
            r = model.generate_content(prompt)
            raw = r.text.strip()
            if raw.startswith("```"):
                raw = raw.split("```")[1]
                if raw.startswith("json"):
                    raw = raw[4:]
            data = json.loads(raw.strip())
            title = clean_mm_text(data.get("title", title))[:100]
            hook = clean_mm_text(data.get("hook", hook))[:140]
            script = clean_mm_text(data.get("script", script))
        except Exception as e:
            print("Gemini fallback:", e)

    return title, hook, script

# =========================
# 4. COMPLIANCE CHECK
# =========================
def compliance_check(text: str):
    bad_words = [
        "ခိုးယူ", "မူပိုင်ခွင့်ချိုးဖောက်", "လိမ်လည်", "အကြမ်းဖက်", "လိင်ဖော်ပြ",
        "stolen", "copyrighted", "scam", "violence", "explicit"
    ]
    found = [w for w in bad_words if w.lower() in text.lower()]
    return {"passed": len(found) == 0, "issues": found}

# =========================
# 5. TTS (MYANMAR VOICE)
# =========================
async def make_voice(text: str, out_mp3: str):
    communicate = edge_tts.Communicate(text, voice="my-MM-NilarNeural")
    await communicate.save(out_mp3)

# =========================
# 6. BACKGROUND IMAGE
# =========================
def find_font(bold: bool = False):
    candidates = [
        "/usr/share/fonts/truetype/noto/NotoSansMyanmar-Bold.ttf" if bold else "/usr/share/fonts/truetype/noto/NotoSansMyanmar-Regular.ttf",
        "/usr/share/fonts/opentype/noto/NotoSansMyanmar-Bold.ttf" if bold else "/usr/share/fonts/opentype/noto/NotoSansMyanmar-Regular.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf" if bold else "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    ]
    for path in candidates:
        if os.path.exists(path):
            return path
    return None

def make_background(title: str, hook: str, out_png: str):
    W, H = 1080, 1920
    img = Image.new("RGB", (W, H), (15, 23, 42))
    draw = ImageDraw.Draw(img)

    # Subtle vertical gradient effect
    for y in range(H):
        ratio = y / H
        r = int(15 + (30 - 15) * ratio)
        g = int(23 + (41 - 23) * ratio)
        b = int(42 + (59 - 42) * ratio)
        draw.line([(0, y), (W, y)], fill=(r, g, b))

    bold_path = find_font(True)
    reg_path = find_font(False)

    font_title = ImageFont.truetype(bold_path, 72) if bold_path else ImageFont.load_default()
    font_hook = ImageFont.truetype(reg_path, 48) if reg_path else ImageFont.load_default()

    wrapped_title = wrap_mm(title, max_chars=16)
    wrapped_hook = wrap_mm(hook, max_chars=22)

    # Top title
    draw.text((70, 260), wrapped_title, fill=(255, 255, 255), font=font_title, spacing=18)

    # Divider line
    draw.rectangle([(70, 620), (260, 628)], fill=(250, 204, 21))

    # Hook text
    draw.text((70, 690), wrapped_hook, fill=(250, 204, 21), font=font_hook, spacing=16)

    # Footer watermark / label
    font_small = ImageFont.truetype(reg_path, 34) if reg_path else ImageFont.load_default()
    draw.text((70, 1760), "AI Content Studio", fill=(148, 163, 184), font=font_small)

    img.save(out_png)

# =========================
# 7. VIDEO RENDER (FFMPEG)
# =========================
def render_video(bg_png: str, voice_mp3: str, out_mp4: str):
    cmd = [
        "ffmpeg", "-y",
        "-loop", "1", "-i", bg_png,
        "-i", voice_mp3,
        "-c:v", "libx264",
        "-preset", "ultrafast",
        "-tune", "stillimage",
        "-c:a", "aac",
        "-b:a", "128k",
        "-pix_fmt", "yuv420p",
        "-shortest",
        "-vf", "scale=1080:1920",
        out_mp4
    ]
    subprocess.run(cmd, check=True)

# =========================
# 8. PUBLISH PLACEHOLDER
# =========================
def publish_queue():
    queue_files = sorted(Path("queue").glob("*.json"))
    if not queue_files:
        print("No approved items in queue/")
        return
    for qf in queue_files:
        data = json.loads(qf.read_text(encoding="utf-8"))
        print(f"[PUBLISH] Processing {data.get('id')} -> {data.get('title')}")
        # Later: add YouTube / TikTok / Facebook official API upload calls here
        data["status"] = "published_placeholder"
        qf.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")

# =========================
# 9. MAIN
# =========================
def main():
    if ACTION == "publish":
        publish_queue()
        return

    title, hook, script = gen_script(TOPIC)
    print("Title:", title)
    print("Hook:", hook)
    print("Script:", script)

    comp = compliance_check(f"{title} {hook} {script}")
    if not comp["passed"]:
        print("Compliance failed:", comp["issues"])
        return

    stamp = datetime.utcnow().strftime("%Y%m%d_%H%M%S")
    voice_path = "preview/voice.mp3"
    bg_path = "preview/bg.png"
    out_mp4 = f"preview/video_{stamp}.mp4"

    print("Creating voiceover...")
    asyncio.run(make_voice(script, voice_path))

    print("Creating background...")
    make_background(title, hook, bg_path)

    print("Rendering video...")
    render_video(bg_path, voice_path, out_mp4)

    meta = {
        "id": stamp,
        "topic": TOPIC,
        "title": title,
        "hook": hook,
        "script": script,
        "video": out_mp4,
        "duration_requested": DURATION,
        "compliance": comp,
        "status": "pending_approval",
        "platforms": ["youtube", "tiktok", "facebook"],
        "created_at": stamp
    }

    meta_path = f"preview/{stamp}.json"
    with open(meta_path, "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=2)

    print("Done:", out_mp4)

if __name__ == "__main__":
    main()
