
import os
import uuid
import json
import re
import subprocess
import threading
import time
import shutil
import asyncio
from pathlib import Path

from flask import Flask, request, jsonify, render_template, send_from_directory
from werkzeug.utils import secure_filename
from google import genai
from google.genai import types
import edge_tts

ROOT = Path(__file__).parent
WORK = Path(os.getenv("WORK_DIR", "/tmp/vuthy-khmer-dub"))
UPLOAD = WORK / "uploads"
OUT = WORK / "outputs"

UPLOAD.mkdir(parents=True, exist_ok=True)
OUT.mkdir(parents=True, exist_ok=True)

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 500 * 1024 * 1024

MODEL = os.getenv("GEMINI_MODEL", "gemini-3.8-flash")

KEY = os.getenv("GEMINI_API_KEY")
JOBS = {}

EXTS = {".mp4", ".mov", ".mkv", ".webm", ".avi"}


def cmd(args):
    p = subprocess.run(args, capture_output=True, text=True)
    if p.returncode:
        raise RuntimeError((p.stderr or "FFmpeg error")[-1600:])
    return p.stdout


def worker(jid, src, dst, voice_mode):
    try:
        if not KEY:
            raise RuntimeError("សូមកំណត់ GEMINI_API_KEY នៅលើ Server ជាមុនសិន។")

        if not shutil.which("ffmpeg"):
            raise RuntimeError("Server ត្រូវដំឡើង FFmpeg ជាមុន។")

        JOBS[jid].update(
            progress=5,
            message="កំពុងដកសំឡេងពីវីដេអូ..."
        )

        wav = WORK / f"{jid}.wav"

        cmd([
            "ffmpeg", "-y", "-i", str(src),
            "-vn", "-ac", "1", "-ar", "16000",
            "-c:a", "pcm_s16le", str(wav)
        ])

        JOBS[jid].update(
            progress=15,
            message="Gemini កំពុងស្គាល់ និងបកប្រែភាសាចិន..."
        )

        client = genai.Client(api_key=KEY)
        af = client.files.upload(
            file=str(wav),
            config={"mime_type": "audio/wav"}
        )

        for _ in range(60):
            state = getattr(
                getattr(af, "state", None),
                "name",
                "ACTIVE"
            )

            if "FAILED" in state:
                raise RuntimeError("Gemini មិនអាចអានសំឡេងបានទេ។")

            if "PROCESSING" not in state:
                break

            time.sleep(2)
            af = client.files.get(name=af.name)

        prompt = """
ស្តាប់សំឡេងចិន ហើយបកប្រែជាខ្មែរនិយាយធម្មជាតិ។
ត្រឡប់តែ JSON តាមទម្រង់៖

{"segments":[
{"start":0.0,"end":2.0,"speaker":"A",
"gender":"male","zh":"中文","km":"អត្ថបទខ្មែរ"}
]}

ដាក់គ្រប់ប្រយោគតាមលំដាប់ពេលវេលា។
start/end គិតជាវិនាទី។
កំណត់ speaker A/B/C ឲ្យថេរតាមតួអង្គ។
gender មានតែ male ឬ female។
កុំដាក់តន្ត្រី ឬសំឡេងបែបផែន។
កុំសរសេរអ្វីក្រៅ JSON។
"""

        res = client.models.generate_content(
            model=MODEL,
            contents=[af, prompt],
            config=types.GenerateContentConfig(
                temperature=0.1,
                response_mime_type="application/json"
            )
        )

        txt = re.sub(
            r"^```(?:json)?\s*|\s*```$",
            "",
            res.text.strip(),
            flags=re.I
        )

        data = json.loads(
            txt[txt.find("{"):txt.rfind("}") + 1]
        )

        segs = data.get("segments", [])

        if not segs:
            raise RuntimeError("មិនរកឃើញសន្ទនាសម្រាប់បកប្រែទេ។")

        voices = {
            "male": "km-KH-PisethNeural",
            "female": "km-KH-SreymomNeural"
        }

        pieces = []

        JOBS[jid].update(
            progress=35,
            message=f"រកឃើញ {len(segs)} ប្រយោគ។ កំពុងបង្កើតសំឡេងខ្មែរ..."
        )

        for i, s in enumerate(segs):
            text = str(s.get("km", "")).strip()

            if not text:
                continue

            gender = str(s.get("gender", "female")).lower()
            voice = voices["male"] if gender == "male" else voices["female"]

            if voice_mode in ("male", "female"):
                voice = voices[voice_mode]

            mp3 = WORK / f"{jid}-{i}.mp3"

            asyncio.run(
                edge_tts.Communicate(text, voice).save(str(mp3))
            )

            wavpart = WORK / f"{jid}-{i}.wav"

            cmd([
                "ffmpeg", "-y", "-i", str(mp3),
                "-ar", "48000", str(wavpart)
            ])

            pieces.append((
                max(0, float(s.get("start", 0))),
                wavpart
            ))

            JOBS[jid].update(
                progress=35 + int(43 * (i + 1) / len(segs)),
                message=f"បង្កើតសំឡេងខ្មែរ {i+1}/{len(segs)}..."
            )

        if not pieces:
            raise RuntimeError("មិនមានសំឡេងខ្មែរដើម្បីបង្កើតទេ។")

        JOBS[jid].update(
            progress=82,
            message="កំពុងបញ្ចូលសំឡេង និងបម្លែងជា 720p..."
        )

        inputs = ["-i", str(src)]

        for _, p in pieces:
            inputs += ["-i", str(p)]

        filters = []
        labels = []

        for n, (start, _) in enumerate(pieces, 1):
            delay = int(start * 1000)
            filters.append(
                f"[{n}:a]adelay={delay}|{delay}[a{n}]"
            )
            labels.append(f"[a{n}]")

        filters.append(
            "".join(labels)
            + f"amix=inputs={len(labels)}:duration=longest:normalize=0[dub]"
        )

        cmd([
            "ffmpeg", "-y"
        ] + inputs + [
            "-filter_complex", ";".join(filters),
            "-map", "0:v:0",
            "-map", "[dub]",
            "-c:v", "libx264",
            "-preset", "veryfast",
            "-vf", "scale=-2:720",
            "-c:a", "aac",
            "-b:a", "128k",
            "-shortest",
            "-movflags", "+faststart",
            str(dst)
        ])

        JOBS[jid].update(
            status="done",
            progress=100,
            message="រួចរាល់! អាចទាញយក MP4 បាន។",
            download=f"/download/{jid}"
        )

    except Exception as e:
        JOBS[jid].update(
            status="error",
            message=str(e)
        )

    finally:
        try:
            wav.unlink(missing_ok=True)
        except Exception:
            pass


@app.get("/")
def home():
    return render_template("index.html")


@app.post("/start-dubbing")
@app.post("/start")

def start():
    f = request.files.get("video")

    if not f or not f.filename:
        return jsonify(error="សូមជ្រើសរើសវីដេអូ។"), 400

    ext = Path(secure_filename(f.filename)).suffix.lower()

    if ext not in EXTS:
        return jsonify(
            error="គាំទ្រ MP4, MOV, MKV, WEBM, AVI ប៉ុណ្ណោះ។"
        ), 400

    jid = uuid.uuid4().hex
    src = UPLOAD / f"{jid}{ext}"
    dst = OUT / f"{jid}.mp4"

    f.save(src)

    JOBS[jid] = {
        "status": "running",
        "progress": 1,
        "message": "ទទួលបានវីដេអូហើយ..."
    }

    threading.Thread(
        target=worker,
        args=(jid, src, dst, request.form.get("voice_mode", "auto")),
        daemon=True
    ).start()

    return jsonify(job_id=jid)


@app.get("/status/<jid>")
def status(jid):
    return jsonify(
        JOBS.get(jid, {
            "status": "error",
            "message": "រកមិនឃើញការងារ។"
        })
    )


@app.get("/download/<jid>")
def download(jid):
    p = OUT / f"{jid}.mp4"

    if not p.exists():
        return "មិនទាន់រួចរាល់", 404

    return send_from_directory(
        OUT,
        p.name,
        as_attachment=True,
        download_name="Vuthy-Khmer-Dub-720p.mp4"
    )


@app.errorhandler(413)
def too_big(e):
    return jsonify(error="ឯកសារលើស 500MB។"), 413


if __name__ == "__main__":
    app.run(
        host="0.0.0.0",
        port=int(os.getenv("PORT", 5000))
    )
