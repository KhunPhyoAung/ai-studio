import os, json, asyncio, subprocess, textwrap
from datetime import datetime
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont
import edge_tts
import requests

TOPIC = os.getenv("TOPIC", "မြန်မာ့ရိုးရာအစားအစာ")
DURATION = int(os.getenv("DURATION", "20"))
ACTION = os.getenv("ACTION", "generate")
GEMINI_KEY = os.getenv("GEMINI_API_KEY", "")
PEXELS_KEY = os.getenv("PEXELS_API_KEY", "")

Path("preview").mkdir(exist_ok=True)
Path("queue").mkdir(exist_ok=True)

def wrap_mm(text, max_chars=20):
    lines = []
    for i in range(0, len(text), max_chars):
        lines.append(text[i:i+max_chars])
    return "\n".join(lines)

def gen_script(topic):
    title = f"{topic} အကြောင်း သိကောင်းစရာ"[:90]
    hook = f"{topic} နဲ့ပတ်သက်ပြီး သင်မသိသေးတဲ့ အချက် ၃ ချက် ရှိပါတယ်!"[:130]
    script = f"{hook} {topic} ဟာ ထင်ထားတာထက် ပိုပြီး စိတ်ဝင်စားဖို့ကောင်းပါတယ်။ အဆုံးထိကြည့်ပေးပါဦးနော်။"

    if GEMINI_KEY:
        try:
            import google.generativeai as genai
            genai.configure(api_key=GEMINI_KEY)
            model = genai.GenerativeModel("gemini-1.5-flash")
            prompt = f"""Write a short 20-second vertical video script about '{topic}' in Burmese language (မြန်မာဘာသာဖြင့်).
Return strict JSON only: {{"title":"မြန်မာလို 60 လုံးအောက်","hook":"မြန်မာလို 100 လုံးအောက်","script":"မြန်မာလို ၃ ကြောင်းသာ"}}"""
            r = model.generate_content(prompt)
            txt = r.text.strip().removeprefix("```json").removesuffix("```").strip()
            data = json.loads(txt)
            title = data.get("title", title)[:100]
            hook = data.get("hook", hook)[:140]
            script = data.get("script", script)
        except Exception as e:
            print("Gemini fallback:", e)
    return title, hook, script

def compliance_check(text):
    bad = ["ခိုးယူ", "မူပိုင်ခွင့်ချိုးဖောက်", "လိမ်လည်", "အကြမ်းဖက်", "လိင်ဖော်ပြ"]
    found = [w for w in bad if w in text]
    return {"passed": len(found) == 0, "issues": found}

async def make_voice(text, out_mp3):
    communicate = edge_tts.Communicate(text, "my-MM-NilarNeural")
    await communicate.save(out_mp3)

def find_mm_font(bold=False):
    candidates = [
        "/usr/share/fonts/truetype/noto/NotoSansMyanmar-Bold.ttf" if bold else "/usr/share/fonts/truetype/noto/NotoSansMyanmar-Regular.ttf",
        "/usr/share/fonts/opentype/noto/NotoSansMyanmar-Bold.ttf" if bold else "/usr/share/fonts/opentype/noto/NotoSansMyanmar-Regular.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf" if bold else "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    ]
    for c in candidates:
        if os.path.exists(c):
            return c
    return None

def make_bg(title, hook, out_png):
    img = Image.new("RGB", (1080, 1920), (15, 23, 42))
    draw = ImageDraw.Draw(img)
    big_path = find_mm_font(True)
    sm_path = find_mm_font(False)
    font_big = ImageFont.truetype(big_path, 68) if big_path else ImageFont.load_default()
    font_sm = ImageFont.truetype(sm_path, 46) if sm_path else ImageFont.load_default()

    draw.text((60, 160), wrap_mm(title, 18), fill="white", font=font_big)
    draw.text((60, 620), wrap_mm(hook, 22), fill=(250, 204, 21), font=font_sm)
    img.save(out_png)

def render_video(bg_png, voice_mp3, out_mp4):
    cmd = [
        "ffmpeg", "-y", "-loop", "1", "-i", bg_png, "-i", voice_mp3,
        "-c:v", "libx264", "-preset", "ultrafast", "-tune", "stillimage",
        "-c:a", "aac", "-b:a", "128k", "-pix_fmt", "yuv420p",
        "-shortest", "-vf", "scale=1080:1920", out_mp4
    ]
    subprocess.run(cmd, check=True)

def main():
    if ACTION == "publish":
        print("အတည်ပြုထားသော ဗီဒီယိုများကို တင်နေသည်...")
        return

    title, hook, script = gen_script(TOPIC)
    comp = compliance_check(title + " " + hook + " " + script)
    if not comp["passed"]:
        print("Compliance မအောင်မြင်ပါ:", comp["issues"])
        return

    voice = "preview/voice.mp3"
    bg = "preview/bg.png"
    stamp = datetime.utcnow().strftime("%Y%m%d_%H%M%S")
    out_mp4 = f"preview/video_{stamp}.mp4"

    asyncio.run(make_voice(script, voice))
    make_bg(title, hook, bg)
    render_video(bg, voice, out_mp4)

    meta = {
        "id": stamp,
        "topic": TOPIC,
        "title": title,
        "hook": hook,
        "script": script,
        "video": out_mp4,
        "compliance": comp,
        "status": "pending_approval",
        "platforms": ["youtube", "tiktok", "facebook"],
        "created_at": stamp
    }
    with open(f"preview/{stamp}.json", "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=2)
    print("ပြီးပါပြီ:", out_mp4)

if __name__ == "__main__":
    main()
