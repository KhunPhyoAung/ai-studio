import os
import re
import json
import asyncio
import subprocess
import textwrap
import urllib.parse
from datetime import datetime
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont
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

Path("preview").mkdir(exist_ok=True)
Path("queue").mkdir(exist_ok=True)
Path("temp").mkdir(exist_ok=True)

STYLE_MAP = {
    "wuxia": {
        "voice": "my-MM-ThihaNeural",
        "base_prompt": "ancient Chinese wuxia martial arts costume drama, cinematic lighting, misty mountains, flowing robes, epic sword fight, 9:16 vertical, film still, highly detailed",
    },
    "anime": {
        "voice": "my-MM-ThihaNeural",
        "base_prompt": "dynamic anime action scene, 2D anime style, glowing energy effects, lightning and fire, dramatic pose, cinematic composition, 9:16 vertical, anime screenshot",
    },
    "ghost_radio": {
        "voice": "my-MM-NilarNeural",
        "base_prompt": "dark horror night forest, eerie fog, abandoned radio station, cinematic horror atmosphere, dark blue tones, 9:16 vertical, realistic",
    },
}

VISUAL_VARIATIONS = [
    "wide establishing shot, dramatic sky",
    "close-up character portrait, intense eyes",
    "dynamic action pose, flying sparks",
    "mysterious silhouette in heavy fog",
    "weapon clash close-up, motion blur",
    "emotional dramatic moment, rain",
    "epic landscape with lone figure",
    "dark shadow approaching, suspense",
    "ancient hall interior, candle light",
    "final heroic stance, glowing aura",
    "slow motion impact, debris",
    "dramatic cliffhanger ending scene",
]

# =========================
# 2. TEXT HELPERS
# =========================
def clean_mm(text: str) -> str:
    for k, v in {"!": "။", "?": "။", "…": "။"}.items():
        text = text.replace(k, v)
    return text.strip()

def wrap_mm(text: str, max_chars: int = 20) -> str:
    text = clean_mm(text)
    phrases = text.split()
    lines, cur = [], ""
    for p in phrases:
        cand = f"{cur} {p}".strip() if cur else p
        if len(cand) <= max_chars:
            cur = cand
        else:
            if cur:
                lines.append(cur)
            if len(p) > max_chars:
                parts = textwrap.wrap(p, width=max_chars, break_long_words=False)
                lines.extend(parts[:-1])
                cur = parts[-1] if parts else ""
            else:
                cur = p
    if cur:
        lines.append(cur)
    return "\n".join(lines)

# =========================
# 3. SCRIPT SPLITTING / GENERATION
# =========================
def split_custom_script(raw: str):
    raw = raw.strip()
    if not raw:
        return []

    # Respect explicit line breaks first, also split by Myanmar sentence mark
    raw_lines = [l.strip() for l in raw.splitlines() if l.strip()]
    chunks = []
    for line in raw_lines:
        parts = [p.strip() for p in re.split(r"(?<=။)", line) if p.strip()]
        chunks.extend(parts if parts else [line])

    # Merge very short chunks and split overly long chunks
    scenes = []
    cur = ""
    max_len = 75
    for c in chunks:
        if len(c) > max_len:
            if cur:
                scenes.append(cur)
                cur = ""
            parts = textwrap.wrap(c, width=max_len, break_long_words=False)
            scenes.extend(parts)
        else:
            cand = f"{cur} {c}".strip() if cur else c
            if len(cand) <= max_len:
                cur = cand
            else:
                if cur:
                    scenes.append(cur)
                cur = c
    if cur:
        scenes.append(cur)

    # Cap to keep cloud render stable (max 18 scenes)
    if len(scenes) > 18:
        step = len(scenes) / 18
        scenes = [scenes[int(i * step)] for i in range(18)]

    return [{"text": clean_mm(s), "image_prompt": ""} for s in scenes if s.strip()]

def offline_story(topic: str):
    lines = [
        f"{topic}။ ဒီအကြောင်းအရာရဲ့ နောက်ကွယ်မှာ လျှို့ဝှက်ချက်တွေ အများကြီးပါ။",
        "ရှေးဟောင်းမှတ်တမ်းတွေအရ ဒီအကြောင်းကို သိသူတွေ အလွန်နည်းပါတယ်။",
        "တစ်ညမှာတော့ ထူးဆန်းတဲ့အဖြစ်အပျက်တစ်ခု စတင်ဖြစ်ပေါ်လာတယ်။",
        "အဓိကဇာတ်ကောင်က ဒီလျှို့ဝှက်ချက်ကို မသိလိုက်ဘဲ စွန့်စားခန်းထဲ ရောက်သွားတယ်။",
        "ရန်သူတွေက နောက်ကနေ ခြေရာခံနေပြီး ထောင်ချောက်တွေ ခင်းထားတယ်။",
        "သူ့ရဲ့ရွေးချယ်မှုတစ်ခုတည်းက အနာဂတ်တစ်ခုလုံးကို ပြောင်းလဲပစ်နိုင်တယ်။",
        "အခက်အခဲတွေကြားထဲက ရှာဖွေတွေ့ရှိလိုက်တဲ့ အမှန်တရားက လူတွေကို အံ့အားသင့်စေတယ်။",
        "ဒါပေမယ့် အဲဒီအမှန်တရားနောက်မှာ ပိုကြီးမားတဲ့ လျှို့ဝှက်ချက် ကျန်နေသေးတယ်။",
        "အဆုံးမှာတော့ သူက ရဲစွမ်းသတ္တိနဲ့ ရင်ဆိုင်ဖို့ ဆုံးဖြတ်လိုက်တယ်။",
        "ဒီဇာတ်လမ်းရဲ့ နောက်ဆက်တွဲအပိုင်းမှာ ပိုပြီးစိတ်လှုပ်ရှားစရာ တွေ့ရပါလိမ့်မယ်။",
        "ဒီအထိ ကြည့်ရှုပေးတဲ့အတွက် ကျေးဇူးတင်ပါတယ်။",
        "နောက်ထပ်အပိုင်းတွေ မလွတ်တမ်း ကြည့်ချင်ရင် Follow လုပ်ထားပေးပါ။",
    ]
    return [{"text": clean_mm(x), "image_prompt": ""} for x in lines]

def build_story(topic: str, style: str):
    base_prompt = STYLE_MAP.get(style, STYLE_MAP["wuxia"])["base_prompt"]
    title = clean_mm(f"{topic} - EP 1")[:90]
    hook = clean_mm(f"{topic} ရဲ့ လျှို့ဝှက်ဇာတ်လမ်း အပိုင်း ၁")[:130]

    scenes = split_custom_script(CUSTOM_SCRIPT)
    using_custom = bool(scenes)
    if not scenes:
        scenes = offline_story(topic)

    # Optional Gemini upgrade (story + visual prompts)
    if GEMINI_KEY:
        try:
            import google.generativeai as genai
            genai.configure(api_key=GEMINI_KEY)
            model = genai.GenerativeModel("gemini-1.5-flash")

            if using_custom:
                prompt = f"""
You are a storyboard artist. For each Burmese narration scene below, write a short English image generation prompt matching the {style} style: {base_prompt}.
Return STRICT JSON array only, same order, format:
[{{"text":"original Burmese text","image_prompt":"English visual prompt"}}]
Scenes:
{json.dumps(scenes, ensure_ascii=False)}
"""
            else:
                prompt = f"""
Write an engaging 2-minute (about 12 scenes) vertical micro-drama script in Burmese about '{topic}' for style '{style}'.
Return STRICT JSON only:
{{
  "title": "<=80 chars Burmese",
  "hook": "<=120 chars Burmese",
  "scenes": [
    {{"text": "1-2 short Burmese sentences", "image_prompt": "English visual prompt matching: {base_prompt}"}}
  ]
}}
"""

            resp = model.generate_content(prompt)
            raw = resp.text.strip()
            if raw.startswith("```"):
                raw = raw.split("```")[1]
                if raw.startswith("json"):
                    raw = raw[4:]
            data = json.loads(raw.strip())

            if using_custom and isinstance(data, list) and data:
                merged = []
                for i, item in enumerate(data[:18]):
                    merged.append({
                        "text": clean_mm(item.get("text", scenes[i]["text"] if i < len(scenes) else "")),
                        "image_prompt": item.get("image_prompt", "")
                    })
                scenes = merged
            elif isinstance(data, dict) and data.get("scenes"):
                title = clean_mm(data.get("title", title))[:100]
                hook = clean_mm(data.get("hook", hook))[:140]
                scenes = data["scenes"][:18]
        except Exception as e:
            print("Gemini fallback:", e)

    # Fill missing image prompts
    for i, sc in enumerate(scenes):
        if not sc.get("image_prompt"):
            variation = VISUAL_VARIATIONS[i % len(VISUAL_VARIATIONS)]
            sc["image_prompt"] = f"{base_prompt}, {variation}"

    return title, hook, scenes

# =========================
# 4. AI IMAGE (FREE POLLINATIONS)
# =========================
def generate_ai_image(prompt: str, out_png: str, seed: int):
    prompt = prompt[:400]
    encoded = urllib.parse.quote(prompt)
    url = f"https://image.pollinations.ai/prompt/{encoded}?width=720&height=1280&nologo=true&seed={seed}&model=flux"
    for attempt in range(2):
        try:
            r = requests.get(url, timeout=60)
            if r.status_code == 200 and len(r.content) > 8000:
                out_png.write_bytes(r.content)
                print(f"Image OK ({attempt+1}): {out_png}")
                return True
        except Exception as e:
            print(f"Image attempt {attempt+1} failed:", e)
    return False

# =========================
# 5. FALLBACK BG & SUBTITLE
# =========================
def find_font(bold=False):
    for p in [
        "/usr/share/fonts/truetype/noto/NotoSansMyanmar-Bold.ttf" if bold else "/usr/share/fonts/truetype/noto/NotoSansMyanmar-Regular.ttf",
        "/usr/share/fonts/opentype/noto/NotoSansMyanmar-Bold.ttf" if bold else "/usr/share/fonts/opentype/noto/NotoSansMyanmar-Regular.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf" if bold else "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    ]:
        if os.path.exists(p):
            return p
    return None

def make_fallback_bg(out_png: str, style: str, idx: int):
    palettes = {
        "wuxia": [(8, 20, 28), (20, 50, 60)],
        "anime": [(25, 10, 45), (80, 20, 120)],
        "ghost_radio": [(5, 12, 10), (15, 35, 30)],
    }
    c1, c2 = palettes.get(style, palettes["wuxia"])
    img = Image.new("RGB", (720, 1280), c1)
    draw = ImageDraw.Draw(img)
    for y in range(1280):
        t = y / 1280
        col = tuple(int(c1[k] + (c2[k] - c1[k]) * t) for k in range(3))
        draw.line([(0, y), (720, y)], fill=col)
    # decorative diagonal lines
    for k in range(5):
        offset = (idx * 37 + k * 140) % 800
        draw.line([(offset, 0), (offset - 300, 1280)], fill=(255, 255, 255, 20), width=2)
    img.save(out_png)

def add_subtitle_overlay(src_img: str, text: str, out_png: str):
    img = Image.open(src_img).convert("RGB").resize((720, 1280))
    overlay = Image.new("RGBA", img.size, (0, 0, 0, 0))
    od = ImageDraw.Draw(overlay)
    od.rectangle([(0, 860), (720, 1240)], fill=(0, 0, 0, 170))
    img = Image.alpha_composite(img.convert("RGBA"), overlay).convert("RGB")

    draw = ImageDraw.Draw(img)
    font_path = find_font(False)
    font = ImageFont.truetype(font_path, 38) if font_path else ImageFont.load_default()
    wrapped = wrap_mm(text, max_chars=20)
    draw.text((34, 910), wrapped, fill=(255, 255, 255), font=font, spacing=12)
    img.save(out_png)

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
        return float(res.stdout.strip())
    except:
        return 4.0

def render_scene(scene_img: str, scene_audio: str, out_clip: str, idx: int):
    audio_dur = max(get_duration(scene_audio), 2.5)
    dur = round(audio_dur + 0.6, 2)

    if idx % 3 == 0:
        zoom = "z='min(zoom+0.0008,1.18)':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)'"
    elif idx % 3 == 1:
        zoom = "z='if(lte(zoom,1.0),1.18,max(1.001,zoom-0.0007))':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)'"
    else:
        zoom = "z=1.12:x='(iw-iw/zoom)*on/200':y='ih/2-(ih/zoom/2)'"

    cmd = [
        "ffmpeg", "-y",
        "-loop", "1", "-t", str(dur), "-i", scene_img,
        "-i", scene_audio,
        "-filter_complex",
        f"[0:v]scale=1440:2560,zoompan={zoom}:d=1:s=720x1280:fps=24[v];[1:a]apad[a]",
        "-map", "[v]", "-map", "[a]",
        "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "128k",
        "-t", str(dur),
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
        "-f", "lavfi", "-t", str(total_dur), "-i", "anoisesrc=color=brown:amplitude=0.08",
        "-filter_complex",
        f"[0:a]volume=1.0[voice];"
        f"[1:a]lowpass=f=300,volume=0.25,afade=t=in:st=0:d=2,afade=t=out:st={fade_out_start}:d=2[bg];"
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
    print("Custom script used:", bool(CUSTOM_SCRIPT))

    stamp = datetime.utcnow().strftime("%Y%m%d_%H%M%S")
    clips = []

    for i, sc in enumerate(scenes):
        text = clean_mm(sc.get("text", ""))
        img_prompt = sc.get("image_prompt", "")

        raw_img = f"temp/raw_{i}.jpg"
        sub_img = f"temp/scene_{i}.jpg"
        mp3 = f"temp/voice_{i}.mp3"
        clip = f"temp/clip_{i}.mp4"

        print(f"[{i+1}/{len(scenes)}] Image...")
        ok = generate_ai_image(img_prompt, raw_img, seed=int(stamp[-5:]) + i)
        if not ok:
            make_fallback_bg(raw_img, style, i)

        add_subtitle_overlay(raw_img, text, sub_img)

        print(f"[{i+1}/{len(scenes)}] Voice...")
        asyncio.run(make_voice(text, mp3, voice))

        print(f"[{i+1}/{len(scenes)}] Render clip...")
        render_scene(sub_img, mp3, clip, i)
        clips.append(clip)

    out_mp4 = f"preview/video_{style}_{stamp}.mp4"
    print("Merging final video...")
    concat_with_ambient(clips, out_mp4)

    meta = {
        "id": stamp,
        "style": style,
        "topic": TOPIC,
        "custom_script": bool(CUSTOM_SCRIPT),
        "title": title,
        "hook": hook,
        "scenes": scenes,
        "video": out_mp4,
        "status": "pending_approval",
        "platforms": ["youtube", "tiktok", "facebook"],
        "created_at": stamp,
    }
    with open(f"preview/{stamp}.json", "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=2)

    print("Done:", out_mp4)

if __name__ == "__main__":
    main()
