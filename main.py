import os
import re
import json
import math
import wave
import time
import struct
import base64
import asyncio
import textwrap
import subprocess
from io import BytesIO
from datetime import datetime, timezone
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FuturesTimeoutError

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

_CACHED_CF_MODELS = None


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
    for n in valid:
        low = n.lower()
        if "flash-lite" in low and "preview" not in low and "exp" not in low:
            ranked.append(n)
    for n in valid:
        low = n.lower()
        if "flash-lite" in low and n not in ranked:
            ranked.append(n)
    for n in valid:
        low = n.lower()
        if "flash" in low and "preview" not in low and "exp" not in low and n not in ranked:
            ranked.append(n)
    for n in valid:
        if n not in ranked:
            ranked.append(n)

    if not ranked:
        raise RuntimeError("No fast Gemini model found for this API key.")
    return ranked


def _post_gemini(url, payload):
    return requests.post(url, json=payload, timeout=(10, 30))


def generate_rhyme_script():
    candidates = get_candidate_gemini_models()
    topic_hint = (
        f"Topic: {CUSTOM_TOPIC}"
        if CUSTOM_TOPIC
        else "Pick a super joyful, catchy toddler nursery rhyme topic in ChuChu TV style (e.g., happy jumping animals, rainbow colors, little yellow bus, counting stars, brushing teeth, rainy day puddles)."
    )
    prompt = f"""
You are a senior creative director for ChuChu TV and Cocomelon 3D kids nursery rhymes.
{topic_hint}

Create an ultra-catchy, musical, repetitive toddler nursery rhyme divided into 5 joyful scenes.
First define ONE consistent main character setup (a cute chubby toddler with big shiny eyes, rosy cheeks, colorful outfit, plus a cute animal friend) so the exact same character appears in every scene.

Return ONLY valid JSON with this exact structure:
{{
  "title": "Catchy YouTube Kids Title | Nursery Rhymes & Kids Songs",
  "character_sheet": "Detailed visual description of the consistent 3D toddler character and animal companion (hair, outfit colors, shoes, expression)",
  "description": "Engaging YouTube Kids description with full rhyme lyrics",
  "tags": ["chuchu tv style", "nursery rhymes", "kids songs", "3d animation", "toddlers"],
  "scenes": [
    {{
      "lyrics": "Two to four short, bouncy, rhythmic rhyming lines for toddlers",
      "scene_action": "Describe what the consistent main character is happily doing in this scene, set in a bright candy-colored 3D world"
    }}
  ]
}}
"""
    payload = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"responseMimeType": "application/json"},
    }

    last_err = None
    for model_name in candidates[:5]:
        log(f"Trying Gemini model: {model_name}...")
        url = f"https://generativelanguage.googleapis.com/v1beta/{model_name}:generateContent?key={GEMINI_API_KEY}"
        executor = ThreadPoolExecutor(max_workers=1)
        future = executor.submit(_post_gemini, url, payload)
        try:
            res = future.result(timeout=40)
            if res.status_code in (429, 500, 502, 503, 504):
                log(f"Server busy ({res.status_code}) on {model_name}, switching...")
                last_err = f"{res.status_code}: {res.text[:150]}"
                time.sleep(2)
                continue
            res.raise_for_status()
            raw_text = res.json()["candidates"][0]["content"]["parts"][0]["text"].strip()
            raw_text = re.sub(r"^```json\s*|\s*```$", "", raw_text)
            return json.loads(raw_text)
        except FuturesTimeoutError:
            log(f"Hard timeout (40s) on {model_name}, switching to next model...")
            last_err = f"Timeout on {model_name}"
        except Exception as e:
            log(f"Error with {model_name}: {e}")
            last_err = e
        finally:
            executor.shutdown(wait=False, cancel_futures=True)

    raise RuntimeError(f"All Gemini models failed. Last error: {last_err}")


async def create_tts_audio(text, out_path):
    voices = ["en-US-AnaNeural", "en-US-JennyNeural", "en-US-AriaNeural"]
    last_err = None
    for voice in voices:
        try:
            log(f"Generating lively toddler voiceover ({voice})...")
            communicate = edge_tts.Communicate(
                text=text,
                voice=voice,
                rate="-3%",
                pitch="+8Hz",
            )
            await asyncio.wait_for(communicate.save(out_path), timeout=25)
            return
        except Exception as e:
            log(f"TTS retry ({voice}): {e}")
            last_err = e
            await asyncio.sleep(2)
    raise RuntimeError(f"TTS failed after retries: {last_err}")


def create_nursery_bgm(duration_sec, wav_path):
    sample_rate = 44100
    total_samples = int(duration_sec * sample_rate)
    notes = [523.25, 659.25, 783.99, 659.25, 880.00, 783.99, 659.25, 587.33]
    note_len = int(0.45 * sample_rate)
    buf = bytearray()

    for i in range(total_samples):
        note_idx = (i // note_len) % len(notes)
        pos = (i % note_len) / note_len
        freq = notes[note_idx]
        t = i / sample_rate

        attack = min(1.0, pos / 0.05)
        decay = math.exp(-3.2 * pos)
        env = attack * decay

        wave_val = 0.75 * math.sin(2 * math.pi * freq * t) + 0.25 * math.sin(2 * math.pi * (freq * 2) * t)
        sample = int(max(-32767, min(32767, wave_val * env * 12000)))
        buf.extend(struct.pack("<hh", sample, sample))

    with wave.open(wav_path, "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(bytes(buf))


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


def get_cloudflare_image_models():
    global _CACHED_CF_MODELS
    if _CACHED_CF_MODELS is not None:
        return _CACHED_CF_MODELS

    headers = {"Authorization": f"Bearer {CF_API_TOKEN}"}
    blocked = ("inpainting", "img2img", "lightning", "controlnet", "depth", "canny")
    discovered = []
    try:
        search_url = f"https://api.cloudflare.com/client/v4/accounts/{CF_ACCOUNT_ID}/ai/models/search?task=Text-to-Image"
        res = requests.get(search_url, headers=headers, timeout=20)
        if res.status_code == 200:
            for item in res.json().get("result", []):
                name = item.get("name", "")
                if name and not any(b in name.lower() for b in blocked):
                    discovered.append(name)
    except Exception as e:
        log(f"CF model search warning: {e}")

    fallback = [
        "@cf/black-forest-labs/flux-1-schnell",
        "@cf/leonardo/phoenix-1.0",
        "@cf/leonardo/lucid-origin",
        "@cf/stabilityai/stable-diffusion-xl-base-1.0",
        "@cf/lykon/dreamshaper-8-lcm",
    ]

    ranked = []
    for kw in ("flux", "phoenix", "lucid", "xl-base", "dreamshaper", "cf/"):
        for m in discovered:
            if kw in m.lower() and m not in ranked:
                ranked.append(m)
    for m in fallback:
        if m not in ranked:
            ranked.append(m)

    _CACHED_CF_MODELS = ranked
    log(f"Available CF image models: {ranked[:4]}")
    return ranked


def generate_scene_image(character_sheet, scene_action, clean_img_path):
    headers = {"Authorization": f"Bearer {CF_API_TOKEN}"}
    styled_prompt = (
        f"ChuChu TV and Cocomelon 3D animation style, {character_sheet}, {scene_action}, "
        "cute chubby toddler proportions with big glossy expressive eyes and rosy cheeks, "
        "ultra-bright saturated candy colors, lush sunny 3D playland background, soft global illumination, "
        "Octane 3D render, stylized Pixar Disney kids show aesthetic, joyful smiling faces, "
        "16:9 widescreen, no text, no watermarks"
    )

    models = get_cloudflare_image_models()
    last_err = None

    for model in models[:5]:
        try:
            log(f"Generating 3D image with {model}...")
            url = f"https://api.cloudflare.com/client/v4/accounts/{CF_ACCOUNT_ID}/ai/run/{model}"
            res = requests.post(
                url,
                headers=headers,
                json={"prompt": styled_prompt},
                timeout=60,
            )
            if res.status_code != 200:
                log(f"Model {model} returned {res.status_code}: {res.text[:180]}")
                last_err = f"{model} -> {res.status_code}: {res.text[:180]}"
                continue

            ctype = res.headers.get("Content-Type", "").lower()
            if "application/json" in ctype:
                data = res.json()
                result = data.get("result", {})
                b64_img = result.get("image") if isinstance(result, dict) else None
                if not b64_img:
                    log(f"Model {model} returned JSON without image field.")
                    continue
                img_bytes = base64.b64decode(b64_img)
            else:
                img_bytes = res.content

            img = Image.open(BytesIO(img_bytes)).convert("RGB")
            img = img.resize((1280, 720), Image.Resampling.LANCZOS)
            img.save(clean_img_path, "PNG")
            return
        except Exception as e:
            log(f"Error with {model}: {e}")
            last_err = e

    raise RuntimeError(f"All Cloudflare image models failed. Last error: {last_err}")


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
    font = load_font(38)

    lines = []
    for raw_line in lyrics.splitlines():
        wrapped = textwrap.wrap(raw_line.strip(), width=44)
        lines.extend(wrapped if wrapped else [""])
    text_block = "\n".join(lines[:4])

    bbox = draw.multiline_textbbox(
        (0, 0), text_block, font=font, align="center", spacing=10, stroke_width=5
    )
    text_h = bbox[3] - bbox[1]
    y_pos = 720 - text_h - 38

    draw.multiline_text(
        (640, y_pos),
        text_block,
        font=font,
        fill=(255, 242, 50, 255),
        stroke_width=5,
        stroke_fill=(35, 20, 85, 255),
        anchor="ma",
        align="center",
        spacing=10,
    )

    combined = Image.alpha_composite(img, overlay).convert("RGB")
    combined.save(captioned_img_path, "PNG")


def create_thumbnail(clean_img_path, title, thumb_path):
    img = Image.open(clean_img_path).convert("RGBA")
    overlay = Image.new("RGBA", img.size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)
    font = load_font(54)

    clean_title = title.split("|")[0].strip().upper()
    wrapped_title = "\n".join(textwrap.wrap(clean_title, width=24)[:2])
    bbox = draw.multiline_textbbox(
        (0, 0), wrapped_title, font=font, align="center", spacing=10, stroke_width=6
    )
    text_h = bbox[3] - bbox[1]
    box_h = text_h + 44

    draw.rounded_rectangle(
        [70, 32, 1210, 32 + box_h],
        radius=28,
        fill=(239, 68, 68, 225),
        outline=(253, 224, 71, 255),
        width=6,
    )
    draw.multiline_text(
        (640, 54),
        wrapped_title,
        font=font,
        fill=(255, 255, 255, 255),
        stroke_width=4,
        stroke_fill=(60, 15, 15, 255),
        anchor="ma",
        align="center",
        spacing=10,
    )

    combined = Image.alpha_composite(img, overlay).convert("RGB")
    combined.save(thumb_path, "PNG")


def render_scene_clip(img_path, audio_path, bgm_path, duration, clip_path, scene_idx):
    log(f"Rendering animated 3D clip for scene {scene_idx}...")
    total_dur = duration + 0.6
    frames = max(25, int(total_dur * 25))

    if scene_idx % 3 == 1:
        zoom_expr = "z='min(zoom+0.0007,1.14)':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)'"
    elif scene_idx % 3 == 2:
        zoom_expr = f"z='1.12':x='(iw-iw/zoom)*(on/{frames})':y='ih/2-(ih/zoom/2)'"
    else:
        zoom_expr = "z='max(1.14-on*0.0007,1.0)':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)'"

    vf = f"scale=1600:900,zoompan={zoom_expr}:d={frames}:s=1280x720:fps=25,format=yuv420p"
    filter_complex = (
        f"[0:v]{vf}[vout];"
        f"[1:a]apad=whole_dur={total_dur:.2f},volume=1.2[v];"
        f"[2:a]volume=0.16[m];"
        f"[v][m]amix=inputs=2:duration=first[aout]"
    )

    cmd = [
        "ffmpeg",
        "-y",
        "-i",
        img_path,
        "-i",
        audio_path,
        "-i",
        bgm_path,
        "-filter_complex",
        filter_complex,
        "-map",
        "[vout]",
        "-map",
        "[aout]",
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
    log("1. Generating ChuChu TV style rhyme script with Gemini...")
    rhyme = generate_rhyme_script()
    title = rhyme["title"]
    character_sheet = rhyme.get(
        "character_sheet",
        "A cute 3-year-old toddler wearing a bright yellow t-shirt, blue denim overalls, and red sneakers, accompanied by a tiny fluffy white puppy",
    )
    scenes = rhyme["scenes"]
    log(f"Title: {title} ({len(scenes)} scenes)")

    clip_paths = []
    first_clean_img = None

    for idx, scene in enumerate(scenes, start=1):
        log(f"2. Processing Scene {idx}/{len(scenes)}...")
        audio_path = os.path.join(WORK_DIR, f"scene_{idx}.mp3")
        bgm_path = os.path.join(WORK_DIR, f"bgm_{idx}.wav")
        clean_img = os.path.join(WORK_DIR, f"scene_{idx}_clean.png")
        captioned_img = os.path.join(WORK_DIR, f"scene_{idx}_sub.png")
        clip_path = os.path.join(WORK_DIR, f"scene_{idx}.mp4")

        await create_tts_audio(scene["lyrics"], audio_path)
        dur = get_audio_duration(audio_path)
        create_nursery_bgm(dur + 1.0, bgm_path)

        scene_desc = scene.get("scene_action") or scene.get("image_prompt", "dancing happily in a sunny park")
        generate_scene_image(character_sheet, scene_desc, clean_img)
        if idx == 1:
            first_clean_img = clean_img

        add_subtitle_overlay(clean_img, scene["lyrics"], captioned_img)
        render_scene_clip(captioned_img, audio_path, bgm_path, dur, clip_path, idx)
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
