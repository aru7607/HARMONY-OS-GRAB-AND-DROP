import cv2
import mediapipe as mp
from mediapipe.tasks import python
from mediapipe.tasks.python import vision
import subprocess
import threading
import time
import io
import os
import mss
from PIL import Image
import win32clipboard
from flask import Flask, jsonify, send_file

script_dir = os.path.dirname(os.path.abspath(__file__))
model_path = os.path.join(script_dir, "hand_landmarker.task")
ss_folder = os.path.join(script_dir, "airdrop_shots")
os.makedirs(ss_folder, exist_ok=True)

state = {"source": None, "file_path": None, "last_action": 0}
app = Flask(__name__)

def get_wifi_device():
    out = subprocess.check_output(["adb", "devices"]).decode()
    for line in out.splitlines():
        if "\tdevice" in line and ":" in line:
            return line.split("\t")[0]
    return None

def copy_to_clipboard(image_path):
    image = Image.open(image_path)
    output = io.BytesIO()
    image.convert("RGB").save(output, "BMP")
    data = output.getvalue()[14:]
    output.close()
    win32clipboard.OpenClipboard()
    win32clipboard.EmptyClipboard()
    win32clipboard.SetClipboardData(win32clipboard.CF_DIB, data)
    win32clipboard.CloseClipboard()

def grab_from_phone():
    device = get_wifi_device()
    if not device:
        print("[!] Phone ADB se connected nahi hai!")
        return False
    filename = os.path.join(ss_folder, f"phone_{int(time.time())}.png")
    with open(filename, "wb") as f:
        subprocess.run(["adb", "-s", device, "exec-out", "screencap", "-p"], stdout=f)
    if os.path.exists(filename) and os.path.getsize(filename) > 0:
        state["source"] = "phone"
        state["file_path"] = filename
        print(f"[GRABBED] Phone SS: {os.path.basename(filename)}")
        return True
    return False

def grab_from_laptop():
    filename = os.path.join(ss_folder, f"laptop_{int(time.time())}.png")
    with mss.MSS() as sct:
        sct.shot(mon=1, output=filename)
    state["source"] = "laptop"
    state["file_path"] = filename
    print(f"[GRABBED] Laptop SS: {os.path.basename(filename)}")
    return True

HTML_PAGE = """
<!DOCTYPE html>
<html>
<head>
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>Air Grab & Drop</title>
  <style>
    body { margin: 0; background: #0f172a; color: #fff; font-family: sans-serif; text-align: center; }
    video { width: 100%; max-width: 400px; transform: scaleX(-1); border-radius: 16px; margin-top: 10px; }
    #status { font-size: 17px; padding: 14px; font-weight: bold; color: #38bdf8; }
    img { max-width: 90%; border-radius: 12px; margin-top: 10px; border: 2px solid #38bdf8; }
  </style>
  <script type="module">
    import { HandLandmarker, FilesetResolver } from "https://cdn.jsdelivr.net/npm/@mediapipe/tasks-vision@0.10.0";

    const video = document.getElementById("cam");
    const status = document.getElementById("status");
    const preview = document.getElementById("preview");
    let detector, lastTrigger = 0;

    async function init() {
      try {
        status.innerText = "1/2 Camera start ho raha hai...";
        const stream = await navigator.mediaDevices.getUserMedia({ video: { facingMode: "user" } });
        video.srcObject = stream;

        status.innerText = "2/2 AI model load ho raha hai...";
        const vision = await FilesetResolver.forVisionTasks("https://cdn.jsdelivr.net/npm/@mediapipe/tasks-vision@0.10.0/wasm");
        detector = await HandLandmarker.createFromOptions(vision, {
          baseOptions: { modelAssetPath: "/model.task", delegate: "GPU" },
          runningMode: "VIDEO",
          numHands: 1
        });
        video.addEventListener("loadeddata", predict);
        if (video.readyState >= 2) predict();
        status.innerText = "Ready! Fist = Grab Phone | Open Palm = Drop Laptop SS";
      } catch (e) {
        status.innerText = "Error: " + e.message;
      }
    }

    function isFist(lm) {
      return [8,12,16,20].every((t, i) => lm[t].y > lm[[6,10,14,18][i]].y);
    }
    function isOpen(lm) {
      return [8,12,16,20].every((t, i) => lm[t].y < lm[[6,10,14,18][i]].y);
    }

    async function predict() {
      const now = Date.now();
      const res = detector.detectForVideo(video, now);
      if (res.landmarks && res.landmarks.length > 0 && now - lastTrigger > 2500) {
        const lm = res.landmarks[0];
        if (isFist(lm)) {
          lastTrigger = now;
          status.innerText = "Grabbing Phone Screenshot...";
          const r = await fetch("/phone_grab", { method: "POST" });
          const d = await r.json();
          status.innerText = d.ok ? "Grabbed! Ab Laptop pe palm kholo." : "ADB connected nahi hai!";
        } else if (isOpen(lm)) {
          lastTrigger = now;
          const r = await fetch("/phone_drop");
          const d = await r.json();
          if (d.ok) {
            status.innerText = "Dropped Laptop Screenshot!";
            preview.src = "/latest_image?t=" + now;
            preview.style.display = "inline-block";
          }
        }
      }
      requestAnimationFrame(predict);
    }
    init();
  </script>
</head>
<body>
  <div id="status">Starting...</div>
  <video id="cam" autoplay playsinline></video>
  <br><img id="preview" style="display:none;" />
</body>
</html>
"""

@app.route("/")
def index():
    return HTML_PAGE

@app.route("/model.task")
def serve_model():
    return send_file(model_path)

@app.route("/phone_grab", methods=["POST"])
def phone_grab():
    return jsonify({"ok": grab_from_phone()})

@app.route("/phone_drop")
def phone_drop():
    if state["source"] == "laptop" and state["file_path"]:
        device = get_wifi_device()
        if device:
            subprocess.run(["adb", "-s", device, "push", state["file_path"], "/sdcard/Download/"], stdout=subprocess.DEVNULL)
        state["source"] = None
        return jsonify({"ok": True})
    return jsonify({"ok": False})

@app.route("/latest_image")
def latest_image():
    if state["file_path"] and os.path.exists(state["file_path"]):
        return send_file(state["file_path"], mimetype="image/png")
    return "", 404

def run_server():
    app.run(host="0.0.0.0", port=5000, debug=False, use_reloader=False)

def run_laptop_cam():
    base_options = python.BaseOptions(model_asset_path=model_path)
    options = vision.HandLandmarkerOptions(base_options=base_options, num_hands=1, min_hand_detection_confidence=0.75)
    detector = vision.HandLandmarker.create_from_options(options)
    cap = cv2.VideoCapture(0)

    is_fist = lambda lm: all(lm[t].y > lm[p].y for t, p in zip([8, 12, 16, 20], [6, 10, 14, 18]))
    is_open = lambda lm: all(lm[t].y < lm[p].y for t, p in zip([8, 12, 16, 20], [6, 10, 14, 18]))

    while cap.isOpened():
        ret, frame = cap.read()
        if not ret:
            break
        frame = cv2.flip(frame, 1)
        h, w, _ = frame.shape
        rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
        result = detector.detect(mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb))

        now = time.time()
        if result.hand_landmarks and (now - state["last_action"] > 2.5):
            for lm in result.hand_landmarks:
                for pt in lm:
                    cv2.circle(frame, (int(pt.x * w), int(pt.y * h)), 4, (0, 255, 0), -1)

                if is_fist(lm) and state["source"] != "laptop":
                    state["last_action"] = now
                    grab_from_laptop()
                elif is_open(lm) and state["source"] == "phone" and state["file_path"]:
                    state["last_action"] = now
                    print("[DROPPED] Opening Phone SS on Laptop...")
                    copy_to_clipboard(state["file_path"])
                    subprocess.Popen(["start", "", state["file_path"]], shell=True)
                    state["source"] = None

        cv2.imshow("Laptop Air Grab & Drop (Press Q to quit)", frame)
        if cv2.waitKey(1) & 0xFF == ord('q'):
            break

    cap.release()
    cv2.destroyAllWindows()

if __name__ == "__main__":
    threading.Thread(target=run_server, daemon=True).start()
    run_laptop_cam()