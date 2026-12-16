import os
import re
import os
import subprocess
import uuid
from flask import Flask, request, render_template_string, jsonify, send_from_directory
from werkzeug.utils import secure_filename
from google import genai
import edge_tts
from gtts import gTTS
import asyncio
app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 50 * 1024 * 1024

UPLOAD_FOLDER = "/tmp/uploads"
OUTPUT_FOLDER = "/tmp/outputs"
os.makedirs(UPLOAD_FOLDER, exist_ok=True)
os.makedirs(OUTPUT_FOLDER, exist_ok=True)

api_key = (os.environ.get("GEMINI_API_KEY") or "").strip()
client = genai.Client(api_key=api_key) if api_key else None
print("DEBUG GEMINI_API_KEY len:", len(api_key))

VOICE_MAP = {
    "female_natural": "km-KM-PisethNeural",   # Fallback / natural voice
    "male_natural": "km-KM-SreymomNeural",
}

HTML_PAGE = """
<!DOCTYPE html>
<html lang="km">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>Vuthy Dubbing - CN to KH</title>
  <style>
    body {
      font-family: Arial, sans-serif;
      background: #faf8f2;
      color: #1f1f1f;
      margin: 0;
      padding: 16px;
    }
    .container {
      max-width: 680px;
      margin: 0 auto;
    }
    .card {
      background: #ffffff;
      border: 1px solid #e0ddd5;
      border-radius: 10px;
      padding: 16px;
      margin-bottom: 16px;
    }
    h2 {
      margin-top: 0;
      font-size: 20px;
    }
    label {
      display: block;
      font-weight: bold;
      margin-top: 12px;
      margin-bottom: 6px;
    }
    textarea, select, input[type="file"] {
      width: 100%;
      box-sizing: border-box;
      padding: 10px;
      border: 1px solid #bdbdbd;
      border-radius: 6px;
      font-size: 15px;
      background: #fff;
    }
    textarea {
      min-height: 120px;
    }
    button {
      margin-top: 14px;
      padding: 10px 16px;
      font-size: 15px;
      font-weight: bold;
      border: 1px solid #888;
      border-radius: 6px;
      background: #ececec;
      cursor: pointer;
    }
    .result-box {
      margin-top: 12px;
      padding: 12px;
      background: #f1f1f1;
      border-radius: 6px;
      white-space: pre-wrap;
      line-height: 1.6;
    }
    .info-box {
      margin-top: 12px;
      padding: 12px;
      background: #eef6ee;
      border: 1px solid #b7dfb7;
      border-radius: 6px;
      line-height: 1.6;
    }
    .error-box {
      margin-top: 12px;
      padding: 12px;
      background: #fdecec;
      border: 1px solid #f0b2b2;
      border-radius: 6px;
      color: #9b1c1c;
    }
    .media-links {
      margin-top: 12px;
      display: flex;
      flex-direction: column;
      gap: 8px;
    }
  </style>
</head>
<body>
  <div class="container">
    <div class="card">
      <h2>បកប្រែអត្ថបទ / ស្គ្រីប ចិន ទៅ ខ្មែរ</h2>
      <form method="POST" action="/">
        <input type="hidden" name="action" value="translate_text" />
        <textarea name="cn_text" placeholder="បញ្ចូលអត្ថបទភាសាចិននៅទីនេះ...">{{ cn_text }}</textarea>
        <button type="submit">បកប្រែទៅជាភាសាខ្មែរ</button>
      </form>
      <h3>លទ្ធផលភាសាខ្មែរ៖</h3>
      <div class="result-box">{{ kh_result }}</div>
    </div>

    <div class="card">
      <h2>បញ្ចូលវីដេអូចិន និងបង្កើតសំឡេង + អក្សរខ្មែរ</h2>
      <form method="POST" action="/" enctype="multipart/form-data">
        <input type="hidden" name="action" value="prepare_video" />

        <label for="video_file">ជ្រើសរើសវីដេអូ (MP4, MOV, MKV...)</label>
        <input id="video_file" type="file" name="video_file" accept="video/*" />

        <label for="voice_choice">ជ្រើសរើសសំឡេងខ្មែរ</label>
        <select id="voice_choice" name="voice_choice">
          <option value="female_natural" {% if voice_choice == "female_natural" %}selected{% endif %}>សំឡេងធម្មជាតិ (ស្រី)</option>
          <option value="male_natural" {% if voice_choice == "male_natural" %}selected{% endif %}>សំឡេងធម្មជាតិ (ប្រុស)</option>
        </select>

        <label for="bg_volume">កម្រិតសំឡេងផ្ទៃក្រោយ (សំឡេងដើម 0%)</label>
        <select id="bg_volume" name="bg_volume">
          {% for pct in [0, 20, 40, 60] %}
            <option value="{{ pct }}" {% if bg_volume == pct %}selected{% endif %}>{{ pct }}%</option>
          {% endfor %}
        </select>

        <button type="submit">ដំណើរការបកប្រែអក្សរ និងសំឡេងខ្មែរ</button>
      </form>

      {% if video_error %}
        <div class="error-box">{{ video_error }}</div>
      {% endif %}

      {% if video_summary %}
        <div class="info-box">{{ video_summary }}</div>
      {% endif %}

      {% if kh_subtitles %}
        <h3>អក្សរខ្មែរ (Subtitles / Script)៖</h3>
        <div class="result-box">{{ kh_subtitles }}</div>
      {% endif %}

      {% if audio_file or video_out_file %}
        <div class="media-links">
          {% if audio_file %}
            <a href="/outputs/{{ audio_file }}" download>ទាញយកសំឡេងខ្មែរ (MP3)</a>
          {% endif %}
          {% if video_out_file %}
            <a href="/outputs/{{ video_out_file }}" download>ទាញយកវីដេអូដែលបានបញ្ចូលសំឡេងខ្មែរ (MP4)</a>
          {% endif %}
        </div>
      {% endif %}
    </div>
  </div>
</body>
</html>
"""


def translate_cn_to_kh(text: str) -> str:
    if not client:
        return "មិនទាន់បានកំណត់ GEMINI_API_KEY នៅឡើយទេ។"
    prompt = (
        "បកប្រែអត្ថបទភាសាចិនខាងក្រោមទៅជាភាសាខ្មែរធម្មជាតិ សម្រាប់ការបញ្ចូលសំឡេង/វីដេអូ "
        "ដោយរក្សាអត្ថន័យច្បាស់លាស់ និងផ្ដល់តែអត្ថបទខ្មែរប៉ុណ្ណោះ៖\n\n"
        f"{text}"
    )
    response = client.models.generate_content(
        model="gemini-3.5-flash-lite",
        contents=prompt,
    )
    return (response.text or "").strip()


def transcribe_and_translate_video(video_path: str) -> str:
    if not client:
        raise RuntimeError("មិនទាន់បានកំណត់ GEMINI_API_KEY នៅឡើយទេ។")
    uploaded_file = client.files.upload(file=video_path)
    try:
        prompt = (
            "សូមស្ដាប់សំឡេងភាសាចិនពីវីដេអូនេះ រួចបកប្រែជាភាសាខ្មែរធម្មជាតិសម្រាប់ធ្វើជាអក្សររត់/ស្គ្រីបវីដេអូ។ "
            "ផ្ដល់តែអត្ថបទភាសាខ្មែរស្អាត អានងាយស្រួល ដោយមិនបាច់បន្ថែមពាក្យអធិប្បាយក្រៅសាច់រឿងទេ។"
        )
        response = client.models.generate_content(
            model="gemini-3.5-flash-lite",
            contents=[uploaded_file, prompt],
        )
        return (response.text or "").strip()
    finally:
        try:
            client.files.delete(name=uploaded_file.name)
        except Exception:
            pass


async def _generate_kh_tts(text: str, voice_name: str, out_mp3: str):
        clean_text = re.sub(r"\s+", " ", (text or "")).strip()
        if not clean_text:
            clean_text = "គ្មានអត្ថបទសម្រាប់អានទេ។"

        chosen_voice = (voice_name or "").strip()
        if chosen_voice not in ("km-KH-SreymomNeural", "km-KH-PisethNeural"):
            chosen_voice = "km-KH-SreymomNeural"

        try:
            communicate = edge_tts.Communicate(clean_text, chosen_voice)
            await communicate.save(out_mp3)
            return out_mp3
        except Exception as e:
            print("EDGE_TTS_FALLBACK_TO_GTTS:", e)
            try:
                tts = gTTS(text=clean_text, lang="km")
                tts.save(out_mp3)
                return out_mp3
            except Exception as gtts_err:
                print("GTTS_ERROR:", gtts_err)
                raise
                
   
        
 
    

 
        
       
              

def generate_kh_voice(kh_text: str, voice_choice: str, out_mp3: str) -> None:
    voice_name = VOICE_MAP.get(voice_choice, "km-KM-PisethNeural")
    asyncio.run(_generate_kh_tts(kh_text, voice_name, out_mp3))


def mix_audio_and_video(input_video: str, kh_mp3: str, bg_volume_pct: int, out_mp4: str) -> bool:
    bg_factor = max(0.0, min(1.0, bg_volume_pct / 100.0))
    cmd = [
        "ffmpeg",
        "-y",
        "-i", input_video,
        "-i", kh_mp3,
        "-filter_complex",
        f"[0:a]volume={bg_factor}[bg];[1:a]volume=1.0[vo];[bg][vo]amix=inputs=2:duration=first:dropout_transition=2[aout]",
        "-map", "0:v:0",
        "-map", "[aout]",
        "-c:v", "copy",
        "-c:a", "aac",
        "-b:a", "128k",
        out_mp4,
    ]
    res = subprocess.run(cmd, capture_output=True, text=True)
    return res.returncode == 0 and os.path.exists(out_mp4)


@app.route("/", methods=["GET", "POST"])
def index():
    cn_text = ""
    kh_result = ""
    kh_subtitles = ""
    voice_choice = "female_natural"
    bg_volume = 20
    video_summary = ""
    video_error = ""
    audio_file = ""
    video_out_file = ""

    if request.method == "POST":
        action = request.form.get("action", "")
        voice_choice = request.form.get("voice_choice", "female_natural")
        try:
            bg_volume = int(request.form.get("bg_volume", "20"))
        except ValueError:
            bg_volume = 20

        if action == "translate_text":
            cn_text = (request.form.get("cn_text") or "").strip()
            if cn_text:
                kh_result = translate_cn_to_kh(cn_text)

        elif action == "prepare_video":
            uploaded = request.files.get("video_file")
            if not uploaded or not uploaded.filename:
                video_error = "សូមជ្រើសរើសឯកសារវីដេអូជាមុនសិន។"
            else:
                job_id = uuid.uuid4().hex[:8]
                safe_name = secure_filename(uploaded.filename) or "video.mp4"
                save_path = os.path.join(UPLOAD_FOLDER, f"{job_id}_{safe_name}")
                uploaded.save(save_path)
                file_size_mb = os.path.getsize(save_path) / (1024 * 1024)

                try:
                    kh_subtitles = transcribe_and_translate_video(save_path)
                    mp3_name = f"{job_id}_kh_voice.mp3"
                    mp3_path = os.path.join(OUTPUT_FOLDER, mp3_name)
                    generate_kh_voice(kh_subtitles, voice_choice, mp3_path)
                    audio_file = mp3_name

                    mp4_name = f"{job_id}_kh_dubbed.mp4"
                    mp4_path = os.path.join(OUTPUT_FOLDER, mp4_name)
                    mixed_ok = mix_audio_and_video(save_path, mp3_path, bg_volume, mp4_path)
                    if mixed_ok:
                        video_out_file = mp4_name

                    voice_label = "សំឡេងធម្មជាតិ (ស្រី)" if voice_choice == "female_natural" else "សំឡេងធម្មជាតិ (ប្រុស)"
                    video_summary = (
                        f"បានទទួលវីដេអូ៖ {safe_name} ({file_size_mb:.2f} MB)\n"
                        f"ភាសាដើម៖ Chinese -> ភាសាគោលដៅ៖ Khmer\n"
                        f"សំឡេងដែលបានជ្រើស៖ {voice_label}\n"
                        f"កម្រិតសំឡេងផ្ទៃក្រោយ៖ {bg_volume}% (សំឡេងដើម 0%)\n"
                        f"ស្ថានភាព៖ {'បានបង្កើតអក្សរខ្មែរ សំឡេង និងវីដេអូរួចរាល់!' if mixed_ok else 'បានបង្កើតអក្សរខ្មែរ និងសំឡេង MP3 រួចរាល់ (មិនមាន ffmpeg សម្រាប់ផ្គុំ MP4)។'}"
                    )
                except Exception as exc:
                    video_error = f"មានបញ្ហាក្នុងពេលដំណើរការ៖ {exc}"

    return render_template_string(
        HTML_PAGE,
        cn_text=cn_text,
        kh_result=kh_result,
        kh_subtitles=kh_subtitles,
        voice_choice=voice_choice,
        bg_volume=bg_volume,
        video_summary=video_summary,
        video_error=video_error,
        audio_file=audio_file,
        video_out_file=video_out_file,
    )


@app.get("/outputs/<path:filename>")
def download_output(filename: str):
    return send_from_directory(OUTPUT_FOLDER, filename, as_attachment=True)


@app.get("/")
def home():
    return index()


@app.post("/translate")
def translate():
    if not client:
        return jsonify({"error": "រកមិនឃើញ GEMINI_API_KEY"}), 500
    data = request.get_json(silent=True) or {}
    text = (data.get("text") or "").strip()
    if not text:
        return jsonify({"error": "សូមបញ្ចូលអត្ថបទ"}), 400
    prompt = (
        "Translate the following Chinese text to natural Khmer "
        "for voiceover/dubbing. Return only the Khmer translation:\n\n"
        f"{text}"
    )
    response = client.models.generate_content(
        model="gemini-2.5-flash",
        contents=prompt,
    )
    return jsonify({"khmer": (response.text or "").strip()})


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 10000))
    app.run(host="0.0.0.0", port=port)
  
