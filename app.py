import os
from flask import Flask, request, jsonify, render_template_string
from google import genai

app = Flask(__name__)

api_key = os.environ.get("GEMINI_API_KEY")
client = genai.Client(api_key=api_key) if api_key else None

HTML_PAGE = """
<!doctype html>
<html>
<head>
  <meta charset="utf-8">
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
        model="gemini-2.5-flash",
        contents=prompt,
    )
    return jsonify({"khmer": response.text})

if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port)
  
