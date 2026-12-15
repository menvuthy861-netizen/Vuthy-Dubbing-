import os
from flask import Flask, request, render_template_string
from google import genai

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 50 * 1024 * 1024  # កំណត់ទំហំ Upload អតិបរមា 50MB

UPLOAD_FOLDER = "/tmp/uploads"
os.makedirs(UPLOAD_FOLDER, exist_ok=True)

api_key = os.environ.get("GEMINI_API_KEY")
client = genai.Client(api_key=api_key) if api_key else None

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
      border: 1px solid #ddd6c7;
      border-radius: 10px;
      padding: 16px;
      margin-bottom: 18px;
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
  </style>
</head>
<body>
  <div class="container">

    <div class="card">
      <h2>បកប្រែអត្ថបទ / ស្រីប ចិន ទៅ ខ្មែរ</h2>
      <form method="POST">
        <input type="hidden" name="action" value="translate_text" />
        <textarea name="cn_text" placeholder="បញ្ចូលអត្ថបទភាសាចិននៅទីនេះ...">{{ cn_text }}</textarea>
        <button type="submit">បកប្រែទៅជាភាសាខ្មែរ</button>
      </form>

      <h3>លទ្ធផលភាសាខ្មែរ៖</h3>
      <div class="result-box">{{ kh_result if kh_result else "រង់ចាំការបកប្រែ..." }}</div>
    </div>

    <div class="card">
      <h2>ជំហានទី ១៖ បញ្ចូលវីដេអូចិន និងកំណត់សំឡេង Dubbing</h2>
      <form method="POST" enctype="multipart/form-data">
        <input type="hidden" name="action" value="prepare_video" />

        <label for="video_file">ជ្រើសរើស File វីដេអូ (MP4 / MOV)</label>
        <input id="video_file" type="file" name="video_file" accept="video/*" required />

        <label for="voice_choice">ជ្រើសរើសសំឡេងភាសាខ្មែរ</label>
        <select id="voice_choice" name="voice_choice">
          <option value="female_natural" {% if voice_choice == "female_natural" %}selected{% endif %}>សំឡេងស្រីធម្មជាតិ (Natural Female)</option>
          <option value="male_natural" {% if voice_choice == "male_natural" %}selected{% endif %}>សំឡេងប្រុសធម្មជាតិ (Natural Male)</option>
        </select>

        <label for="bg_volume">កម្រិតសំឡេងផ្ទៃខាងក្រោយ (Background / Music)</label>
        <select id="bg_volume" name="bg_volume">
          {% for pct in [0, 20, 40, 60, 80, 100] %}
            <option value="{{ pct }}" {% if bg_volume == pct %}selected{% endif %}>{{ pct }}%</option>
          {% endfor %}
        </select>

        <button type="submit">ផ្ទុកវីដេអូ និងរក្សាការកំណត់</button>
      </form>

      {% if video_error %}
        <div class="error-box">{{ video_error }}</div>
      {% endif %}

      {% if video_summary %}
        <div class="info-box">{{ video_summary }}</div>
      {% endif %}
    </div>

  </div>
</body>
</html>
"""

def translate_cn_to_kh(text: str) -> str:
    if not client:
        return "មិនទាន់បានកំណត់ GEMINI_API_KEY នៅឡើយទេ។"
    response = client.models.generate_content(
        model="gemini-2.5-flash",
        contents=f"បកប្រែអត្ថបទភាសាចិនខាងក្រោមទៅជាភាសាខ្មែរឱ្យធម្មជាតិ និងងាយស្តាប់សម្រាប់និទាន ឬ Dubbing វីដេអូ៖\n\n{text}",
    )
    return response.text or ""

@app.route("/", methods=["GET", "POST"])
def index():
    cn_text = ""
    kh_result = ""
    voice_choice = "female_natural"
    bg_volume = 20
    video_summary = ""
    video_error = ""

    if request.method == "POST":
        action = request.form.get("action", "translate_text")
        voice_choice = request.form.get("voice_choice", "female_natural")
        try:
            bg_volume = int(request.form.get("bg_volume", 20))
        except ValueError:
            bg_volume = 20

        if action == "translate_text":
            cn_text = request.form.get("cn_text", "").strip()
            if cn_text:
                kh_result = translate_cn_to_kh(cn_text)

        elif action == "prepare_video":
            uploaded = request.files.get("video_file")
            if not uploaded or not uploaded.filename:
                video_error = "សូមជ្រើសរើស File វីដេអូជាមុនសិន។"
            else:
                safe_name = os.path.basename(uploaded.filename)
                save_path = os.path.join(UPLOAD_FOLDER, safe_name)
                uploaded.save(save_path)
                file_size_mb = os.path.getsize(save_path) / (1024 * 1024)
                voice_label = "សំឡេងស្រីធម្មជាតិ" if voice_choice == "female_natural" else "សំឡេងប្រុសធម្មជាតិ"
                video_summary = (
                    f"បានទទួលវីដេអូ៖ {safe_name} ({file_size_mb:.2f} MB)\n"
                    f"ភាសាដើម៖ Chinese → ភាសាគោលដៅ៖ Khmer\n"
                    f"សំឡេងដែលបានជ្រើស៖ {voice_label}\n"
                    f"កម្រិតសំឡេងផ្ទៃខាងក្រោយ៖ {bg_volume}%\n"
                    f"ស្ថានភាព៖ រួចរាល់សម្រាប់ជំហានទី ២ (ផ្តាច់សំឡេង / ស្គាល់សំឡេងចិន និងបកប្រែ)។"
                )

    return render_template_string(
        HTML_PAGE,
        cn_text=cn_text,
        kh_result=kh_result,
        voice_choice=voice_choice,
        bg_volume=bg_volume,
        video_summary=video_summary,
        video_error=video_error,
    )

if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port)
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Vuthy Dubbing - CN to KH</title>
  <style>
    body { font-family: sans-serif; max-width: 700px; margin: 24px auto; padding: 0 16px; }
    textarea { width: 100%; height: 120px; padding: 10px; font-size: 16px; }
    button { padding: 10px 18px; font-size: 16px; margin-top: 10px; cursor: pointer; }
    pre { background: #f4f4f4; padding: 12px; white-space: pre-wrap; }
  </style>
</head>
<body>
  <h2>បកប្រែអត្ថបទ / ស្គ្រីប ចិន ទៅ ខ្មែរ</h2>
  <textarea id="cnText" placeholder="បញ្ចូលអត្ថបទភាសាចិននៅទីនេះ..."></textarea><br>
  <button onclick="translateText()">បកប្រែទៅជាភាសាខ្មែរ</button>
  <h3>លទ្ធផលភាសាខ្មែរ៖</h3>
  <pre id="result">រង់ចាំការបកប្រែ...</pre>

  <script>
    async function translateText() {
      const text = document.getElementById("cnText").value.trim();
      const resBox = document.getElementById("result");
      if (!text) return;
      resBox.textContent = "កំពុងបកប្រែ...";
      const r = await fetch("/translate", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ text })
      });
      const data = await r.json();
      resBox.textContent = data.khmer || data.error || "មានបញ្ហា";
    }
  </script>
</body>
</html>
"""

@app.get("/")
def home():
    return render_template_string(HTML_PAGE)

@app.post("/translate")
def translate():
    if not client:
        return jsonify({"error": "រកមិនឃើញ GEMINI_API_KEY ក្នុង Environment Variables"}), 500
    data = request.get_json(silent=True) or {}
    text = (data.get("text") or "").strip()
    if not text:
        return jsonify({"error": "សូមបញ្ចូលអត្ថបទ"}), 400

    prompt = (
        "Translate the following Chinese text into natural, clear Khmer suitable "
        "for voiceover/dubbing. Return only the Khmer translation:\n\n" + text
    )
    response = client.models.generate_content(
        model="gemini-3.5-flash-lite",
  contents=prompt,
    )
    return jsonify({"khmer": response.text})

if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port)
  
