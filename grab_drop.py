import cv2
import mediapipe as mp
from mediapipe.tasks import python
from mediapipe.tasks.python import vision
import subprocess
import threading
import time
import io
import os
import socket
import mss
import winsound
from PIL import Image
import win32clipboard
from flask import Flask, jsonify, send_file

script_dir = os.path.dirname(os.path.abspath(__file__))
model_path = os.path.join(script_dir, "hand_landmarker.task")
ss_folder = os.path.join(script_dir, "airdrop_shots")
os.makedirs(ss_folder, exist_ok=True)

state = {
    "source": None,
    "file_path": None,
    "last_action": 0,
    "prev_laptop_pose": None
}
app = Flask(__name__)

def get_local_ip():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
    except Exception:
        ip = "127.0.0.1"
    finally:
        s.close()
    return ip

def get_wifi_device():
    out = subprocess.check_output(["adb", "devices"]).decode()
    for line in out.splitlines():
        if "\tdevice" in line and ":" in line:
            return line.split("\t")[0]
    return None

def play_feedback(mode="grab"):
    if mode == "grab":
        winsound.Beep(750, 90)
        winsound.Beep(1050, 110)
    else:
        winsound.Beep(1050, 90)
        winsound.Beep(1400, 140)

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
        play_feedback("grab")
        print(f"[GRABBED] Phone SS: {os.path.basename(filename)}")
        return True
    return False

def grab_from_laptop():
    filename = os.path.join(ss_folder, f"laptop_{int(time.time())}.png")
    with mss.MSS() as sct:
        sct.shot(mon=1, output=filename)
    state["source"] = "laptop"
    state["file_path"] = filename
    play_feedback("grab")
    print(f"[GRABBED] Laptop SS: {os.path.basename(filename)}")
    return True

HTML_PAGE = """
<!DOCTYPE html>
<html>
<head>
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>Harmony Air Grab</title>
  <style>
    body { margin: 0; background: #050811; color: #fff; font-family: system-ui, sans-serif; text-align: center; overflow: hidden; }
    .ring { position: relative; display: inline-block; margin-top: 18px; border-radius: 24px; padding: 4px; background: linear-gradient(135deg, #38bdf8, #818cf8, #c084fc); box-shadow: 0 0 30px rgba(56,189,248,0.4); }
    video { width: 88vw; max-width: 360px; transform: scaleX(-1); border-radius: 20px; display: block; background: #000; }
    #status { font-size: 16px; padding: 16px; font-weight: 600; color: #e2e8f0; letter-spacing: 0.3px; }
    #flash { position: fixed; inset: 0; background: radial-gradient(circle, rgba(56,189,248,0.45) 0%, transparent 75%); opacity: 0; pointer-events: none; transition: opacity 0.35s ease; }
    img { max-width: 85vw; max-height: 42vh; border-radius: 16px; margin-top: 8px; border: 2px solid #38bdf8; box-shadow: 0 10px 25px rgba(0,0,0,0.6); }
  </style>
  <script type="module">
    import { HandLandmarker, FilesetResolver } from "https://cdn.jsdelivr.net/npm/@mediapipe/tasks-vision@0.10.0";

    const video = document.getElementById("cam");
    const status = document.getElementById("status");
    const preview = document.getElementById("preview");
    const flash = document.getElementById("flash");
    let detector, lastTrigger = 0, prevPose = null;

    function triggerGlow() {
      flash.style.opacity = "1";
      if (navigator.vibrate) navigator.vibrate([40, 30, 60]);
      setTimeout(() => flash.style.opacity = "0", 350);
    }

    async function init() {
      try {
        status.innerText = "Camera & AI Engine load ho raha hai...";
        if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
          throw new Error("HTTPS link (https://...) use karo!");
        }
        const stream = await navigator.mediaDevices.getUserMedia({ video: { facingMode: "user" } });
        video.srcObject = stream;
        const vision = await FilesetResolver.forVisionTasks("https://cdn.jsdelivr.net/npm/@mediapipe/tasks-vision@0.10.0/wasm");
        detector = await HandLandmarker.createFromOptions(vision, {
          baseOptions: { modelAssetPath: "/model.task", delegate: "GPU" },
          runningMode: "VIDEO",
          numHands: 1
        });
        video.addEventListener("loadeddata", predict);
        if (video.readyState >= 2) predict();
        status.innerText = "Ready: Haath khol kar mutthi band karo (Grab) | Mutthi kholo (Drop)";
      } catch (e) {
        status.innerText = "Error: " + e.message;
      }
    }

    function getPose(lm) {
      const fist = [8,12,16,20].every((t, i) => lm[t].y > lm[[6,10,14,18][i]].y);
      const open = [8,12,16,20].every((t, i) => lm[t].y < lm[[6,10,14,18][i]].y);
      if (fist) return "FIST";
      if (open) return "OPEN";
      return null;
    }

    async function predict() {
      const now = Date.now();
      const res = detector.detectForVideo(video, now);
      if (res.landmarks && res.landmarks.length > 0) {
        const pose = getPose(res.landmarks[0]);
        if (pose && now - lastTrigger > 2200) {
          if (prevPose === "OPEN" && pose === "FIST") {
            lastTrigger = now;
            triggerGlow();
            status.innerText = "Grabbing screen...";
            const r = await fetch("/phone_grab", { method: "POST" });
            const d = await r.json();
            status.innerText = d.ok ? "Captured! Ab Laptop par haath kholo." : "Wi-Fi ADB disconnected hai!";
          } else if (prevPose === "FIST" && pose === "OPEN") {
            lastTrigger = now;
            const r = await fetch("/phone_drop");
            const d = await r.json();
            if (d.ok) {
              triggerGlow();
              status.innerText = "Dropped! Gallery mein save ho gaya.";
              preview.src = "/latest_image?t=" + now;
              preview.style.display = "inline-block";
            }
          }
        }
        if (pose) prevPose = pose;
      }
      requestAnimationFrame(predict);
    }
    init();
  </script>
</head>
<body>
  <div id="flash"></div>
  <div id="status">Initializing Harmony Air Grab...</div>
  <div class="ring"><video id="cam" autoplay playsinline></video></div>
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
            remote_path = f"/sdcard/Pictures/{os.path.basename(state['file_path'])}"
            subprocess.run(["adb", "-s", device, "push", state["file_path"], remote_path], stdout=subprocess.DEVNULL)
            subprocess.run([
                "adb", "-s", device, "shell", "am", "broadcast",
                "-a", "android.intent.action.MEDIA_SCANNER_SCAN_FILE",
                "-d", f"file://{remote_path}"
            ], stdout=subprocess.DEVNULL)
            play_feedback("drop")
        state["source"] = None
        return jsonify({"ok": True})
    return jsonify({"ok": False})

@app.route("/latest_image")
def latest_image():
    if state["file_path"] and os.path.exists(state["file_path"]):
        return send_file(state["file_path"], mimetype="image/png")
    return "", 404

def run_server():
    app.run(host="0.0.0.0", port=5000, debug=False, use_reloader=False, ssl_context="adhoc")

def get_pose(lm):
    fist = all(lm[t].y > lm[p].y for t, p in zip([8, 12, 16, 20], [6, 10, 14, 18]))
    open_hand = all(lm[t].y < lm[p].y for t, p in zip([8, 12, 16, 20], [6, 10, 14, 18]))
    if fist: return "FIST"
    if open_hand: return "OPEN"
    return None

def run_laptop_cam():
    base_options = python.BaseOptions(model_asset_path=model_path)
    options = vision.HandLandmarkerOptions(base_options=base_options, num_hands=1, min_hand_detection_confidence=0.75)
    detector = vision.HandLandmarker.create_from_options(options)
    cap = cv2.VideoCapture(0)
    banner_text = "Ready: Open Palm -> Fist (Grab) | Fist -> Open Palm (Drop)"
    banner_timer = 0

    while cap.isOpened():
        ret, frame = cap.read()
        if not ret:
            break
        frame = cv2.flip(frame, 1)
        h, w, _ = frame.shape
        rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
        result = detector.detect(mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb))

        now = time.time()
        if result.hand_landmarks:
            lm = result.hand_landmarks[0]
            for pt in lm:
                cv2.circle(frame, (int(pt.x * w), int(pt.y * h)), 4, (56, 189, 248), -1)

            pose = get_pose(lm)
            if pose and (now - state["last_action"] > 2.2):
                if state["prev_laptop_pose"] == "OPEN" and pose == "FIST":
                    state["last_action"] = now
                    if grab_from_laptop():
                        banner_text = "GRABBED! Ab Phone par mutthi kholo"
                        banner_timer = now + 3
                elif state["prev_laptop_pose"] == "FIST" and pose == "OPEN" and state["source"] == "phone" and state["file_path"]:
                    state["last_action"] = now
                    play_feedback("drop")
                    copy_to_clipboard(state["file_path"])
                    subprocess.Popen(["start", "", state["file_path"]], shell=True)
                    state["source"] = None
                    banner_text = "DROPPED & Copied to Clipboard!"
                    banner_timer = now + 3

            if pose:
                state["prev_laptop_pose"] = pose

        overlay = frame.copy()
        cv2.rectangle(overlay, (0, 0), (w, 45), (15, 23, 42), -1)
        cv2.addWeighted(overlay, 0.75, frame, 0.25, 0, frame)
        display_msg = banner_text if now < banner_timer else ("Holding: " + state["source"].upper() if state["source"] else "Harmony Air Grab Active")
        cv2.putText(frame, display_msg, (15, 30), cv2.FONT_HERSHEY_SIMPLEX, 0.65, (56, 189, 248), 2)

        cv2.imshow("Harmony Air Grab (Q to quit)", frame)
        if cv2.waitKey(1) & 0xFF == ord('q'):
            break

    cap.release()
    cv2.destroyAllWindows()

if __name__ == "__main__":
    local_ip = get_local_ip()
    print(f"\n[SERVER READY] Phone browser mein ye HTTPS URL kholo: https://{local_ip}:5000\n")
    threading.Thread(target=run_server, daemon=True).start()
    run_laptop_cam()
