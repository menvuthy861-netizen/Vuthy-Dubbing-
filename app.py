import os
import re
import time
import glob
import uuid
import shutil
import asyncio
import threading
import subprocess
from flask import Flask, request, render_template, jsonify, send_from_directory
from werkzeug.utils import secure_filename
from google import genai
import edge_tts
from gtts import gTTS

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 500 * 1024 * 1024

UPLOAD_FOLDER = "/tmp/uploads"
OUTPUT_FOLDER = "/tmp/outputs"
WORK_FOLDER = "/tmp/work"
os.makedirs(UPLOAD_FOLDER, exist_ok=True)
os.makedirs(OUTPUT_FOLDER, exist_ok=True)
os.makedirs(WORK_FOLDER, exist_ok=True)

JOBS = {}

GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")
client = genai.Client(api_key=GEMINI_API_KEY) if GEMINI_API_KEY else genai.Client()


@app.errorhandler(413)
def file_too_large(e):
    return jsonify({"error": "ទំហំវីដេអូធំពេក (លើសពី 250MB)។ សូមជ្រើសរើសវីដេអូដែលតូចជាងនេះ។"}), 413


def clean_khmer_text(text: str) -> str:
    if not text:
        return ""
    prefixes = [
        r"^មិនអីទេ[៖:,\s]*",
        r"^បាទ[៖:,\s]*",
        r"^ចាស[៖:,\s]*",
        r"^នេះជាការបកប្រែ.*?[៖:\n]",
        r"^ខាងក្រោមនេះគឺជា.*?[៖:\n]",
        r"^Here is.*?[:\n]",
    ]
    cleaned = text.strip()
    for p in prefixes:
        cleaned = re.sub(p, "", cleaned, flags=re.IGNORECASE | re.DOTALL).strip()

    cleaned = re.sub(r"[^\u1780-\u17FF0-9\s.,!?៖។៕ៗ«»\"'()\-]", "", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned


def generate_khmer_script_with_retry(audio_or_video_path: str) -> str:
    models_to_try = ["gemini-3.8-flash" , "gemini-3.8-flash"]
    prompt = (
        "សូមស្តាប់ការសន្ទនាក្នុងវីដេអូនេះ ហើយបកប្រែជាភាសាខ្មែរសម្រាប់អានបញ្ចូលសំឡេងរឿង។ "
        "លក្ខខណ្ឌតឹងរ៉ឹង៖ "
        "១. សរសេរតែអត្ថបទបកប្រែភាសាខ្មែរសុទ្ធប៉ុណ្ណោះ។ "
        "២. ហាមដាក់ឃ្លានាំមុខ ឬឃ្លាបញ្ចប់ (ដូចជា មិនអីទេ, នេះជាការបកប្រែ...) ជាដាច់ខាត។ "
        "៣. ហាមដាក់អក្សរចិន អក្សរអង់គ្លេស ឬសញ្ញា * # ក្នុងអត្ថបទ។ "
        "៤. ប្រើពាក្យពេចន៍ធម្មជាតិ ងាយស្តាប់ ដូចអ្នកបញ្ចូលសំឡេងរឿងភាគខ្មែរ។"
    )

    last_error = None
    uploaded_file = None
    try:
        uploaded_file = client.files.upload(file=audio_or_video_path)
        for _ in range(20):
            file_info = client.files.get(name=uploaded_file.name)
            state_raw = getattr(file_info, "state", "")
            state_str = getattr(state_raw, "name", str(state_raw)).upper()
            if "ACTIVE" in state_str:
                break
            if "FAILED" in state_str:
                raise RuntimeError("Gemini មិនអាចអានឯកសារវីដេអូផ្នែកនេះបានទេ។")
            time.sleep(1)

        for model_name in models_to_try:
            for attempt in range(3):
                try:
                    response = client.models.generate_content(
                        model=model_name,
                        contents=[uploaded_file, prompt],
                    )
                    raw_text = getattr(response, "text", None) or ""
                    return clean_khmer_text(raw_text)
                except Exception as e:
                    last_error = e
                    err_str = str(e)
                    if "503" in err_str or "UNAVAILABLE" in err_str or "429" in err_str:
                        time.sleep(2 * (attempt + 1))
                        continue
                    else:
                        break
        raise last_error or RuntimeError("មិនអាចបកប្រែបានទេ")
    finally:
        if uploaded_file:
            try:
                client.files.delete(name=uploaded_file.name)
            except Exception:
                pass


async def _edge_tts_save(text: str, voice: str, out_mp3: str):
    communicate = edge_tts.Communicate(text, voice)
    await communicate.save(out_mp3)


def synthesize_khmer_voice(text: str, voice_choice: str, out_mp3: str):
    if not text.strip():
        subprocess.run(
            ["ffmpeg", "-y", "-f", "lavfi", "-i", "anullsrc=r=24000:cl=mono", "-t", "1", out_mp3],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        return

    voice_map = {
        "female": "km-KH-SreymomNeural",
        "male": "km-KH-PisethNeural",
    }
    selected_voice = voice_map.get(voice_choice, "km-KH-SreymomNeural")

    try:
        asyncio.run(_edge_tts_save(text, selected_voice, out_mp3))
    except Exception:
        tts = gTTS(text=text, lang="km")
        tts.save(out_mp3)


def get_media_duration(file_path: str) -> float:
    cmd = [
        "ffprobe", "-v", "error", "-show_entries", "format=duration",
        "-of", "default=noprint_wrappers=1:nokey=1", file_path
    ]
    res = subprocess.run(cmd, capture_output=True, text=True)
    try:
        return float(res.stdout.strip())
    except Exception:
        return 0.0


def process_video_job(job_id: str, input_path: str, voice_choice: str, orig_volume: float):
    job_work_dir = os.path.join(WORK_FOLDER, job_id)
    os.makedirs(job_work_dir, exist_ok=True)
    output_filename = f"khmer_dubbed_{job_id}.mp4"
    final_output_path = os.path.join(OUTPUT_FOLDER, output_filename)

    try:
        JOBS[job_id]["status"] = "processing"
        JOBS[job_id]["progress"] = 5
        JOBS[job_id]["message"] = "កំពុងពិនិត្យ និងបំបែកវីដេអូជាផ្នែកខ្លីៗ..."

        chunk_pattern = os.path.join(job_work_dir, "chunk_%03d.mp4")
        split_cmd = [
            "ffmpeg", "-y", "-i", input_path,
            "-c", "copy",
            "-f", "segment",
            "-segment_time", "20",
            "-reset_timestamps", "1",
            chunk_pattern,
        ]
        split_res = subprocess.run(split_cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if split_res.returncode != 0:
            fallback_split_cmd = [
                "ffmpeg", "-y", "-i", input_path,
                "-c:v", "libx264", "-preset", "ultrafast",
                "-c:a", "aac", "-b:a", "128k",
                "-f", "segment",
                "-segment_time", "20",
                chunk_pattern,
            ]
            split_res = subprocess.run(fallback_split_cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

            
            
            
            
            
        
        
        if split_res.returncode != 0:
            raise RuntimeError("មិនអាចអាន ឬកាត់វីដេអូនេះបានទេ។ សូមសាកល្បងវីដេអូ MP4 ផ្សេង។")

        chunks = sorted(glob.glob(os.path.join(job_work_dir, "chunk_*.mp4")))
        total_chunks = len(chunks)
        if total_chunks == 0:
            raise RuntimeError("រកមិនឃើញផ្នែកវីដេអូបន្ទាប់ពីកាត់ទេ។")

        dubbed_chunks = []
        full_khmer_transcript = []

        from concurrent.futures import ThreadPoolExecutor, as_completed

        def _process_one_chunk(args):
            idx, chunk_path = args
            
            base_pct = 10 + int((idx / total_chunks) * 75)
            JOBS[job_id]["progress"] = base_pct
            JOBS[job_id]["message"] = f"កំពុងបកប្រែផ្នែកទី {idx + 1}/{total_chunks}..."

            khmer_text = generate_khmer_script_with_retry(chunk_path) or ""
            tts_path = os.path.join(job_work_dir, f"tts_{idx:04d}.mp3")
            if khmer_text.strip():
                synthesize_khmer_voice(khmer_text, tts_path, voice_choice)

            vid_dur = get_media_duration(chunk_path)
            tts_dur = get_media_duration(tts_path) if os.path.exists(tts_path) else 0
            dubbed_chunk_path = os.path.join(job_work_dir, f"dubbed_{idx:04d}.mp4")

            atempo_filter = "anull"
            if vid_dur > 0 and tts_dur > vid_dur * 1.05:
                speed = min(tts_dur / vid_dur, 1.35)
                atempo_filter = f"atempo={speed:.2f}"

            mix_cmd = [
                "ffmpeg", "-y",
                "-i", chunk_path,
                "-i", tts_path,
                "-filter_complex",
                f"[0:a]volume={orig_volume}[orig];[1:a]{atempo_filter},volume=1.0[dub];[orig][dub]amix=inputs=2:duration=first[aout]",
                "-map", "0:v", "-map", "[aout]",
                "-c:v", "copy", "-c:a", "aac", "-b:a", "128k",
                dubbed_chunk_path
            ]
            mix_res = subprocess.run(mix_cmd, capture_output=True, text=True)
            if mix_res.returncode != 0:
                fallback_cmd = [
                    "ffmpeg", "-y",
                    "-i", chunk_path,
                    "-i", tts_path,
                    "-map", "0:v", "-map", "1:a",
                    "-c:v", "copy", "-c:a", "aac", "-b:a", "128k",
                    dubbed_chunk_path
                ]
                subprocess.run(fallback_cmd, check=True, capture_output=True, text=True)

            return idx, khmer_text, dubbed_chunk_path

        results = [None] * total_chunks
        with ThreadPoolExecutor(max_workers=min(3, total_chunks)) as executor:
            futures = [executor.submit(_process_one_chunk, (idx, p)) for idx, p in enumerate(chunks)]
            for fut in as_completed(futures):
                idx, khmer_text, dubbed_chunk_path = fut.result()
                results[idx] = (khmer_text, dubbed_chunk_path)

        for khmer_text, dubbed_chunk_path in results:
            if khmer_text:
                full_khmer_transcript.append(khmer_text)
            dubbed_chunks.append(dubbed_chunk_paargs    
            
            
            

            
            
                

            
            

            
            

            
            
            

            
            
                
                

            
                
                
                
                
                
                
                
                
            
            
            
                
                    
                    
                    
                    
                
                

            

        JOBS[job_id]["progress"] = 90
        JOBS[job_id]["message"] = "កំពុងផ្គុំវីដេអូ និងសំឡេងខ្មែរចូលគ្នា..."

        concat_list_path = os.path.join(job_work_dir, "concat.txt")
        with open(concat_list_path, "w", encoding="utf-8") as f:
            for dc in dubbed_chunks:
                safe_dc = dc.replace("'", "'\\''")
                f.write(f"file '{safe_dc}'\n")

        concat_cmd = [
            "ffmpeg", "-y", "-f", "concat", "-safe", "0",
            "-i", concat_list_path,
            "-c:v", "libx264", "-preset", "ultrafast", "-crf", "26",
            "-c:a", "aac", "-b:a", "128k",
            final_output_path
        ]
        subprocess.run(concat_cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

        JOBS[job_id]["progress"] = 100
        JOBS[job_id]["status"] = "completed"
        JOBS[job_id]["message"] = "បញ្ចូលសំឡេងខ្មែររួចរាល់ 100%!"
        JOBS[job_id]["video_url"] = f"/outputs/{output_filename}"
        JOBS[job_id]["transcript"] = "\n\n".join(full_khmer_transcript)

    except Exception as e:
        JOBS[job_id]["status"] = "error"
        JOBS[job_id]["message"] = f"មានបញ្ហាក្នុងពេលដំណើរការ៖ {str(e)}"
    finally:
        try:
            if os.path.exists(input_path):
                os.remove(input_path)
            shutil.rmtree(job_work_dir, ignore_errors=True)
        except Exception:
            pass


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/start-dubbing", methods=["POST"])
def start_dubbing():
    if "video" not in request.files:
        return jsonify({"error": "សូមជ្រើសរើសឯកសារវីដេអូជាមុនសិន"}), 400

    file = request.files["video"]
    if not file or file.filename == "":
        return jsonify({"error": "មិនទាន់បានជ្រើសរើសឯកសារវីដេអូទេ"}), 400

    voice_choice = request.form.get("voice", "female")
    try:
        orig_volume = float(request.form.get("orig_volume", "0.0"))
    except ValueError:
        orig_volume = 0.0

    job_id = str(uuid.uuid4())[:8]
    safe_name = secure_filename(file.filename) or f"video_{job_id}.mp4"
    input_path = os.path.join(UPLOAD_FOLDER, f"{job_id}_{safe_name}")
    file.save(input_path)

    JOBS[job_id] = {
        "status": "queued",
        "progress": 1,
        "message": "កំពុងចាប់ផ្តើមដំណើរការ...",
        "video_url": None,
        "transcript": "",
    }

    thread = threading.Thread(
        target=process_video_job,
        args=(job_id, input_path, voice_choice, orig_volume),
        daemon=True,
    )
    thread.start()

    return jsonify({"job_id": job_id})


@app.route("/status/<job_id>")
def job_status(job_id):
    job = JOBS.get(job_id)
    if not job:
        return jsonify({"status": "error", "message": "រកមិនឃើញការងារនេះទេ"}), 404
    return jsonify(job)


@app.route("/outputs/<filename>")
def serve_output(filename):
    return send_from_directory(OUTPUT_FOLDER, filename)


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 10000))
    app.run(host="0.0.0.0", port=port)
    
