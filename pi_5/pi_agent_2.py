import os
import sys
import time
import shutil
import select
import signal
import termios
import tty
import threading
import subprocess
import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry
import re
import numpy as np

from inference_2 import (
    Pi5VoiceSecurityPipeline,
    preprocess_audio_stream,
    compute_fbank,
    SILENCE_COSINE_THRESHOLD,
    SPEAKER_THRESHOLD,
    DEEPFAKE_THRESHOLD
)

# ==============================================================================
# 1. CAU HINH HE THONG VA TU DONG QUET THIET BI MICRO & LOA USB
# ==============================================================================
SERVER_URL = os.environ.get("SERVER_URL", "https://sprite-founder-copartner.ngrok-free.dev").rstrip("/")
PI_API_KEY = os.environ.get("PI_API_KEY", "")
POLL_INTERVAL = 0.5  # Kiem tra moi 0.5s bang ket noi Keep-Alive

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(BASE_DIR, "data", "users")
TEMP_CALLS_DIR = os.path.join(BASE_DIR, "temp_calls")
ALERT_DIR = os.path.join(BASE_DIR, "canh_bao")

os.makedirs(DATA_DIR, exist_ok=True)
os.makedirs(TEMP_CALLS_DIR, exist_ok=True)
os.makedirs(ALERT_DIR, exist_ok=True)

OUTPUT_CALL_WAV = os.path.join(TEMP_CALLS_DIR, "current_call.wav")
FALLBACK_AUDIO_B = os.path.join(BASE_DIR, "test", "real_mic_test.wav")

ALERT_FILES = {
    "DEEPFAKE": os.path.join(ALERT_DIR, "DEEPFAKE.mp3"),
    "NOT_MATCHED": os.path.join(ALERT_DIR, "NOT_MATCHED.mp3"),
}


def detect_usb_mic_device() -> str:
    """
    Tu dong quet danh sach card ghi am (arecord -l) de tim thiet bi micro USB,
    khong gan cung card/device.
    """
    try:
        out = subprocess.check_output(["arecord", "-l"], stderr=subprocess.STDOUT, text=True)
        usb_cards = []
        all_cards = []
        for line in out.splitlines():
            m = re.search(r"card\s+(\d+):.*?device\s+(\d+):", line, re.IGNORECASE)
            if m:
                dev_str = f"plughw:{m.group(1)},{m.group(2)}"
                all_cards.append((dev_str, line.strip()))
                if "usb" in line.lower() or "mic" in line.lower() or "audio" in line.lower():
                    usb_cards.append((dev_str, line.strip()))

        if usb_cards:
            chosen, desc = usb_cards[0]
            print(f"[MIC SCAN] Tu dong phat hien Micro USB: {chosen} ({desc})")
            return chosen
        if all_cards:
            chosen, desc = all_cards[-1]
            print(f"[MIC SCAN] Tu dong chon thiet bi ghi am: {chosen} ({desc})")
            return chosen
    except Exception as e:
        print(f"[MIC SCAN] Khong quet duoc arecord -l ({e}), dung thiet bi mac dinh 'default'.")
    return "default"


def detect_usb_speaker_device() -> str:
    """
    Tu dong quet danh sach card phat am thanh (aplay -l) de tim Loa USB,
    bo qua cong HDMI.
    """
    try:
        out = subprocess.check_output(["aplay", "-l"], stderr=subprocess.STDOUT, text=True)
        usb_cards = []
        all_cards = []
        for line in out.splitlines():
            m = re.search(r"card\s+(\d+):.*?device\s+(\d+):", line, re.IGNORECASE)
            if m and "hdmi" not in line.lower():
                dev_str = f"plughw:{m.group(1)},{m.group(2)}"
                all_cards.append((dev_str, line.strip()))
                if any(k in line.lower() for k in ("usb", "speaker", "audio", "headphone")):
                    usb_cards.append((dev_str, line.strip()))

        if usb_cards:
            chosen, desc = usb_cards[0]
            print(f"[SPEAKER SCAN] Tu dong phat hien Loa USB: {chosen} ({desc})")
            return chosen
        if all_cards:
            chosen, desc = all_cards[-1]
            print(f"[SPEAKER SCAN] Tu dong chon thiet bi phat: {chosen} ({desc})")
            return chosen
    except Exception as e:
        print(f"[SPEAKER SCAN] Khong quet duoc aplay -l ({e}), dung thiet bi mac dinh 'default'.")
    return "default"


def create_http_session() -> requests.Session:
    """Tao HTTP Session giu ket noi Keep-Alive va tu dong thu lai khi ngrok chap chon."""
    sess = requests.Session()
    headers = {
        "ngrok-skip-browser-warning": "true",
        "Connection": "keep-alive",
    }
    if PI_API_KEY:
        headers["X-Pi-Key"] = PI_API_KEY
    sess.headers.update(headers)

    retry_strategy = Retry(
        total=2,
        backoff_factor=0.2,
        status_forcelist=[502, 503, 504],
        allowed_methods=["GET", "POST"]
    )
    adapter = HTTPAdapter(max_retries=retry_strategy, pool_connections=4, pool_maxsize=4)
    sess.mount("https://", adapter)
    sess.mount("http://", adapter)
    return sess


HTTP = create_http_session()


# ==============================================================================
# 2. BO PHAT AM THANH CANH BAO MP3 (DEEPFAKE.mp3 / NOT_MATCHED.mp3) RA LOA USB
# ==============================================================================
class AlertSoundPlayer:
    """Phat file MP3 canh bao ra thiet bi Loa USB da quet duoc."""
    def __init__(self, speaker_device: str = "default"):
        self.speaker_device = speaker_device
        self.proc = None

    def _build_play_cmd(self, mp3_path: str):
        if shutil.which("mpg123"):
            if self.speaker_device != "default":
                return ["mpg123", "-q", "-a", self.speaker_device, mp3_path]
            return ["mpg123", "-q", mp3_path]
        if shutil.which("ffmpeg") and shutil.which("aplay"):
            dev_flag = f"-D {self.speaker_device}" if self.speaker_device != "default" else ""
            return ["bash", "-c", f'ffmpeg -loglevel quiet -i "{mp3_path}" -f wav - | aplay -q {dev_flag}']
        if shutil.which("pw-play"):
            return ["pw-play", mp3_path]
        if shutil.which("paplay"):
            return ["paplay", mp3_path]
        if shutil.which("ffplay"):
            return ["ffplay", "-nodisp", "-autoexit", "-loglevel", "error", mp3_path]
        if shutil.which("cvlc"):
            return ["cvlc", "--play-and-exit", "--quiet", mp3_path]
        return None

    def play(self, verdict: str):
        mp3_path = ALERT_FILES.get(verdict)
        if not mp3_path:
            return

        if not os.path.exists(mp3_path):
            print(f"[!] Khong tim thay file am thanh canh bao: {mp3_path}")
            return

        cmd = self._build_play_cmd(mp3_path)
        if not cmd:
            print("[!] Khong tim thay trinh phat am thanh (mpg123 / ffmpeg+aplay / pw-play) tren Pi 5.")
            return

        self.stop()
        try:
            env = os.environ.copy()
            env.setdefault("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")
            env.setdefault("DISPLAY", ":0")
            self.proc = subprocess.Popen(
                cmd,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
                env=env
            )
            time.sleep(0.15)
            if self.proc.poll() is not None:
                err = self.proc.stderr.read().decode(errors="ignore").strip()
                print(f"[!] Trinh phat am thanh thoat som ({cmd[0]}): {err}")
            else:
                print(f"[ALERT AUDIO] >>> Dang phat am thanh canh bao ra [{self.speaker_device}] ({cmd[0]}): {os.path.basename(mp3_path)}")
        except Exception as e:
            print(f"[!] Loi khi phat am thanh canh bao ({mp3_path}): {e}")

    def stop(self):
        if self.proc is not None:
            if self.proc.poll() is None:
                self.proc.terminate()
                try:
                    self.proc.wait(timeout=1)
                except Exception:
                    self.proc.kill()
            if self.proc.stderr:
                self.proc.stderr.close()
            self.proc = None


# ==============================================================================
# 3. BO LANG NGHE PHIM TAT CO DINH (NUT SPACE DE TAT CHUONG TRINH)
# ==============================================================================
class SpaceKeyListener:
    """Lang nghe phim SPACE non-blocking tren Terminal/SSH de tat he thong an toan."""
    def __init__(self):
        self.stop_event = threading.Event()
        self.old_settings = None
        self.is_tty = sys.stdin.isatty()
        self.thread = None

    def start(self):
        if not self.is_tty:
            return
        try:
            self.old_settings = termios.tcgetattr(sys.stdin)
            tty.setcbreak(sys.stdin.fileno())
            self.thread = threading.Thread(target=self._watch_keys, daemon=True)
            self.thread.start()
        except Exception as e:
            print(f"[!] Khong bat duoc che do phim tat terminal: {e}")

    def _watch_keys(self):
        while not self.stop_event.is_set():
            try:
                rlist, _, _ = select.select([sys.stdin], [], [], 0.1)
                if rlist:
                    ch = sys.stdin.read(1)
                    if ch == " ":
                        print("\n\n[SPACE] >>> DA NHAN NUT SPACE! Dang tat Pi Agent an toan...")
                        self.stop_event.set()
                        break
            except Exception:
                break

    def restore(self):
        self.stop_event.set()
        if self.is_tty and self.old_settings is not None:
            try:
                termios.tcsetattr(sys.stdin, termios.TCSADRAIN, self.old_settings)
            except Exception:
                pass


# ==============================================================================
# 4. BO GHI AM TRUC TIEP THEO TRANG THAI CUOC GOI (IN_CALL -> CALL_ENDED)
# ==============================================================================
class DirectCallRecorder:
    """
    Chi bat micro ghi am truc tiep ra file WAV khi nhan tin hieu IN_CALL (nhac may),
    va ngat ngay lap tuc khi nhan CALL_ENDED (gac may).
    """
    def __init__(self, device, output_path=OUTPUT_CALL_WAV):
        self.device = device
        self.output_path = output_path
        self.process = None
        self.start_time = 0.0
        self.active_session = False

    @property
    def is_recording(self) -> bool:
        return self.process is not None and self.process.poll() is None

    def start_recording(self):
        if self.is_recording or self.active_session:
            return

        if os.path.exists(self.output_path):
            try:
                os.remove(self.output_path)
            except Exception:
                pass

        cmd = [
            "arecord",
            "-D", self.device,
            "-f", "S16_LE",
            "-r", "16000",
            "-c", "1",
            "-t", "wav",
            self.output_path
        ]
        self.start_time = time.time()
        self.active_session = True
        self.process = subprocess.Popen(
            cmd,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE
        )
        time.sleep(0.15)
        if self.process.poll() is not None:
            err = self.process.stderr.read().decode(errors="ignore").strip()
            print(f"[RECORDER] [!] Loi khoi dong micro ({self.device}): {err}")
        else:
            print(f"[RECORDER] >>> BAT DAU GHI AM CUOC GOI ({self.device})...")

    def stop_recording(self):
        self.active_session = False
        if self.process is None:
            return None

        duration = time.time() - self.start_time
        if self.process.poll() is None:
            self.process.send_signal(signal.SIGINT)
            try:
                self.process.wait(timeout=2)
            except Exception:
                self.process.kill()
        if self.process.stderr:
            self.process.stderr.close()
        self.process = None

        time.sleep(0.25)
        if os.path.exists(self.output_path) and os.path.getsize(self.output_path) > 44:
            size = os.path.getsize(self.output_path)
            print(f"[RECORDER] >>> DUNG GHI AM! Thoi luong: {duration:.2f}s | Kich thuoc: {size} bytes.")
            return self.output_path

        print(f"[RECORDER] [!] Khong co du lieu am thanh hop le (thoi luong: {duration:.2f}s).")
        return None

    def shutdown(self):
        self.active_session = False
        if self.process is not None:
            if self.process.poll() is None:
                self.process.terminate()
                try:
                    self.process.wait(timeout=1)
                except Exception:
                    self.process.kill()
            if self.process.stderr:
                self.process.stderr.close()
            self.process = None


# ==============================================================================
# 5. CAC HAM DONG BO DU LIEU & SUY LUAN AI PHAN TANG (CASCADE EARLY-EXIT)
# ==============================================================================
def normalize_phone(phone_str):
    if not phone_str:
        return ""
    clean = re.sub(r'[^0-9+]', '', phone_str.strip())
    if clean.startswith('+84'):
        clean = '0' + clean[3:]
    elif clean.startswith('84') and len(clean) > 9:
        clean = '0' + clean[2:]
    return clean


def extract_embedding_from_clean_audio(pipeline, y_clean):
    if pipeline.takes_raw_waveform:
        wav_input = y_clean[np.newaxis, :].astype(np.float32)
        emb = pipeline.ort_sess.run(None, {pipeline.onnx_input_name: wav_input})[0].squeeze()
    else:
        fbank = compute_fbank(y_clean)
        emb = pipeline.ort_sess.run(None, {pipeline.onnx_input_name: fbank})[0].squeeze()

    emb = emb / (np.linalg.norm(emb) + 1e-10)
    return emb


def get_or_create_reference_embedding(pipeline, local_wav_a, cache_emb_path):
    if os.path.exists(cache_emb_path):
        try:
            return np.load(cache_emb_path)
        except Exception:
            pass

    y_clean_a = preprocess_audio_stream(local_wav_a)
    emb_a = extract_embedding_from_clean_audio(pipeline, y_clean_a)
    np.save(cache_emb_path, emb_a)
    return emb_a


def sync_all_data_on_startup(pipeline):
    """
    Kiem tra toan bo thu muc data/users khi khoi dong:
    1. Thieu hoac sai kich thuoc file mau -> Goi Server tai ve va tao embedding.npy.
    2. Thua (user hoac SDT khong con tren Server) -> Xoa sach khoi Pi 5.
    """
    print("\n[SYNC] Dang kiem tra va dong bo du lieu voi Server...")
    try:
        res = HTTP.get(f"{SERVER_URL}/api/pi_sync_profiles", timeout=10)
        if res.status_code != 200:
            print(f"[!] Khong lay duoc danh sach dong bo (HTTP {res.status_code}). Giu nguyen du lieu hien co.")
            return False

        payload = res.json()
        profiles = payload.get("profiles", [])
        expected_map = {}

        for p in profiles:
            u = (p.get("username") or "").strip()
            ph = normalize_phone(p.get("relative_phone", ""))
            if u and ph and p.get("audio_url"):
                expected_map.setdefault(u, {})[ph] = p

        # --- BUOC A: XOA DU LIEU THUA TREN PI ---
        if os.path.exists(DATA_DIR):
            for local_user in os.listdir(DATA_DIR):
                user_dir = os.path.join(DATA_DIR, local_user)
                if not os.path.isdir(user_dir):
                    continue

                if local_user not in expected_map:
                    shutil.rmtree(user_dir, ignore_errors=True)
                    print(f"    [-] Da xoa thu muc user thua: {local_user}")
                    continue

                relatives_root = os.path.join(user_dir, "relatives")
                if os.path.isdir(relatives_root):
                    for local_phone in os.listdir(relatives_root):
                        phone_dir = os.path.join(relatives_root, local_phone)
                        if local_phone not in expected_map[local_user]:
                            shutil.rmtree(phone_dir, ignore_errors=True)
                            print(f"    [-] Da xoa du lieu SDT thua: {local_user}/relatives/{local_phone}")
                        else:
                            for fname in os.listdir(phone_dir):
                                if fname not in ("sample.wav", "embedding.npy"):
                                    os.remove(os.path.join(phone_dir, fname))
                else:
                    shutil.rmtree(user_dir, ignore_errors=True)

        # --- BUOC B: KIEM TRA THIEU / SAI LECH & TAI TU SERVER ---
        downloaded_count = 0
        verified_count = 0

        for u, phones_dict in expected_map.items():
            for ph, info in phones_dict.items():
                rel_dir = os.path.join(DATA_DIR, u, "relatives", ph)
                os.makedirs(rel_dir, exist_ok=True)
                local_wav = os.path.join(rel_dir, "sample.wav")
                local_emb = os.path.join(rel_dir, "embedding.npy")
                expected_size = info.get("file_size", -1)

                need_download = True
                if os.path.exists(local_wav):
                    actual_size = os.path.getsize(local_wav)
                    if actual_size > 0 and (expected_size <= 0 or actual_size == expected_size):
                        need_download = False

                if need_download:
                    full_url = f"{SERVER_URL}{info['audio_url']}"
                    print(f"    [+] Dang tai file thieu/cap nhat: {u}/{ph} <- {full_url}")
                    dl = HTTP.get(full_url, timeout=15)
                    if dl.status_code == 200 and len(dl.content) > 0:
                        with open(local_wav, "wb") as f:
                            f.write(dl.content)
                        if os.path.exists(local_emb):
                            os.remove(local_emb)
                        downloaded_count += 1
                    else:
                        print(f"    [!] Loi tai file {full_url} (HTTP {dl.status_code})")
                        continue

                if os.path.exists(local_wav) and not os.path.exists(local_emb):
                    get_or_create_reference_embedding(pipeline, local_wav, local_emb)

                verified_count += 1

        print(f"[SYNC HOAN TAT] Hop le: {verified_count} ho so | Tai moi/cap nhat: {downloaded_count} file.\n")
        return True

    except Exception as e:
        print(f"[!] Loi trong qua trinh dong bo du lieu ban dau: {e}\n")
        return False


def fetch_call_profile_from_server(fallback_data):
    try:
        res = HTTP.get(f"{SERVER_URL}/api/pi_get_pending_call", timeout=5)
        if res.status_code == 200:
            latest = res.json()
            if latest.get("has_call"):
                return latest
    except Exception as e:
        print(f"[-] Loi goi lai Server lay thong tin ho so: {e}")
    return fallback_data


def sync_reference_audio(username, phone, audio_url, cache_emb_path):
    user_relative_dir = os.path.join(DATA_DIR, username, "relatives", phone)
    os.makedirs(user_relative_dir, exist_ok=True)
    local_wav_a = os.path.join(user_relative_dir, "sample.wav")

    full_url = f"{SERVER_URL}{audio_url}"
    try:
        res = HTTP.get(full_url, timeout=10)
        if res.status_code == 200 and len(res.content) > 0:
            need_write = True
            if os.path.exists(local_wav_a):
                with open(local_wav_a, "rb") as old_f:
                    if old_f.read() == res.content:
                        need_write = False

            if need_write:
                with open(local_wav_a, "wb") as f:
                    f.write(res.content)
                if os.path.exists(cache_emb_path):
                    os.remove(cache_emb_path)
                print(f"[+] Da cap nhat Audio A moi ({len(res.content)} bytes) tai: {local_wav_a}")
            return local_wav_a
    except Exception as e:
        print(f"[-] Loi ket noi tai Audio A tu Server: {e}")

    if os.path.exists(local_wav_a) and os.path.getsize(local_wav_a) > 0:
        return local_wav_a
    return None


def _branch_biometric(pipeline, local_wav_a, local_wav_b, cache_emb_path):
    """Luong 1: Sinh trac nguoi than (ECAPA-TDNN - 4 CPU threads)."""
    t0 = time.perf_counter()
    emb_a = get_or_create_reference_embedding(pipeline, local_wav_a, cache_emb_path)
    y_clean_b = preprocess_audio_stream(local_wav_b)
    emb_b = extract_embedding_from_clean_audio(pipeline, y_clean_b)
    sim_score = float(np.dot(emb_b, emb_a))
    ms = (time.perf_counter() - t0) * 1000.0
    return sim_score, ms


def _branch_antispoof(pipeline, local_wav_b):
    """Luong 2: Phat hien gia mao AI (Wav2Vec 2.0 XLS-R 300M 5 tang + AASIST - 4 CPU threads)."""
    t0 = time.perf_counter()
    _, fake_llr = pipeline.detect_deepfake(local_wav_b)
    ms = (time.perf_counter() - t0) * 1000.0
    return fake_llr, ms


def evaluate_full_call_cascade(pipeline, local_wav_a, local_wav_b, cache_emb_path):
    """
    Chay phan tang dung som (Cascade Early-Exit):
    1. Chay ECAPA-TDNN truoc (4 luong CPU).
    2. Neu im lang (< 0.08) hoac khong phai nguoi than (< 0.50) -> Dung ngay, bo qua W2V2-AASIST.
    3. Chi chay W2V2-AASIST khi giong noi khop nguoi than (>= 0.50).
    """
    t_start = time.perf_counter()
    sim_score, bio_ms = _branch_biometric(pipeline, local_wav_a, local_wav_b, cache_emb_path)

    if sim_score < SPEAKER_THRESHOLD:
        total_ms = (time.perf_counter() - t_start) * 1000.0
        print(f"    [Toi uu Early-Exit] Tong={total_ms:.1f}ms (ECAPA={bio_ms:.1f}ms | Bo qua W2V2-AASIST)")
        return sim_score, 0.0

    fake_llr, spoof_ms = _branch_antispoof(pipeline, local_wav_b)
    total_ms = (time.perf_counter() - t_start) * 1000.0
    print(f"    [Hieu nang phan tang] Tong={total_ms:.1f}ms (ECAPA={bio_ms:.1f}ms + W2V2-AASIST={spoof_ms:.1f}ms)")
    return sim_score, fake_llr


def cleanup_temp_audio(file_path):
    """Xoa file ghi am tam ngay sau khi phan tich xong."""
    if file_path and os.path.exists(file_path) and os.path.abspath(file_path) != os.path.abspath(FALLBACK_AUDIO_B):
        try:
            os.remove(file_path)
            print(f"[*] Da xoa file ghi am tam: {file_path}")
        except Exception as e:
            print(f"[!] Khong xoa duoc file tam {file_path}: {e}")


def submit_verdict(username, verdict, sim_score=0.0, fake_score=0.0):
    url = f"{SERVER_URL}/api/pi_submit_verdict"
    payload = {
        "username": username,
        "verdict_type": verdict,
        "speaker_similarity": round(float(sim_score), 4),
        "deepfake_probability": round(float(fake_score), 4)
    }

    for attempt in range(1, 4):
        try:
            res = HTTP.post(url, data=payload, timeout=5)
            if res.status_code == 200:
                print(f"[+] >> DA GUI THONG BAO TRANG THAI [{verdict}] CHO USER [{username}] LEN SERVER -> APP!\n")
                return True
            else:
                print(f"[-] Server tu choi ket qua (HTTP {res.status_code}): {res.text[:100]}")
        except Exception as e:
            print(f"[-] Loi gui ket qua lan {attempt}/3: {e}")
        time.sleep(0.5)

    print(f"[!] THAT BAI: Khong gui duoc ket qua [{verdict}] ve Server sau 3 lan thu.\n")
    return False


# ==============================================================================
# 6. VONG LAP DIEU PHOI CHINH
# ==============================================================================
def main():
    global HTTP
    mic_device = detect_usb_mic_device()
    speaker_device = detect_usb_speaker_device()

    print("==================================================")
    print("Raspberry Pi 5: Voice Security Engine (Model v3 - Early-Exit)")
    print(f"[*] Thu muc du lieu : {DATA_DIR}")
    print(f"[*] Thu muc canh bao: {ALERT_DIR}")
    print(f"[*] Thiet bi Micro  : {mic_device} (Tu dong quet & chi ghi am khi IN_CALL)")
    print(f"[*] Thiet bi Loa    : {speaker_device} (Tu dong quet & phat canh bao MP3)")
    print(f"[*] Server Ket Noi  : {SERVER_URL}")
    print(f"[*] Nguong danh gia : Im lang < {SILENCE_COSINE_THRESHOLD} | Speaker >= {SPEAKER_THRESHOLD} | Deepfake LLR >= {DEEPFAKE_THRESHOLD}")
    print("==================================================")

    # 1. Nap 2 mo hinh ONNX & dong bo toan bo du lieu data/users voi Server truoc khi chay
    pipeline = Pi5VoiceSecurityPipeline()
    sync_all_data_on_startup(pipeline)

    # Xoa file ghi am cu con sot lai (neu co)
    cleanup_temp_audio(OUTPUT_CALL_WAV)

    # 2. Khoi tao bo ghi am theo cuoc goi, bo phat canh bao & lang nghe nut SPACE de tat
    recorder = DirectCallRecorder(device=mic_device, output_path=OUTPUT_CALL_WAV)
    alert_player = AlertSoundPlayer(speaker_device=speaker_device)

    key_listener = SpaceKeyListener()
    key_listener.start()

    print("[*] He thong da san sang (Micro dang TAT). Nhan phim [SPACE] bat ky luc nao de tat.")
    print("[*] Dang lang nghe cuoc goi...")

    disconnected = False

    try:
        while not key_listener.stop_event.is_set():
            try:
                res = HTTP.get(f"{SERVER_URL}/api/pi_get_pending_call", timeout=5)

                if res.status_code != 200:
                    print(f"[!] Loi ket noi Server (HTTP {res.status_code}): {res.text[:80]}")
                    time.sleep(2)
                    continue

                if disconnected:
                    print("[+] Da khoi phuc ket noi voi Server.")
                    disconnected = False

                data = res.json()
                has_call = data.get("has_call", False)
                call_status = data.get("status", "")

                # TRUONG HOP 1: Cuoc goi bat dau (IN_CALL) -> Bat micro ghi am truc tiep
                if has_call and call_status == "IN_CALL":
                    if not recorder.active_session:
                        alert_player.stop()
                        caller_now = normalize_phone(data.get("caller_phone", ""))
                        user_now = data.get("username", "")
                        print(f"\n[PHAT HIEN CUOC GOI BAT DAU] User={user_now} | SDT={caller_now}")
                        recorder.start_recording()

                # TRUONG HOP 2: Cuoc goi ket thuc (CALL_ENDED) -> Ngat micro & Chay phan tang 2 mo hinh AI
                elif has_call and (call_status == "CALL_ENDED" or call_status == ""):
                    recorded_path = recorder.stop_recording()

                    print("\n[CUOC GOI DA TAT - DANG GOI SERVER LAY THONG TIN HO SO]")
                    call_info = fetch_call_profile_from_server(data)

                    target_user = call_info.get("username")
                    caller_phone = normalize_phone(call_info.get("caller_phone"))
                    is_relative = call_info.get("is_relative")
                    relative_name = call_info.get("relative_name")
                    audio_filename = call_info.get("audio_filename")
                    audio_url = call_info.get("audio_url")

                    print(f"    - User          : {target_user}")
                    print(f"    - SDT nguoi goi : {caller_phone}")
                    print(f"    - Nguoi than    : {relative_name}")
                    print(f"    - Tep tin mau   : {audio_filename}")

                    try:
                        if is_relative and audio_url:
                            cache_emb = os.path.join(DATA_DIR, target_user, "relatives", caller_phone, "embedding.npy")
                            path_a = sync_reference_audio(target_user, caller_phone, audio_url, cache_emb)

                            path_b = recorded_path if (recorded_path and os.path.exists(recorded_path)) else OUTPUT_CALL_WAV
                            if not os.path.exists(path_b) or os.path.getsize(path_b) < 1000:
                                print("[!] Canh bao: Khong co du lieu micro (cuoc goi qua ngan), dung file du phong.")
                                path_b = FALLBACK_AUDIO_B

                            if path_a and os.path.exists(path_a) and os.path.exists(path_b):
                                print(f"[*] Dang phan tich file thu am: {path_b} ({os.path.getsize(path_b)} bytes)...")
                                sim, fake_llr = evaluate_full_call_cascade(pipeline, path_a, path_b, cache_emb)

                                print(f"\n[KET QUA PHAN TICH]")
                                print(f"    - Luong 1 (Sinh trac - Sim)          : {sim:.4f} (Im lang < {SILENCE_COSINE_THRESHOLD} | Nguong >= {SPEAKER_THRESHOLD})")
                                if sim >= SPEAKER_THRESHOLD:
                                    print(f"    - Luong 2 (W2V2-AASIST - LLR)        : {fake_llr:.4f} (Nguong: >= {DEEPFAKE_THRESHOLD})")
                                else:
                                    print("    - Luong 2 (W2V2-AASIST - LLR)        : [Bo qua do khong khop nguoi than]")

                                if sim < SILENCE_COSINE_THRESHOLD:
                                    print(f"    - KET LUAN: [IM LANG / KHONG CO TIENG NOI] (Cosine < {SILENCE_COSINE_THRESHOLD}) -> Bo qua, khong phat loa va khong gui canh bao.\n")
                                elif sim < SPEAKER_THRESHOLD:
                                    final_verdict = "NOT_MATCHED"
                                    print("    - KET LUAN: Giong noi khong trung khop voi ho so nguoi than.")
                                    alert_player.play("NOT_MATCHED")
                                    submit_verdict(target_user, final_verdict, sim, fake_llr)
                                else:
                                    if fake_llr >= DEEPFAKE_THRESHOLD:
                                        final_verdict = "DEEPFAKE"
                                        print("    - KET LUAN: CANH BAO! Giong noi co dau hieu Deepfake AI!")
                                        alert_player.play("DEEPFAKE")
                                    else:
                                        final_verdict = "AUTHENTIC"
                                        print("    - KET LUAN: XAC THUC AN TOAN! Giong noi chinh chu.")
                                    submit_verdict(target_user, final_verdict, sim, fake_llr)
                            else:
                                print("[-] Khong tai duoc file mau tu Server de so sanh.")
                                alert_player.play("NOT_MATCHED")
                                submit_verdict(target_user, "NOT_MATCHED")
                        else:
                            print(f"[!] Bo qua: So {caller_phone} chua duoc dang ky ho so voice tren Server.")
                            alert_player.play("NOT_MATCHED")
                            submit_verdict(target_user, "NOT_MATCHED")
                    finally:
                        cleanup_temp_audio(recorded_path)
                        cleanup_temp_audio(OUTPUT_CALL_WAV)

                    print("[*] Quay lai trang thai lang nghe (Micro dang TAT)...")

                else:
                    if recorder.active_session or recorder.is_recording:
                        temp_p = recorder.stop_recording()
                        cleanup_temp_audio(temp_p)
                        print("[!] Phien cuoc goi da dong -> Da tat micro.")

                time.sleep(POLL_INTERVAL)

            except requests.exceptions.RequestException as net_err:
                if not disconnected:
                    print(f"[!] Mat ket noi Server ({type(net_err).__name__}), dang ket noi lai...")
                    disconnected = True
                HTTP.close()
                HTTP = create_http_session()
                time.sleep(1.5)
            except KeyboardInterrupt:
                break
            except Exception as e:
                print(f"[!] Loi phat sinh: {e}")
                time.sleep(1)

    finally:
        key_listener.restore()
        alert_player.stop()
        recorder.shutdown()
        cleanup_temp_audio(OUTPUT_CALL_WAV)
        HTTP.close()
        print("\n[!] Da dung chuong trinh va giai phong micro.")


if __name__ == "__main__":
    main()
