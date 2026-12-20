import os, json, asyncio, subprocess, textwrap
from datetime import datetime
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont
import edge_tts
import requests

TOPIC = os.getenv("TOPIC", "street food")
DURATION = int(os.getenv("DURATION", "20"))
ACTION = os.getenv("ACTION", "generate")
GEMINI_KEY = os.getenv("GEMINI_API_KEY", "")
PEXELS_KEY = os.getenv("PEXELS_API_KEY", "")

Path("preview").mkdir(exist_ok=True)
Path("queue").mkdir(exist_ok=True)

def gen_script(topic):
    title = f"{topic.title()} Explained"[:100]
    hook = f"Here are 3 surprising facts about {topic} you should know!"[:140]
    script = f"{hook} {topic} is more interesting than you think. Watch until the end for fact number three."
    
    if GEMINI_KEY:
        try:
            import google.generativeai as genai
            genai.configure(api_key=GEMINI_KEY)
            model = genai.GenerativeModel("gemini-1.5-flash")
            prompt = f"""Write a short 20-second vertical video script about '{topic}'.
Return strict JSON only: {{"title":"<=90 chars","hook":"<=130 chars","script":"3 short sentences"}}"""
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
    bad = ["stolen", "copyrighted", "scam", "violence", "explicit"]
    found = [w for w in bad if w in text.lower()]
    return {"passed": len(found) == 0, "issues": found}

async def make_voice(text, out_mp3):
    communicate = edge_tts.Communicate(text, "en-US-AriaNeural")
    await communicate.save(out_mp3)

def make_bg(title, hook, out_png):
    img = Image.new("RGB", (1080, 1920), (15, 23, 42))
    draw = ImageDraw.Draw(img)
    try:
        font_big = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 64)
        font_sm = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 44)
    except:
        font_big = font_sm = ImageFont.load_default()

    draw.text((60, 160), "\n".join(textwrap.wrap(title, 24)), fill="white", font=font_big)
    draw.text((60, 520), "\n".join(textwrap.wrap(hook, 30)), fill=(250, 204, 21), font=font_sm)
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
        print("Publishing approved queue items (API credentials required)...")
        return

    title, hook, script = gen_script(TOPIC)
    comp = compliance_check(title + " " + hook + " " + script)
    if not comp["passed"]:
        print("Compliance failed:", comp["issues"])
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
    print("Done:", out_mp4)

if __name__ == "__main__":
    main()
