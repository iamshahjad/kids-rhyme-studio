import os
import re
import json
import math
import wave
import time
import shutil
import struct
import base64
import asyncio
import textwrap
import subprocess
from datetime import datetime, timezone
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FuturesTimeoutError

import requests
import edge_tts
from PIL import Image, ImageDraw, ImageFont

GEMINI_API_KEY = os.environ["GEMINI_API_KEY"].strip()
GDRIVE_WEBHOOK_URL = os.environ["GDRIVE_WEBHOOK_URL"].strip()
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
        else "Pick a super joyful, catchy toddler nursery rhyme topic in ChuChu TV style (e.g., happy jumping bunny, clapping hands, sunny day dance, little puppy friend, counting stars)."
    )
    prompt = f"""
You are a senior creative director for ChuChu TV 3D kids nursery rhymes.
{topic_hint}

Create an ultra-catchy, musical, repetitive toddler nursery rhyme divided into 5 joyful scenes (4 short rhyming lines per scene).
Also choose bright outfit RGB colors (values 0.0 to 1.0), a cute pet ("bunny", "puppy", "kitten", or "duckling"), and an animation action for each scene ("jump_wave", "clap_bounce", or "dance_spin").

Return ONLY valid JSON with this exact structure:
{{
  "title": "Catchy YouTube Kids Title | Nursery Rhymes & Kids Songs",
  "description": "Engaging YouTube Kids description with full rhyme lyrics",
  "tags": ["chuchu tv style", "nursery rhymes", "kids songs", "3d animation", "toddlers"],
  "shirt_color": [1.0, 0.78, 0.05, 1.0],
  "overall_color": [0.10, 0.42, 0.92, 1.0],
  "pet_type": "bunny",
  "scenes": [
    {{
      "lyrics": "Line 1\\nLine 2\\nLine 3\\nLine 4",
      "action": "jump_wave"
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
                rate="-2%",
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
    # 16-beat cheerful nursery chord progression (C - G - Am - F - C - G - C)
    melody = [
        523.25, 523.25, 783.99, 783.99,
        880.00, 880.00, 783.99, 659.25,
        698.46, 698.46, 659.25, 659.25,
        587.33, 587.33, 523.25, 523.25,
    ]
    bass = [
        261.63, 329.63, 196.00, 246.94,
        220.00, 261.63, 196.00, 246.94,
        174.61, 220.00, 261.63, 329.63,
        196.00, 246.94, 261.63, 196.00,
    ]
    beat_len = int(0.36 * sample_rate)
    buf = bytearray()

    for i in range(total_samples):
        step = (i // beat_len) % len(melody)
        pos = (i % beat_len) / beat_len
        t = i / sample_rate

        env_lead = min(1.0, pos / 0.04) * math.exp(-3.2 * pos)
        f_lead = melody[step]
        lead = 0.72 * math.sin(2 * math.pi * f_lead * t) + 0.28 * math.sin(2 * math.pi * (f_lead * 2) * t)

        env_bass = min(1.0, pos / 0.03) * math.exp(-2.0 * pos)
        f_bass = bass[step]
        bass_val = math.sin(2 * math.pi * f_bass * t)

        mixed = (lead * env_lead * 0.65 + bass_val * env_bass * 0.35) * 13500
        sample = int(max(-32767, min(32767, mixed)))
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


def render_blender_3d_frames(cfg_dict, cfg_path, frames_dir):
    with open(cfg_path, "w", encoding="utf-8") as f:
        json.dump(cfg_dict, f)

    cmd = [
        "xvfb-run",
        "-a",
        "blender",
        "--background",
        "--python",
        "blender_scene.py",
        "--",
        os.path.abspath(cfg_path),
    ]
    subprocess.run(cmd, check=True, timeout=420)

    rendered = sorted(f for f in os.listdir(frames_dir) if f.endswith(".jpg"))
    if not rendered:
        raise RuntimeError(f"Blender produced no frames in {frames_dir}. Contents: {os.listdir(frames_dir)}")
    log(f"Rendered {len(rendered)} 3D frames in {frames_dir}")


def load_font(size):
    font_paths = [
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
    ]
    for fp in font_paths:
        if os.path.exists(fp):
            return ImageFont.truetype(fp, size)
    return ImageFont.load_default()


def split_lyrics_two_parts(lyrics):
    raw_lines = [ln.strip() for ln in lyrics.splitlines() if ln.strip()]
    if len(raw_lines) < 2:
        raw_lines = [s.strip() for s in re.split(r"(?<=[!?.])\s+", lyrics.strip()) if s.strip()]
    if len(raw_lines) <= 1:
        words = lyrics.strip().split()
        mid = max(1, len(words) // 2)
        return " ".join(words[:mid]), " ".join(words[mid:])
    mid_idx = math.ceil(len(raw_lines) / 2)
    return "\n".join(raw_lines[:mid_idx]), "\n".join(raw_lines[mid_idx:])


def make_subtitle_png(text_part, sub_png_path):
    img = Image.new("RGBA", (1280, 720), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    font = load_font(34)

    lines = []
    for raw_line in text_part.splitlines():
        wrapped = textwrap.wrap(raw_line.strip(), width=46)
        lines.extend(wrapped if wrapped else [""])
    text_block = "\n".join(lines[:2])

    bbox = draw.multiline_textbbox(
        (0, 0), text_block, font=font, align="center", spacing=8, stroke_width=4
    )
    text_h = bbox[3] - bbox[1]
    y_pos = 720 - text_h - 28

    draw.multiline_text(
        (640, y_pos),
        text_block,
        font=font,
        fill=(255, 242, 50, 255),
        stroke_width=4,
        stroke_fill=(35, 20, 85, 255),
        anchor="ma",
        align="center",
        spacing=8,
    )
    img.save(sub_png_path, "PNG")


def compose_scene_with_audio_and_subs(frame_pattern, fps, sub_a, sub_b, audio_path, bgm_path, duration, final_clip):
    total_dur = duration + 0.5
    mid_dur = total_dur / 2.0
    filter_complex = (
        f"[0:v]scale=1280:720:flags=lanczos[bg];"
        f"[bg][1:v]overlay=0:0:enable='lt(t,{mid_dur:.2f})'[v1];"
        f"[v1][2:v]overlay=0:0:enable='gte(t,{mid_dur:.2f})',format=yuv420p[vout];"
        f"[3:a]apad=whole_dur={total_dur:.2f},volume=1.25[v];"
        f"[4:a]volume=0.18[m];"
        f"[v][m]amix=inputs=2:duration=first[aout]"
    )
    cmd = [
        "ffmpeg",
        "-y",
        "-framerate",
        str(fps),
        "-i",
        frame_pattern,
        "-i",
        sub_a,
        "-i",
        sub_b,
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
        final_clip,
    ]
    subprocess.run(cmd, check=True, timeout=90)


def create_thumbnail(raw_thumb_path, title, thumb_path):
    if not os.path.exists(raw_thumb_path) and os.path.exists(raw_thumb_path + ".png"):
        raw_thumb_path = raw_thumb_path + ".png"
    img = Image.open(raw_thumb_path).convert("RGBA").resize((1280, 720), Image.Resampling.LANCZOS)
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


def upload_to_gdrive(folder_name, files_to_upload):
    encoded_files = []
    for local_path, mime_type in files_to_upload:
        with open(local_path, "rb") as f:
            b64_data = base64.b64encode(f.read()).decode("utf-8")
        encoded_files.append(
            {
                "name": os.path.basename(local_path),
                "mimeType": mime_type,
                "base64": b64_data,
            }
        )

    payload = {
        "folderName": folder_name,
        "files": encoded_files,
    }
    res = requests.post(
        GDRIVE_WEBHOOK_URL,
        json=payload,
        timeout=120,
        allow_redirects=True,
    )
    res.raise_for_status()
    result = res.json()
    if result.get("status") != "success":
        raise RuntimeError(f"Google Drive upload error: {result}")
    log(f"Uploaded all files to Google Drive folder ID: {result.get('folderId')}")


async def main():
    log("1. Generating ChuChu TV style rhyme script with Gemini...")
    rhyme = generate_rhyme_script()
    title = rhyme["title"]
    scenes = rhyme["scenes"]
    shirt_color = rhyme.get("shirt_color", [1.0, 0.78, 0.05, 1.0])
    overall_color = rhyme.get("overall_color", [0.10, 0.42, 0.92, 1.0])
    pet_type = rhyme.get("pet_type", "bunny")
    log(f"Title: {title} | Pet: {pet_type} | Scenes: {len(scenes)}")

    clip_paths = []
    raw_thumb_path = os.path.join(WORK_DIR, "raw_thumb.png")
    fps = 15

    for idx, scene in enumerate(scenes, start=1):
        log(f"2. Rendering 3D animated scene {idx}/{len(scenes)} in Blender...")
        audio_path = os.path.join(WORK_DIR, f"scene_{idx}.mp3")
        bgm_path = os.path.join(WORK_DIR, f"bgm_{idx}.wav")
        frames_dir = os.path.join(WORK_DIR, f"frames_{idx}")
        os.makedirs(frames_dir, exist_ok=True)
        sub_a = os.path.join(WORK_DIR, f"sub_{idx}_a.png")
        sub_b = os.path.join(WORK_DIR, f"sub_{idx}_b.png")
        final_clip = os.path.join(WORK_DIR, f"scene_{idx}.mp4")
        cfg_path = os.path.join(WORK_DIR, f"cfg_{idx}.json")

        await create_tts_audio(scene["lyrics"], audio_path)
        dur = get_audio_duration(audio_path)
        create_nursery_bgm(dur + 1.0, bgm_path)

        blender_cfg = {
            "fps": fps,
            "duration": dur + 0.6,
            "action": scene.get("action", "jump_wave"),
            "scene_idx": idx,
            "shirt_color": shirt_color,
            "overall_color": overall_color,
            "pet_type": pet_type,
            "out_frame_prefix": os.path.abspath(os.path.join(frames_dir, "frame_")),
            "out_thumb": os.path.abspath(raw_thumb_path) if idx == 1 else "",
        }
        render_blender_3d_frames(blender_cfg, cfg_path, frames_dir)

        part_a, part_b = split_lyrics_two_parts(scene["lyrics"])
        make_subtitle_png(part_a, sub_a)
        make_subtitle_png(part_b, sub_b)
        frame_pattern = os.path.join(frames_dir, "frame_%04d.jpg")
        compose_scene_with_audio_and_subs(frame_pattern, fps, sub_a, sub_b, audio_path, bgm_path, dur, final_clip)
        shutil.rmtree(frames_dir, ignore_errors=True)
        clip_paths.append(final_clip)

    log("3. Merging 3D animated scenes into final MP4...")
    concat_list_path = os.path.join(WORK_DIR, "concat.txt")
    with open(concat_list_path, "w", encoding="utf-8") as f:
        for cp in clip_paths:
            f.write(f"file '{os.path.abspath(cp)}'\n")

    final_video = os.path.join(WORK_DIR, "kids_rhyme_3d_video.mp4")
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
    create_thumbnail(raw_thumb_path, title, thumb_path)

    meta_path = os.path.join(WORK_DIR, "youtube_metadata.txt")
    all_lyrics = "\n\n".join(s["lyrics"] for s in scenes)
    with open(meta_path, "w", encoding="utf-8") as f:
        f.write(f"TITLE:\n{title}\n\n")
        f.write(f"DESCRIPTION:\n{rhyme.get('description', '')}\n\n")
        f.write(f"LYRICS:\n{all_lyrics}\n\n")
        f.write(f"TAGS:\n{', '.join(rhyme.get('tags', []))}\n")

    log("4. Uploading 3D animated video to Google Drive...")
    safe_title = re.sub(r"[^a-zA-Z0-9_-]+", "_", title)[:40].strip("_")
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M")
    folder_name = f"{timestamp}_3D_{safe_title}"

    upload_to_gdrive(
        folder_name,
        [
            (final_video, "video/mp4"),
            (thumb_path, "image/png"),
            (meta_path, "text/plain"),
        ],
    )
    log("All done! Real 3D animated video uploaded to Google Drive.")


if __name__ == "__main__":
    asyncio.run(main())
