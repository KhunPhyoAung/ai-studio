import os
import re
import json
import math
import asyncio
import subprocess
import textwrap
import urllib.parse
from datetime import datetime
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont, ImageFilter
import edge_tts
import requests

# =========================
# 1. CONFIG
# =========================
TOPIC = os.getenv("TOPIC", "ရှေးခေတ်သိုင်းပညာရှင်၏ ကံကြမ္မာ").strip()
STYLE = os.getenv("STYLE", "wuxia").strip().lower()
DURATION = int(os.getenv("DURATION", "120"))
ACTION = os.getenv("ACTION", "generate").strip()
CUSTOM_SCRIPT = os.getenv("SCRIPT", "").strip()
GEMINI_KEY = os.getenv("GEMINI_API_KEY", "").strip()
HF_TOKEN = os.getenv("HF_TOKEN", "").strip()
PEXELS_KEY = os.getenv("PEXELS_API_KEY", "").strip()

Path("preview").mkdir(exist_ok=True)
Path("queue").mkdir(exist_ok=True)
Path("temp").mkdir(exist_ok=True)

STYLE_MAP = {
    "wuxia": {
        "voice": "my-MM-ThihaNeural",
        "base_prompt": "ancient Chinese wuxia martial arts costume drama, cinematic lighting, misty mountains, flowing robes, epic sword fight, 9:16 vertical, film still, highly detailed",
        "colors": [(8, 20, 30), (25, 65, 85), (200, 220, 240)],
    },
    "anime": {
        "voice": "my-MM-ThihaNeural",
        "base_prompt": "dynamic anime action scene, 2D anime style, glowing energy effects, lightning and fire, dramatic pose, cinematic composition, 9:16 vertical, anime screenshot",
        "colors": [(18, 8, 38), (75, 20, 120), (255, 180, 60)],
    },
    "ghost_radio": {
        "voice": "my-MM-NilarNeural",
        "base_prompt": "dark horror night forest, eerie fog, abandoned radio station, cinematic horror atmosphere, dark blue tones, 9:16 vertical, realistic",
        "colors": [(4, 10, 12), (15, 35, 38), (130, 200, 180)],
    },
}

VISUAL_VARIATIONS = [
    "wide establishing shot, dramatic sky, moon",
    "close-up character portrait, intense eyes",
    "dynamic action pose, flying sparks and energy",
    "mysterious silhouette in heavy fog",
    "weapon clash close-up, motion blur",
    "emotional dramatic moment, rain and lightning",
    "epic landscape with lone figure",
    "dark shadow approaching, suspense",
    "ancient hall interior, candle light",
    "final heroic stance, glowing aura",
    "slow motion impact, debris",
    "dramatic cliffhanger ending scene",
]

# =========================
# 2. MYANMAR TEXT HELPERS
# =========================
def clean_mm(text: str) -> str:
    for k, v in {"!": "။", "?": "။", "…": "။", ".": "။"}.items():
        text = text.replace(k, v)
    text = re.sub(r"။+", "။", text)
    return text.strip()

def split_myanmar_clusters(text: str):
    """Split Myanmar text into syllable clusters so combining marks don't get orphaned."""
    pattern = r"[\u1000-\u1021\u1021-\u102A][\u102B-\u103E\u105E-\u1060\u1082-\u108D\u108F\u109A-\u109D]*|[\u1000-\u109F]|[^\u1000-\u109F\s]+"
    return re.findall(pattern, text)

def wrap_mm_lines(text: str, max_chars: int = 20, max_lines: int = 2):
    """Wrap Burmese text safely into max_lines without breaking syllables."""
    text = clean_mm(text)
    clusters = split_myanmar_clusters(text)
    lines, cur = [], ""
    for c in clusters:
        cand = cur + (" " if cur and not c.startswith(("။", "၊")) else "") + c
        if len(cand) <= max_chars:
            cur = cand
        else:
            if cur:
                lines.append(cur)
            cur = c
    if cur:
        lines.append(cur)
    return lines[:max_lines]

def split_script_to_sub_segments(raw: str):
    """Split script into short subtitle-friendly segments (1-2 lines each)."""
    raw = clean_mm(raw)
    raw_lines = [l.strip() for l in raw.splitlines() if l.strip()]
    sentences = []
    for line in raw_lines:
        parts = [p.strip() for p in re.split(r"(?<=။)", line) if p.strip()]
        sentences.extend(parts if parts else [line])

    segments = []
    for s in sentences:
        # Split long sentence by spaces or by length if needed
        if len(s) <= 38:
            segments.append(s)
        else:
            words = s.split()
            if len(words) > 1:
                cur = ""
                for w in words:
                    cand = f"{cur} {w}".strip() if cur else w
                    if len(cand) <= 36:
                        cur = cand
                    else:
                        if cur:
                            segments.append(cur)
                        cur = w
                if cur:
                    segments.append(cur)
            else:
                # No spaces: chunk by clusters
                clusters = split_myanmar_clusters(s)
                cur = ""
                for c in clusters:
                    if len(cur + c) <= 34:
                        cur += c
                    else:
                        if cur:
                            segments.append(cur)
                        cur = c
                if cur:
                    segments.append(cur)
    return [clean_mm(x) for x in segments if x.strip()]

# =========================
# 3. STORY & SCENES
# =========================
def offline_story(topic: str):
    raw = (
        f"{topic}။ ဒီအကြောင်းအရာရဲ့ နောက်ကွယ်မှာ လျှို့ဝှက်ချက်တွေ အများကြီးပါ။ "
        "ရှေးဟောင်းမှတ်တမ်းတွေအရ ဒီအကြောင်းကို သိသူတွေ အလွန်နည်းပါတယ်။ "
        "တစ်ညမှာတော့ ထူးဆန်းတဲ့အဖြစ်အပျက်တစ်ခု စတင်ဖြစ်ပေါ်လာတယ်။ "
        "အဓိကဇာတ်ကောင်က ဒီလျှို့ဝှက်ချက်ကို မသိလိုက်ဘဲ စွန့်စားခန်းထဲ ရောက်သွားတယ်။ "
        "ရန်သူတွေက နောက်ကနေ ခြေရာခံနေပြီး ထောင်ချောက်တွေ ခင်းထားတယ်။ "
        "သူ့ရဲ့ရွေးချယ်မှုတစ်ခုတည်းက အနာဂတ်တစ်ခုလုံးကို ပြောင်းလဲပစ်နိုင်တယ်။ "
        "အခက်အခဲတွေကြားထဲက ရှာဖွေတွေ့ရှိလိုက်တဲ့ အမှန်တရားက လူတွေကို အံ့အားသင့်စေတယ်။ "
        "ဒါပေမယ့် အဲဒီအမှန်တရားနောက်မှာ ပိုကြီးမားတဲ့ လျှို့ဝှက်ချက် ကျန်နေသေးတယ်။ "
        "အဆုံးမှာတော့ သူက ရဲစွမ်းသတ္တိနဲ့ ရင်ဆိုင်ဖို့ ဆုံးဖြတ်လိုက်တယ်။ "
        "ဒီဇာတ်လမ်းရဲ့ နောက်ဆက်တွဲအပိုင်းမှာ ပိုပြီးစိတ်လှုပ်ရှားစရာ တွေ့ရပါလိမ့်မယ်။ "
        "ဒီအထိ ကြည့်ရှုပေးတဲ့အတွက် ကျေးဇူးတင်ပါတယ်။ "
        "နောက်ထပ်အပိုင်းတွေ မလွတ်တမ်း ကြည့်ချင်ရင် Follow လုပ်ထားပေးပါ။"
    )
    return [{"text": s, "image_prompt": ""} for s in split_script_to_sub_segments(raw)]

def parse_json_safe(raw: str):
    raw = raw.strip()
    if raw.startswith("```"):
        parts = raw.split("```")
        if len(parts) >= 2:
            raw = parts[1].strip()
            if raw.startswith("json"):
                raw = raw[4:].strip()
    return json.loads(raw)

def call_gemini(prompt: str) -> str:
    from google import genai
    client = genai.Client(api_key=GEMINI_KEY)
    models = ["gemini-4-hydrogen", "gemini-2.5-flash", "gemini-1.5-flash"]
    last_err = None
    for m in models:
        try:
            interaction = client.interactions.create(model=m, input=prompt)
            return interaction.output_text
        except Exception as e:
            last_err = e
            print(f"Model {m} failed: {e}")
    raise last_err

def build_story(topic: str, style: str):
    base_prompt = STYLE_MAP.get(style, STYLE_MAP["wuxia"])["base_prompt"]
    title = clean_mm(f"{topic} - EP 1")[:90]
    hook = clean_mm(f"{topic} ရဲ့ လျှို့ဝှက်ဇာတ်လမ်း အပိုင်း ၁")[:130]

    using_custom = bool(CUSTOM_SCRIPT)
    if using_custom:
        seg_texts = split_script_to_sub_segments(CUSTOM_SCRIPT)
        # Group every 3-4 segments into one visual scene
        scenes = []
        step = 3
        for i in range(0, len(seg_texts), step):
            group = " ".join(seg_texts[i:i+step])
            scenes.append({"text": group, "image_prompt": ""})
    else:
        scenes = offline_story(topic)

    if GEMINI_KEY:
        try:
            if using_custom:
                prompt = f"""
You are a storyboard artist for {style} style ({base_prompt}).
For each Burmese scene text below, write ONE English image generation prompt.
Return STRICT JSON array only:
[{{"text":"original Burmese text","image_prompt":"English visual prompt"}}]
Scenes:
{json.dumps(scenes, ensure_ascii=False)}
"""
                raw = call_gemini(prompt)
                data = parse_json_safe(raw)
                if isinstance(data, list) and data:
                    scenes = [
                        {
                            "text": clean_mm(item.get("text", "")),
                            "image_prompt": item.get("image_prompt", "")
                        }
                        for item in data[:18]
                    ]
            else:
                prompt = f"""
Write a 2-minute vertical micro-drama script in Burmese about '{topic}' in style '{style}'.
Split into 10-12 short visual scenes.
Return STRICT JSON only:
{{
  "title": "<=80 chars Burmese",
  "hook": "<=120 chars Burmese",
  "scenes": [
    {{"text": "1-2 short Burmese sentences", "image_prompt": "English visual prompt matching: {base_prompt}"}}
  ]
}}
"""
                raw = call_gemini(prompt)
                data = parse_json_safe(raw)
                if isinstance(data, dict) and data.get("scenes"):
                    title = clean_mm(data.get("title", title))[:100]
                    hook = clean_mm(data.get("hook", hook))[:140]
                    scenes = data["scenes"][:18]
        except Exception as e:
            print("Gemini fallback:", e)

    # Assign scene image prompts
    for i, sc in enumerate(scenes):
        if not sc.get("image_prompt"):
            variation = VISUAL_VARIATIONS[i % len(VISUAL_VARIATIONS)]
            sc["image_prompt"] = f"{base_prompt}, {variation}"

    return title, hook, scenes

# =========================
# 4. IMAGE GENERATION (MULTI-FALLBACK)
# =========================
def try_pollinations(prompt: str, out_png: Path, seed: int) -> bool:
    encoded = urllib.parse.quote(prompt[:400])
    url = f"https://image.pollinations.ai/prompt/{encoded}?width=720&height=1280&nologo=true&seed={seed}&model=flux"
    headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"}
    try:
        r = requests.get(url, headers=headers, timeout=50)
        if r.status_code == 200 and len(r.content) > 8000:
            out_png.write_bytes(r.content)
            print("Image OK: Pollinations")
            return True
    except Exception as e:
        print("Pollinations error:", e)
    return False

def try_huggingface(prompt: str, out_png: Path) -> bool:
    if not HF_TOKEN:
        return False
    try:
        url = "https://api-inference.huggingface.co/models/black-forest-labs/FLUX.1-schnell"
        headers = {"Authorization": f"Bearer {HF_TOKEN}"}
        r = requests.post(url, headers=headers, json={"inputs": prompt[:400]}, timeout=60)
        if r.status_code == 200 and len(r.content) > 8000:
            out_png.write_bytes(r.content)
            print("Image OK: HuggingFace FLUX")
            return True
    except Exception as e:
        print("HF error:", e)
    return False

def try_pexels(query: str, out_png: Path) -> bool:
    if not PEXELS_KEY:
        return False
    try:
        headers = {"Authorization": PEXELS_KEY}
        r = requests.get(
            "https://api.pexels.com/v1/search",
            headers=headers,
            params={"query": query[:60], "per_page": 1, "orientation": "portrait"},
            timeout=30
        )
        if r.status_code == 200:
            data = r.json()
            photos = data.get("photos", [])
            if photos:
                img_url = photos[0]["src"]["portrait"]
                ir = requests.get(img_url, timeout=40)
                if ir.status_code == 200 and len(ir.content) > 8000:
                    out_png.write_bytes(ir.content)
                    print("Image OK: Pexels")
                    return True
    except Exception as e:
        print("Pexels error:", e)
    return False

def make_procedural_art(out_png: Path, style: str, idx: int):
    """Generate a stylized atmospheric scene (not empty lines) as guaranteed fallback."""
    W, H = 720, 1280
    c1, c2, accent = STYLE_MAP.get(style, STYLE_MAP["wuxia"])["colors"]
    img = Image.new("RGB", (W, H), c1)
    draw = ImageDraw.Draw(img)

    # Sky gradient
    for y in range(H):
        t = y / H
        r = int(c1[0] + (c2[0] - c1[0]) * t)
        g = int(c1[1] + (c2[1] - c1[1]) * t)
        b = int(c1[2] + (c2[2] - c1[2]) * t)
        draw.line([(0, y), (W, y)], fill=(r, g, b))

    # Moon / glowing orb
    mx = int(160 + (idx * 97) % 400)
    my = int(180 + (idx * 53) % 180)
    draw.ellipse([(mx - 70, my - 70), (mx + 70, my + 70)], fill=accent)
    draw.ellipse([(mx - 45, my - 45), (mx + 45, my + 45)], fill=(240, 240, 255))

    # Mountains / rooftops / trees silhouette
    points = [(0, H)]
    for x in range(0, W + 40, 40):
        peak = 720 + int(math.sin((x + idx * 70) * 0.012) * 120) + int(math.cos(x * 0.03) * 50)
        points.append((x, peak))
    points.append((W, H))
    draw.polygon(points, fill=(5, 8, 14))

    # Foreground character silhouette
    cx = 360 + int(math.sin(idx) * 80)
    cy = 980
    draw.ellipse([(cx - 38, cy - 170), (cx + 38, cy - 94)], fill=(2, 3, 6))
    draw.polygon([(cx - 75, cy + 120), (cx, cy - 100), (cx + 75, cy + 120)], fill=(2, 3, 6))

    # Energy particles / sparks
    for k in range(40):
        px = (k * 97 + idx * 31) % W
        py = (k * 173 + idx * 61) % (H - 200)
        rad = 2 + (k % 3)
        draw.ellipse([(px - rad, py - rad), (px + rad, py + rad)], fill=accent)

    # Soft fog at bottom
    overlay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    od = ImageDraw.Draw(overlay)
    od.rectangle([(0, 920), (W, H)], fill=(0, 0, 0, 150))
    img = Image.alpha_composite(img.convert("RGBA"), overlay).convert("RGB")
    img = img.filter(ImageFilter.GaussianBlur(radius=1.2))
    img.save(out_png)

def generate_scene_image(prompt: str, out_png: Path, style: str, idx: int):
    seed = int(datetime.utcnow().strftime("%H%M%S")) + idx
    if try_pollinations(prompt, out_png, seed):
        return True
    if try_huggingface(prompt, out_png):
        return True
    # Pexels uses simpler keywords
    short_query = " ".join(prompt.split()[:5])
    if try_pexels(short_query, out_png):
        return True
    print("All image APIs failed -> procedural art")
    make_procedural_art(out_png, style, idx)
    return False

# =========================
# 5. SUBTITLE (ASS + LIBASS)
# =========================
def ass_time(sec: float) -> str:
    h = int(sec // 3600)
    m = int((sec % 3600) // 60)
    s = sec % 60
    return f"{h}:{m:02d}:{s:05.2f}"

def build_ass_for_segments(segments, out_ass: Path):
    lines = [
        "[Script Info]",
        "ScriptType: v4.00+",
        "PlayResX: 720",
        "PlayResY: 1280",
        "WrapStyle: 2",
        "ScaledBorderAndShadow: yes",
        "",
        "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding",
        "Style: Default,Noto Sans Myanmar,38,&H00FFFFFF,&H000000FF,&H00000000,&H80000000,1,0,0,0,100,100,0,0,1,2.5,1,2,40,40,130,1",
        "",
        "[Events]",
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
    ]
    t = 0.0
    for seg in segments:
        dur = seg["duration"]
        wrapped = wrap_mm_lines(seg["text"], max_chars=20, max_lines=2)
        ass_text = r"\N".join(wrapped)
        lines.append(f"Dialogue: 0,{ass_time(t)},{ass_time(t + dur)},Default,,0,0,0,,{ass_text}")
        t += dur
    out_ass.write_text("\n".join(lines), encoding="utf-8")

# =========================
# 6. TTS & RENDER
# =========================
async def make_voice(text: str, out_mp3: str, voice: str):
    communicate = edge_tts.Communicate(text, voice=voice, rate="-5%")
    await communicate.save(out_mp3)

def get_duration(file_path: str) -> float:
    cmd = [
        "ffprobe", "-v", "error",
        "-show_entries", "format=duration",
        "-of", "default=noprint_wrappers=1:nokey=1",
        file_path
    ]
    res = subprocess.run(cmd, capture_output=True, text=True)
    try:
        return max(0.8, float(res.stdout.strip()))
    except:
        return 2.5

def render_visual_clip(img_path: str, total_dur: float, out_clip: str, idx: int, first_of_scene: bool):
    """Render zoom/pan/shake background clip WITHOUT text burned in."""
    if idx % 4 == 0:
        zoom = "z='min(zoom+0.0012,1.20)':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)'"
    elif idx % 4 == 1:
        zoom = "z='if(lte(zoom,1.0),1.20,max(1.001,zoom-0.0010))':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)'"
    elif idx % 4 == 2:
        zoom = "z=1.15:x='(iw-iw/zoom)*on/150':y='ih/2-(ih/zoom/2)'"
    else:
        zoom = "z=1.15:x='(iw-iw/zoom)*(1-on/150)':y='ih/2-(ih/zoom/2)'"

    flash = "fade=t=in:st=0:d=0.15," if first_of_scene else ""
    cmd = [
        "ffmpeg", "-y",
        "-loop", "1", "-t", f"{total_dur:.2f}", "-i", img_path,
        "-vf", f"scale=1440:2560,zoompan={zoom}:d=1:s=720x1280:fps=24,{flash}format=yuv420p",
        "-c:v", "libx264", "-preset", "ultrafast",
        "-t", f"{total_dur:.2f}",
        out_clip
    ]
    subprocess.run(cmd, check=True)

def mux_subtitles_with_audio(video_clip: str, audio_mp3: str, ass_file: str, out_clip: str):
    cmd = [
        "ffmpeg", "-y",
        "-i", video_clip,
        "-i", audio_mp3,
        "-vf", f"ass={ass_file}:fontsdir=/usr/share/fonts",
        "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "128k",
        "-shortest",
        out_clip
    ]
    subprocess.run(cmd, check=True)

def concat_with_ambient(clips, out_mp4: str):
    list_file = "temp/clips.txt"
    with open(list_file, "w", encoding="utf-8") as f:
        for c in clips:
            f.write(f"file '{os.path.abspath(c)}'\n")

    total_dur = sum(get_duration(c) for c in clips)
    fade_out_start = max(0, total_dur - 2.0)

    cmd = [
        "ffmpeg", "-y",
        "-f", "concat", "-safe", "0", "-i", list_file,
        "-f", "lavfi", "-t", f"{total_dur:.2f}", "-i", "anoisesrc=color=brown:amplitude=0.07",
        "-filter_complex",
        f"[0:a]volume=1.0[voice];"
        f"[1:a]lowpass=f=280,volume=0.22,afade=t=in:st=0:d=2,afade=t=out:st={fade_out_start}:d=2[bg];"
        f"[voice][bg]amix=inputs=2:duration=first:dropout_transition=2:normalize=0[a]",
        "-map", "0:v", "-map", "[a]",
        "-c:v", "copy", "-c:a", "aac", "-b:a", "128k",
        out_mp4
    ]
    subprocess.run(cmd, check=True)

def publish_queue():
    qfs = sorted(Path("queue").glob("*.json"))
    print(f"Queue items: {len(qfs)}")
    for qf in qfs:
        print("Ready:", qf.name)

# =========================
# 7. MAIN
# =========================
def main():
    if ACTION == "publish":
        publish_queue()
        return

    style = STYLE if STYLE in STYLE_MAP else "wuxia"
    voice = STYLE_MAP[style]["voice"]

    title, hook, scenes = build_story(TOPIC, style)
    print("Title:", title)
    print("Scene count:", len(scenes))

    stamp = datetime.utcnow().strftime("%Y%m%d_%H%M%S")
    final_clips = []
    global_seg_idx = 0

    for i, sc in enumerate(scenes):
        scene_text = clean_mm(sc.get("text", ""))
        sub_texts = split_script_to_sub_segments(scene_text)
        if not sub_texts:
            continue

        raw_img = Path(f"temp/raw_{i}.jpg")
        img_prompt = sc.get("image_prompt", "")
        print(f"[Scene {i+1}/{len(scenes)}] Generating image...")
        generate_scene_image(img_prompt, raw_img, style, i)

        # Create TTS for each subtitle segment & measure duration
        seg_infos = []
        for j, seg_text in enumerate(sub_texts):
            mp3 = f"temp/seg_{i}_{j}.mp3"
            print(f"  Voice seg {j+1}: {seg_text[:30]}...")
            asyncio.run(make_voice(seg_text, mp3, voice))
            dur = round(get_duration(mp3) + 0.25, 2)
            seg_infos.append({"text": seg_text, "mp3": mp3, "duration": dur})

        scene_dur = sum(s["duration"] for s in se
