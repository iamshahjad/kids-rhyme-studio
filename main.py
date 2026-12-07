import os
import re
import json
import time
import base64
import asyncio
import textwrap
import subprocess
from io import BytesIO
from datetime import datetime, timezone

import requests
import edge_tts
from PIL import Image, ImageDraw, ImageFont
from google.oauth2 import service_account
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload

GEMINI_API_KEY = os.environ["GEMINI_API_KEY"].strip()
CF_ACCOUNT_ID = os.environ["CF_ACCOUNT_ID"].strip()
CF_API_TOKEN = os.environ["CF_API_TOKEN"].strip()
GDRIVE_ROOT_FOLDER_ID = os.environ["GDRIVE_ROOT_FOLDER_ID"].strip()
GDRIVE_SERVICE_ACCOUNT_JSON = os.environ["GDRIVE_SERVICE_ACCOUNT_JSON"].strip()
CUSTOM_TOPIC = os.environ.get("RHYME_TOPIC", "").strip()

WORK_DIR = "build_output"
os.makedirs(WORK_DIR, exist_ok=True)


def log(msg):
    print(msg, flush=True)


def get_candidate_gemini_models():
    list_url = f"https://generativelanguage.googleapis.com/v1beta/models?key={GEMINI_API_KEY}"
    res = requests.get(list_url, timeout=20)
    res.raise_for_status()
    models = res.json().get("models", [])
    valid = []
    blocked = ("embedding", "image", "tts", "vision", "audio", "robotics", "computer-use", "pro", "thinking", "research")
    for m in models:
        name = m.get("name", "")
        methods = m.get("supportedGenerationMethods", [])
        low = name.lower()
        if "generateContent" in methods and "gemini" in low and not any(b in low for b in blocked):
            full_name = name if name.startswith("models/") else f"models/{name}"
            valid.append(full_name)

    ranked = []
    # 1. Stable Flash models first
    for n in valid:
        low = n.lower()
        if "flash" in low and "preview" not in low and "exp" not in low:
            ranked.append(n)
    # 2. Preview/experimental Flash models
    for n in valid:
        low = n.lower()
        if "flash" in low and n not in ranked:
            ranked.append(n)
    # 3. Remaining lightweight models
    for n in valid:
        if n not in ranked:
            ranked.append(n)

    if not ranked:
        raise RuntimeError("No fast Gemini model found for this API key.")
    return ranked


def generate_rhyme_script():
    candidates = get_candidate_gemini_models()
    topic_hint = (
        f"Topic: {CUSTOM_TOPIC}"
        if CUSTOM_TOPIC
        else "Pick a fresh, super catchy, joyful kids nursery rhyme topic (e.g., friendly animals, counting stars, little train, rainbow colors, brushing teeth, rainy day fun)."
    )
    prompt = f"""
You are an expert children's nursery rhyme creator for YouTube Kids.
{topic_hint}

Create an original, musical, easy-to-sing kids nursery rhyme divided into 5 short scenes (stanzas).
Return ONLY valid JSON with this exact structure:
{{
  "title": "Catchy YouTube Title for Kids Rhyme",
  "description": "Engaging YouTube description with full rhyme lyrics",
  "tags": ["kids rhyme", "nursery rhymes", "kids song"],
  "scenes": [
    {{
      "lyrics": "Two to four short rhyming lines for this scene",
      "image_prompt": "Vibrant 3D Pixar-style children's book illustration, bright cheerful colors, cute expressive characters, soft studio lighting, no text, landscape composition, describing this exact scene"
    }}
  ]
}}
"""
    payload = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"responseMimeType": "application/json"},
    }

    last_err = None
    for model_name in candidates[:4]:
        for attempt in range(1, 3):
            try:
                log(f"Trying Gemini model: {model_name} (attempt {attempt})...")
                url = f"https://generativelanguage.googleapis.com/v1beta/{model_name}:generateContent?key={GEMINI_API_KEY}"
                res = requests.post(url, json=payload, timeout=35)
                if res.status_code in (429, 500, 502, 503, 504):
                    log(f"Server busy ({res.status_code}) on {model_name}, switching...")
                    last_err = f"{res.status_code}: {res.text[:150]}"
                    time.sleep(3)
                    continue
                res.raise_for_status()
                raw_text = res.json()["candidates"][0]["content"]["parts"][0]["text"].strip()
                raw_text = re.sub(r"^```json\s*|\s*```$", "", raw_text)
                return json.loads(raw_text)
            except Exception as e:
                log(f"Error with {model_name}: {e}")
                last_err = e
                time.sleep(2)

    raise RuntimeError(f"All Gemini models failed. Last error: {last_err}")


async def create_tts_audio(text, out_path):
    voices = ["en-US-AnaNeural", "en-US-JennyNeural", "en-US-AriaNeural"]
    last_err = None
    for voice in voices:
        try:
            log(f"Generating voiceover ({voice})...")
            communicate = edge_tts.Communicate(
                text=text,
                voice=voice,
                rate="-5%",
                pitch="+4Hz",
            )
            await asyncio.wait_for(communicate.save(out_path), timeout=25)
            return
        except Exception as e:
            log(f"TTS retry ({voice}): {e}")
            last_err = e
            await asyncio.sleep(2)
    raise RuntimeError(f"TTS failed after retries: {last_err}")


def get_audio_duration(audio_path):
    cmd = [
        "ffprobe",
        "-v",
        "error",
        "-show_entries",
        "format=duration",
        "-of",
        "default=noprint_wrappers=1:nokey=1",
        audio_path,
    ]
    out = subprocess.check_output(cmd, text=True, timeout=15).strip()
    return float(out)


def generate_scene_image(prompt, clean_img_path):
    headers = {"Authorization": f"Bearer {CF_API_TOKEN}"}
    styled_prompt = (
        f"{prompt}, 3D Pixar Disney animation style, ultra cute, bright happy colors, "
        "high detail, kid-friendly, 16:9 widescreen, no text, no watermarks"
    )

    log("Generating image with Cloudflare Flux...")
    flux_url = f"https://api.cloudflare.com/client/v4/accounts/{CF_ACCOUNT_ID}/ai/run/@cf/black-forest-labs/flux-1-schnell"
    try:
        res = requests.post(
            flux_url,
            headers=headers,
            json={"prompt": styled_prompt, "num_steps": 4},
            timeout=45,
        )
        if res.status_code == 200 and "application/json" in res.headers.get("Content-Type", ""):
            data = res.json()
            b64_img = data.get("result", {}).get("image")
            if b64_img:
                img = Image.open(BytesIO(base64.b64decode(b64_img))).convert("RGB")
                img = img.resize((1280, 720), Image.Resampling.LANCZOS)
                img.save(clean_img_path, "PNG")
                return
    except Exception as e:
        log(f"Flux fallback triggered: {e}")

    log("Generating image with SDXL Lightning...")
    sdxl_url = f"https://api.cloudflare.com/client/v4/accounts/{CF_ACCOUNT_ID}/ai/run/@cf/bytedance/stable-diffusion-xl-lightning"
    res2 = requests.post(
        sdxl_url,
        headers=headers,
        json={"prompt": styled_prompt},
        timeout=45,
    )
    res2.raise_for_status()
    img = Image.open(BytesIO(res2.content)).convert("RGB")
    img = img.resize((1280, 720), Image.Resampling.LANCZOS)
    img.save(clean_img_path, "PNG")


def load_font(size):
    font_paths = [
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
    ]
    for fp in font_paths:
        if os.path.exists(fp):
            return ImageFont.truetype(fp, size)
    return ImageFont.load_default()


def add_subtitle_overlay(clean_img_path, lyrics, captioned_img_path):
    img = Image.open(clean_img_path).convert("RGBA")
    overlay = Image.new("RGBA", img.size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)
    font = load_font(34)

    lines = []
    for raw_line in lyrics.splitlines():
        wrapped = textwrap.wrap(raw_line.strip(), width=46)
        lines.extend(wrapped if wrapped else [""])
    text_block = "\n".join(lines[:4])

    bbox = draw.multiline_textbbox((0, 0), text_block, font=font, align="center", spacing=8)
    text_w = bbox[2] - bbox[0]
    text_h = bbox[3] - bbox[1]

    pad_x, pad_y = 36, 20
    box_w = min(1200, text_w + pad_x * 2)
    box_h = text_h + pad_y * 2
    box_x = (1280 - box_w) // 2
    box_y = 720 - box_h - 32

    draw.rounded_rectangle(
        [box_x, box_y, box_x + box_w, box_y + box_h],
        radius=22,
        fill=(15, 23, 42, 205),
        outline=(250, 204, 21, 230),
        width=3,
    )
    draw.multiline_text(
        (640, box_y + pad_y),
        text_block,
        font=font,
        fill=(255, 255, 255, 255),
        anchor="ma",
        align="center",
        spacing=8,
    )

    combined = Image.alpha_composite(img, overlay).convert("RGB")
    combined.save(captioned_img_path, "PNG")


def create_thumbnail(clean_img_path, title, thumb_path):
    img = Image.open(clean_img_path).convert("RGBA")
    overlay = Image.new("RGBA", img.size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)
    font = load_font(52)

    wrapped_title = "\n".join(textwrap.wrap(title.upper(), width=26)[:2])
    bbox = draw.multiline_textbbox((0, 0), wrapped_title, font=font, align="center", spacing=10)
    text_h = bbox[3] - bbox[1]
    box_h = text_h + 44

    draw.rounded_rectangle(
        [60, 36, 1220, 36 + box_h],
        radius=26,
        fill=(220, 38, 38, 225),
        outline=(253, 224, 71, 255),
        width=5,
    )
    draw.multiline_text(
        (640, 58),
        wrapped_title,
        font=font,
        fill=(255, 255, 255, 255),
        anchor="ma",
        align="center",
        spacing=10,
    )

    combined = Image.alpha_composite(img, overlay).convert("RGB")
    combined.save(thumb_path, "PNG")


def render_scene_clip(img_path, audio_path, duration, clip_path):
    log("Rendering scene video clip...")
    total_dur = duration + 0.6
    frames = max(25, int(total_dur * 25))
    vf = (
        f"scale=1600:900,"
        f"zoompan=z='min(zoom+0.0006,1.12)':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':"
        f"d={frames}:s=1280x720:fps=25,format=yuv420p"
    )
    cmd = [
        "ffmpeg",
        "-y",
        "-i",
        img_path,
        "-i",
        audio_path,
        "-vf",
        vf,
        "-af",
        "apad",
        "-c:v",
        "libx264",
        "-preset",
        "ultrafast",
        "-crf",
        "23",
        "-threads",
        "0",
        "-c:a",
        "aac",
        "-b:a",
        "128k",
        "-ar",
        "44100",
        "-ac",
        "2",
        "-t",
        f"{total_dur:.2f}",
        clip_path,
    ]
    subprocess.run(cmd, check=True, timeout=90)


def upload_to_gdrive(folder_name, files_to_upload):
    sa_info = json.loads(GDRIVE_SERVICE_ACCOUNT_JSON)
    creds = service_account.Credentials.from_service_account_info(
        sa_info, scopes=["https://www.googleapis.com/auth/drive"]
    )
    service = build("drive", "v3", credentials=creds)

    folder_meta = {
        "name": folder_name,
        "mimeType": "application/vnd.google-apps.folder",
        "parents": [GDRIVE_ROOT_FOLDER_ID],
    }
    folder = (
        service.files()
        .create(body=folder_meta, fields="id", supportsAllDrives=True)
        .execute()
    )
    target_folder_id = folder["id"]

    for local_path, mime_type in files_to_upload:
        file_meta = {
            "name": os.path.basename(local_path),
            "parents": [target_folder_id],
        }
        media = MediaFileUpload(local_path, mimetype=mime_type, resumable=False)
        service.files().create(
            body=file_meta,
            media_body=media,
            fields="id",
            supportsAllDrives=True,
        ).execute()
        log(f"Uploaded: {os.path.basename(local_path)}")


async def main():
    log("1. Generating rhyme script with Gemini...")
    rhyme = generate_rhyme_script()
    title = rhyme["title"]
    scenes = rhyme["scenes"]
    log(f"Title: {title} ({len(scenes)} scenes)")

    clip_paths = []
    first_clean_img = None

    for idx, scene in enumerate(scenes, start=1):
        log(f"2. Processing Scene {idx}/{len(scenes)}...")
        audio_path = os.path.join(WORK_DIR, f"scene_{idx}.mp3")
        clean_img = os.path.join(WORK_DIR, f"scene_{idx}_clean.png")
        captioned_img = os.path.join(WORK_DIR, f"scene_{idx}_sub.png")
        clip_path = os.path.join(WORK_DIR, f"scene_{idx}.mp4")

        await create_tts_audio(scene["lyrics"], audio_path)
        dur = get_audio_duration(audio_path)

        generate_scene_image(scene["image_prompt"], clean_img)
        if idx == 1:
            first_clean_img = clean_img

        add_subtitle_overlay(clean_img, scene["lyrics"], captioned_img)
        render_scene_clip(captioned_img, audio_path, dur, clip_path)
        clip_paths.append(clip_path)

    log("3. Merging scenes into final MP4...")
    concat_list_path = os.path.join(WORK_DIR, "concat.txt")
    with open(concat_list_path, "w", encoding="utf-8") as f:
        for cp in clip_paths:
            f.write(f"file '{os.path.abspath(cp)}'\n")

    final_video = os.path.join(WORK_DIR, "kids_rhyme_video.mp4")
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-f",
            "concat",
            "-safe",
            "0",
            "-i",
            concat_list_path,
            "-c",
            "copy",
            final_video,
        ],
        check=True,
        timeout=60,
    )

    thumb_path = os.path.join(WORK_DIR, "thumbnail.png")
    create_thumbnail(first_clean_img, title, thumb_path)

    meta_path = os.path.join(WORK_DIR, "youtube_metadata.txt")
    all_lyrics = "\n\n".join(s["lyrics"] for s in scenes)
    with open(meta_path, "w", encoding="utf-8") as f:
        f.write(f"TITLE:\n{title}\n\n")
        f.write(f"DESCRIPTION:\n{rhyme.get('description', '')}\n\n")
        f.write(f"LYRICS:\n{all_lyrics}\n\n")
        f.write(f"TAGS:\n{', '.join(rhyme.get('tags', []))}\n")

    log("4. Uploading to Google Drive...")
    safe_title = re.sub(r"[^a-zA-Z0-9_-]+", "_", title)[:40].strip("_")
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M")
    folder_name = f"{timestamp}_{safe_title}"

    upload_to_gdrive(
        folder_name,
        [
            (final_video, "video/mp4"),
            (thumb_path, "image/png"),
            (meta_path, "text/plain"),
        ],
    )
    log("All done! Video uploaded to Google Drive.")


if __name__ == "__main__":
    asyncio.run(main())
