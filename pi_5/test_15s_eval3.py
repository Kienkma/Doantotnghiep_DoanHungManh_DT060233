import os
import re
import glob
import time
import shutil
import subprocess
from concurrent.futures import ThreadPoolExecutor
import numpy as np
import librosa
from scipy.signal import butter, sosfilt
import onnxruntime as ort

# ==============================================================================
# 1. CAU HINH DOC LAP CHO BAN TEST 15S (MO HINH V3 + DONG BO NGUONG PI AGENT)
# ==============================================================================
SAMPLE_RATE = 16000
NB_SAMP_ECAPA = 64000            # 4.00 giay cho ECAPA-TDNN
NB_SAMP_SPOOF = 64600            # 4.0375 giay cho W2V2 + AASIST v3

SILENCE_COSINE_THRESHOLD = 0.08  # Nguong loc im lang (Cosine < 0.08 -> Bo qua)
SPEAKER_THRESHOLD = 0.50         # Nguong Cosine xac minh nguoi noi
DEEPFAKE_THRESHOLD = -15.0       # Nguong LLR ban v3 (LLR >= -15.0 -> Fake)
RECORD_SECONDS = 15

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
ECAPA_ONNX_PATH = os.path.join(BASE_DIR, "models", "ecapa_tdnn.onnx")
SPOOF_ONNX_PATH = os.path.join(BASE_DIR, "models", "codecfake_la_pa_vinaphone_pi5_v3.onnx")
DATA_DIR = os.path.join(BASE_DIR, "data", "users")
ALERT_DIR = os.path.join(BASE_DIR, "canh_bao")
TEST_WAV_PATH = os.path.join(BASE_DIR, "temp_calls", "test_15s.wav")

ALERT_FILES = {
    "DEEPFAKE": os.path.join(ALERT_DIR, "DEEPFAKE.mp3"),
    "NOT_MATCHED": os.path.join(ALERT_DIR, "NOT_MATCHED.mp3"),
}

os.makedirs(os.path.dirname(TEST_WAV_PATH), exist_ok=True)


# ==============================================================================
# 2. TIEN XU LY AM THANH DOC LAP
# ==============================================================================
def butter_bandpass_filter(y, lowcut=80.0, highcut=7500.0, sr=16000, order=5):
    nyq = 0.5 * sr
    sos = butter(order, [lowcut / nyq, highcut / nyq], btype="band", output="sos")
    return sosfilt(sos, y).astype(np.float32)


def preprocess_ecapa(audio_path: str) -> np.ndarray:
    y, _ = librosa.load(str(audio_path), sr=SAMPLE_RATE, mono=True)
    if len(y) == 0:
        return np.zeros(NB_SAMP_ECAPA, dtype=np.float32)

    max_val = np.max(np.abs(y))
    if max_val > 1e-6:
        y = y / max_val

    y = butter_bandpass_filter(y, lowcut=80.0, highcut=7500.0, sr=SAMPLE_RATE)

    intervals = librosa.effects.split(y, top_db=25, frame_length=512, hop_length=128)
    if len(intervals) > 0:
        y_speech = np.concatenate([y[s:e] for s, e in intervals])
        if len(y_speech) > SAMPLE_RATE * 0.5:
            y = y_speech

    rms = np.sqrt(np.mean(y ** 2) + 1e-9)
    y = np.clip(y * (0.08 / rms), -1.0, 1.0)

    if len(y) < NB_SAMP_ECAPA:
        y = np.tile(y, int(np.ceil(NB_SAMP_ECAPA / len(y))))[:NB_SAMP_ECAPA]
    else:
        y = y[:NB_SAMP_ECAPA]

    return y.astype(np.float32)


def compute_fbank(y: np.ndarray) -> np.ndarray:
    y_pre = np.append(y[0], y[1:] - 0.97 * y[:-1])
    mel_basis = librosa.filters.mel(
        sr=SAMPLE_RATE, n_fft=400, n_mels=80, fmin=0.0, fmax=8000.0, htk=True, norm=None
    )
    stft = librosa.stft(
        y_pre, n_fft=400, hop_length=160, win_length=400, window="hamming", center=True, pad_mode="reflect"
    )
    log_mel = np.log(np.dot(mel_basis, np.abs(stft) ** 2.0) + 1e-6).T
    norm_fbank = log_mel - np.mean(log_mel, axis=0, keepdims=True)
    return norm_fbank[np.newaxis, ...].astype(np.float32)


def load_raw_spoof(audio_path: str) -> np.ndarray:
    y, _ = librosa.load(str(audio_path), sr=SAMPLE_RATE, mono=True)
    if len(y) == 0:
        return np.zeros(NB_SAMP_SPOOF, dtype=np.float32)
    return y.astype(np.float32)


# ==============================================================================
# 3. QUET MICRO USB, LOA USB & PHAT AM THANH CANH BAO
# ==============================================================================
def detect_usb_mic_device() -> str:
    try:
        out = subprocess.check_output(["arecord", "-l"], stderr=subprocess.STDOUT, text=True)
        usb_cards, all_cards = [], []
        for line in out.splitlines():
            m = re.search(r"card\s+(\d+):.*?device\s+(\d+):", line, re.IGNORECASE)
            if m:
                dev = f"plughw:{m.group(1)},{m.group(2)}"
                all_cards.append((dev, line.strip()))
                if any(k in line.lower() for k in ("usb", "mic", "audio")):
                    usb_cards.append((dev, line.strip()))
        if usb_cards:
            print(f"[MIC] Tu dong chon Micro USB: {usb_cards[0][0]} ({usb_cards[0][1]})")
            return usb_cards[0][0]
        if all_cards:
            print(f"[MIC] Tu dong chon thiet bi ghi am: {all_cards[-1][0]} ({all_cards[-1][1]})")
            return all_cards[-1][0]
    except Exception as e:
        print(f"[MIC] Loi quet thiet bi ({e}), dung 'default'.")
    return "default"


def detect_usb_speaker_device() -> str:
    try:
        out = subprocess.check_output(["aplay", "-l"], stderr=subprocess.STDOUT, text=True)
        usb_cards, all_cards = [], []
        for line in out.splitlines():
            m = re.search(r"card\s+(\d+):.*?device\s+(\d+):", line, re.IGNORECASE)
            if m:
                dev = f"plughw:{m.group(1)},{m.group(2)}"
                all_cards.append((dev, line.strip()))
                if any(k in line.lower() for k in ("usb", "speaker", "audio", "headphone")) and "hdmi" not in line.lower():
                    usb_cards.append((dev, line.strip()))
        if usb_cards:
            print(f"[SPEAKER] Tu dong chon Loa USB: {usb_cards[0][0]} ({usb_cards[0][1]})")
            return usb_cards[0][0]
        if all_cards:
            print(f"[SPEAKER] Tu dong chon thiet bi phat: {all_cards[-1][0]} ({all_cards[-1][1]})")
            return all_cards[-1][0]
    except Exception as e:
        print(f"[SPEAKER] Loi quet loa ({e}), dung 'default'.")
    return "default"


def play_alert_audio(verdict: str, speaker_dev: str):
    """Phat file MP3 canh bao (DEEPFAKE.mp3 / NOT_MATCHED.mp3) ra Loa USB."""
    mp3_path = ALERT_FILES.get(verdict)
    if not mp3_path or not os.path.exists(mp3_path):
        print(f"[!] Khong tim thay file am thanh canh bao: {mp3_path}")
        return

    if shutil.which("mpg123"):
        cmd = ["mpg123", "-q", "-a", speaker_dev, mp3_path] if speaker_dev != "default" else ["mpg123", "-q", mp3_path]
    elif shutil.which("ffmpeg") and shutil.which("aplay"):
        dev_flag = f"-D {speaker_dev}" if speaker_dev != "default" else ""
        cmd = ["bash", "-c", f'ffmpeg -loglevel quiet -i "{mp3_path}" -f wav - | aplay -q {dev_flag}']
    elif shutil.which("pw-play"):
        cmd = ["pw-play", mp3_path]
    elif shutil.which("ffplay"):
        cmd = ["ffplay", "-nodisp", "-autoexit", "-loglevel", "error", mp3_path]
    elif shutil.which("cvlc"):
        cmd = ["cvlc", "--play-and-exit", "--quiet", mp3_path]
    else:
        print("[!] Khong tim thay trinh phat MP3 (hay cai: sudo apt install -y mpg123)")
        return

    env = os.environ.copy()
    env.setdefault("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")
    env.setdefault("DISPLAY", ":0")

    print(f"[ALERT AUDIO] >>> Dang phat am thanh canh bao ra {speaker_dev}: {os.path.basename(mp3_path)}")
    res = subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, env=env)
    if res.returncode != 0:
        err = res.stderr.decode(errors="ignore").strip()
        print(f"[!] Loi phat loa ({cmd[0]}): {err}")


def find_reference_sample() -> str:
    samples = sorted(glob.glob(os.path.join(DATA_DIR, "*", "relatives", "*", "sample.wav")))
    if samples:
        return samples[0]
    fallback = os.path.join(BASE_DIR, "test", "real_mic_test.wav")
    return fallback if os.path.exists(fallback) else ""


def record_15s_audio(mic_dev: str, out_wav: str, duration: int = 15) -> bool:
    if os.path.exists(out_wav):
        os.remove(out_wav)

    cmd = [
        "arecord", "-D", mic_dev, "-f", "S16_LE",
        "-r", "16000", "-c", "1", "-t", "wav", "-d", str(duration), out_wav,
    ]
    print(f"\n>>> CHUAN BI THU AM {duration} GIAY! Hay noi hoac phat giong mau vao micro...")
    proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)

    for sec in range(1, duration + 1):
        if proc.poll() is not None:
            break
        print(f"    Dang ghi am... {sec:02d}/{duration}s", end="\r", flush=True)
        time.sleep(1.0)

    proc.wait()
    print()
    if os.path.exists(out_wav) and os.path.getsize(out_wav) > 1000:
        print(f"[OK] Da luu file thu am: {out_wav} ({os.path.getsize(out_wav)} bytes)")
        return True

    err = proc.stderr.read().decode(errors="ignore").strip() if proc.stderr else ""
    print(f"[LOI] Thu am that bai: {err}")
    return False


# ==============================================================================
# 4. SUY LUAN SONG SONG 2 MO HINH ONNX (ECAPA-TDNN + W2V2-AASIST V3)
# ==============================================================================
def create_ort_session(model_path: str, num_threads: int = 2) -> ort.InferenceSession:
    opts = ort.SessionOptions()
    opts.intra_op_num_threads = num_threads
    opts.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
    return ort.InferenceSession(model_path, sess_options=opts, providers=["CPUExecutionProvider"])


def run_biometric(ecapa_sess: ort.InferenceSession, ref_wav: str, test_wav: str):
    t0 = time.perf_counter()
    inp_meta = ecapa_sess.get_inputs()[0]
    inp_name = inp_meta.name
    takes_raw = (len(inp_meta.shape) == 2)

    def get_emb(path: str) -> np.ndarray:
        y = preprocess_ecapa(path)
        if takes_raw:
            emb = ecapa_sess.run(None, {inp_name: y[np.newaxis, :]})[0].squeeze()
        else:
            emb = ecapa_sess.run(None, {inp_name: compute_fbank(y)})[0].squeeze()
        return emb / (np.linalg.norm(emb) + 1e-10)

    emb_ref = get_emb(ref_wav)
    emb_test = get_emb(test_wav)
    sim = float(np.dot(emb_test, emb_ref))
    return sim, (time.perf_counter() - t0) * 1000.0


def run_antispoof_v3(spoof_sess: ort.InferenceSession, test_wav: str):
    t0 = time.perf_counter()
    inp_name = spoof_sess.get_inputs()[0].name
    wav = load_raw_spoof(test_wav)

    if len(wav) < NB_SAMP_SPOOF:
        wav = np.pad(wav, (0, NB_SAMP_SPOOF - len(wav)))

    step = NB_SAMP_SPOOF // 2
    chunks = [wav[i:i + NB_SAMP_SPOOF] for i in range(0, len(wav) - NB_SAMP_SPOOF + 1, step)]
    if (len(wav) - NB_SAMP_SPOOF) % step != 0:
        chunks.append(wav[-NB_SAMP_SPOOF:])

    llr_scores = []
    for chunk in chunks:
        inp = chunk.reshape(1, NB_SAMP_SPOOF).astype(np.float32)
        logits = spoof_sess.run(None, {inp_name: inp})[0][0]
        llr_scores.append(float(logits[1] - logits[0]))

    avg_llr = float(np.mean(llr_scores))
    is_fake = (avg_llr >= DEEPFAKE_THRESHOLD)
    return is_fake, avg_llr, (time.perf_counter() - t0) * 1000.0


def main():
    print("==========================================================")
    print("   TEST THU AM 15 GIAY DOC LAP (MO HINH W2V2-AASIST V3)   ")
    print("==========================================================")

    mic_dev = detect_usb_mic_device()
    speaker_dev = detect_usb_speaker_device()
    ref_wav = find_reference_sample()
    if not ref_wav:
        print("[!] Khong tim thay file giong mau sample.wav trong data/users/.")
        return

    print(f"[MAU DOI CHIEU] {ref_wav}")
    print(f"[NGUONG] Im lang < {SILENCE_COSINE_THRESHOLD} | Speaker >= {SPEAKER_THRESHOLD} | Deepfake v3 LLR >= {DEEPFAKE_THRESHOLD}\n")

    print("[Pi 5] Dang nap ECAPA-TDNN ONNX...")
    ecapa_sess = create_ort_session(ECAPA_ONNX_PATH, num_threads=2)
    print("[Pi 5] Dang nap Wav2Vec2-XLSR + AASIST v3 ONNX...")
    spoof_sess = create_ort_session(SPOOF_ONNX_PATH, num_threads=2)

    if not record_15s_audio(mic_dev, TEST_WAV_PATH, RECORD_SECONDS):
        return

    print("\n[*] Dang chay suy luan song song 2 mo hinh...")
    t_total = time.perf_counter()
    with ThreadPoolExecutor(max_workers=2) as executor:
        fut_bio = executor.submit(run_biometric, ecapa_sess, ref_wav, TEST_WAV_PATH)
        fut_spoof = executor.submit(run_antispoof_v3, spoof_sess, TEST_WAV_PATH)
        sim_score, bio_ms = fut_bio.result()
        is_fake, fake_llr, spoof_ms = fut_spoof.result()

    total_ms = (time.perf_counter() - t_total) * 1000.0

    print("\n==================== KET QUA DANH GIA 15S ====================")
    print(f"1. Nhanh ECAPA-TDNN     : Cosine = {sim_score:.4f} (Im lang < {SILENCE_COSINE_THRESHOLD} | Nguong >= {SPEAKER_THRESHOLD}) | {bio_ms:.1f} ms")
    print(f"2. Nhanh W2V2-AASIST v3 : LLR    = {fake_llr:.4f} (Nguong >= {DEEPFAKE_THRESHOLD}) | {spoof_ms:.1f} ms")
    print(f"3. Tong thoi gian chay song song: {total_ms:.1f} ms")
    print("--------------------------------------------------------------")

    if sim_score < SILENCE_COSINE_THRESHOLD:
        print(f"=> KET LUAN CUOI CUNG: [SILENCE] Im lang / Khong co tieng noi (Cosine < {SILENCE_COSINE_THRESHOLD}) -> Bo qua, khong phat loa.")
    elif sim_score < SPEAKER_THRESHOLD:
        print("=> KET LUAN CUOI CUNG: [NOT_MATCHED] Khong khop giong nguoi than!")
        play_alert_audio("NOT_MATCHED", speaker_dev)
    elif is_fake:
        print("=> KET LUAN CUOI CUNG: [DEEPFAKE] Phat hien giong noi gia mao AI!")
        play_alert_audio("DEEPFAKE", speaker_dev)
    else:
        print("=> KET LUAN CUOI CUNG: [AUTHENTIC] Xac thuc giong noi that an toan!")
    print("==============================================================\n")


if __name__ == "__main__":
    main()
