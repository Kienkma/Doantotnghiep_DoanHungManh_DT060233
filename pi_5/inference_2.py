import os
import numpy as np
import librosa
from scipy.signal import butter, sosfilt
import onnxruntime as ort

# ==============================================================================
# 1. CAU HINH THONG SO HE THONG (NGUONG MOI + LOC IM LANG + 4 CPU THREADS)
# ==============================================================================
SAMPLE_RATE = 16000
CLIP_SECONDS_ECAPA = 4.0
NB_SAMP_ECAPA = int(SAMPLE_RATE * CLIP_SECONDS_ECAPA)  # 64000 mau (4.00 giay)
NB_SAMP_SPOOF = 64600                                # 64600 mau (4.0375 giay - chuan W2V2 + AASIST)

SILENCE_COSINE_THRESHOLD = 0.08  # Nguong loc im lang (Cosine < 0.08 -> Im lang / Nhieu nen -> Bo qua)
SPEAKER_THRESHOLD = 0.50         # Nguong xac thuc danh tinh nguoi than (ECAPA-TDNN)
DEEPFAKE_THRESHOLD = -15.0       # Nguong LLR (LLR >= -15.0 -> Fake | LLR < -15.0 -> Real)

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
ECAPA_ONNX_PATH = os.path.join(BASE_DIR, "models", "ecapa_tdnn.onnx")
SPOOF_ONNX_PATH = os.path.join(BASE_DIR, "models", "codecfake_la_pa_vinaphone_pi5_v2.onnx")
TEMPLATES_PATH = os.path.join(BASE_DIR, "relative_templates.npz")


# ==============================================================================
# 2. CHUOI TIEN XU LY TIN HIEU CHO TUNG MO HINH
# ==============================================================================
def butter_bandpass_filter(y, lowcut=80.0, highcut=7500.0, sr=16000, order=5):
    """Loc dai thong 80Hz - 7500Hz phuc vu xac thuc nguoi noi (ECAPA-TDNN)."""
    nyq = 0.5 * sr
    low = lowcut / nyq
    high = highcut / nyq
    sos = butter(order, [low, high], btype='band', output='sos')
    return sosfilt(sos, y).astype(np.float32)


def preprocess_audio_stream(audio_path):
    """
    Tien xu ly cho ECAPA-TDNN (Luong 1 - Sinh trac nguoi than):
    Loc dai thong -> VAD cat khoang lang -> Chuan hoa RMS -> Co dinh 4.0 giay.
    """
    y, _ = librosa.load(str(audio_path), sr=SAMPLE_RATE, mono=True)
    if len(y) == 0:
        return np.zeros(NB_SAMP_ECAPA, dtype=np.float32)

    max_val = np.max(np.abs(y))
    if max_val > 1e-6:
        y = y / max_val

    y = butter_bandpass_filter(y, lowcut=80.0, highcut=7500.0, sr=SAMPLE_RATE)

    intervals = librosa.effects.split(y, top_db=25, frame_length=512, hop_length=128)
    if len(intervals) > 0:
        y_speech = np.concatenate([y[start:end] for start, end in intervals])
        if len(y_speech) > SAMPLE_RATE * 0.5:
            y = y_speech

    rms = np.sqrt(np.mean(y**2) + 1e-9)
    y = np.clip(y * (0.08 / rms), -1.0, 1.0)

    if len(y) < NB_SAMP_ECAPA:
        y = np.tile(y, int(np.ceil(NB_SAMP_ECAPA / len(y))))[:NB_SAMP_ECAPA]
    else:
        y = y[:NB_SAMP_ECAPA]

    return y.astype(np.float32)


def load_raw_for_spoof_model(audio_input):
    """
    Tien xu ly chuan cho Wav2Vec 2.0 XLS-R 300M (5 tang) + AASIST ONNX:
    Giu nguyen song am tho 16kHz Mono trong khoang [-1.0, 1.0].
    """
    if isinstance(audio_input, (str, os.PathLike)):
        y, _ = librosa.load(str(audio_input), sr=SAMPLE_RATE, mono=True)
    else:
        y = np.asarray(audio_input, dtype=np.float32).squeeze()

    if len(y) == 0:
        return np.zeros(NB_SAMP_SPOOF, dtype=np.float32)
    return y.astype(np.float32)


# ==============================================================================
# 3. TRICH XUAT DAC TRUNG PHO CHO ECAPA-TDNN
# ==============================================================================
def compute_fbank(y):
    """Trich xuat Fbank 80 chieu chuan hoa khop voi SpeechBrain ECAPA-TDNN."""
    y_pre = np.append(y[0], y[1:] - 0.97 * y[:-1])
    mel_basis = librosa.filters.mel(
        sr=SAMPLE_RATE, n_fft=400, n_mels=80, fmin=0.0, fmax=8000.0, htk=True, norm=None
    )
    stft = librosa.stft(
        y_pre, n_fft=400, hop_length=160, win_length=400, window='hamming', center=True, pad_mode='reflect'
    )
    power_spec = np.abs(stft) ** 2.0
    log_mel = np.log(np.dot(mel_basis, power_spec) + 1e-6).T
    norm_fbank = log_mel - np.mean(log_mel, axis=0, keepdims=True)
    return norm_fbank[np.newaxis, ...].astype(np.float32)


# ==============================================================================
# 4. HE THONG SUY LUAN PHAN TANG 2 MO HINH TREN RASPBERRY PI 5
# ==============================================================================
def _create_ort_session(model_path: str, num_threads: int = 4) -> ort.InferenceSession:
    opts = ort.SessionOptions()
    opts.intra_op_num_threads = num_threads
    opts.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
    return ort.InferenceSession(model_path, sess_options=opts, providers=['CPUExecutionProvider'])


class Pi5VoiceSecurityPipeline:
    def __init__(self):
        print("[Pi 5] Dang nap mo hinh 1: ECAPA-TDNN ONNX (4 CPU threads)...")
        self.ort_sess = _create_ort_session(ECAPA_ONNX_PATH, num_threads=4)
        self.onnx_inputs = self.ort_sess.get_inputs()
        self.onnx_input_name = self.onnx_inputs[0].name
        self.takes_raw_waveform = (len(self.onnx_inputs[0].shape) == 2)

        print("[Pi 5] Dang nap mo hinh 2: Wav2Vec2-XLSR + AASIST ONNX (4 CPU threads)...")
        self.spoof_sess = _create_ort_session(SPOOF_ONNX_PATH, num_threads=4)
        self.spoof_input_name = self.spoof_sess.get_inputs()[0].name

        if os.path.exists(TEMPLATES_PATH):
            print(f"[Pi 5] Dang nap danh ba mau tu {TEMPLATES_PATH}...")
            self.templates = np.load(TEMPLATES_PATH)
        else:
            self.templates = {}

    def verify_speaker(self, y_clean, claimed_id):
        """Luong 1: Xac thuc danh tinh nguoi than dua tren do tuong dong Cosine."""
        if claimed_id not in self.templates:
            return False, 0.0, "Nguoi goi chua duoc luu trong danh ba!"

        if self.takes_raw_waveform:
            wav_input = y_clean[np.newaxis, :].astype(np.float32)
            emb = self.ort_sess.run(None, {self.onnx_input_name: wav_input})[0].squeeze()
        else:
            fbank = compute_fbank(y_clean)
            emb = self.ort_sess.run(None, {self.onnx_input_name: fbank})[0].squeeze()

        emb = emb / (np.linalg.norm(emb) + 1e-10)
        target_emb = self.templates[claimed_id]
        similarity = float(np.dot(emb, target_emb))
        is_matched = (similarity >= SPEAKER_THRESHOLD)
        return is_matched, similarity, "Khop giong chinh chu" if is_matched else "Khong khop giong"

    def detect_deepfake(self, audio_input):
        """
        Luong 2: Phat hien gia mao Deepfake AI bang Wav2Vec 2.0 XLS-R 300M (5 tang) + AASIST.
        Truot cua so 64600 mau (buoc nhay 50%), tinh diem LLR = logits[1] - logits[0].
        Real nam vung am sau (<-15.0), Fake nam vung cao (>=-15.0).
        """
        wav = load_raw_for_spoof_model(audio_input)

        if len(wav) < NB_SAMP_SPOOF:
            wav = np.pad(wav, (0, NB_SAMP_SPOOF - len(wav)))

        step = NB_SAMP_SPOOF // 2
        chunks = [wav[i:i + NB_SAMP_SPOOF] for i in range(0, len(wav) - NB_SAMP_SPOOF + 1, step)]
        if (len(wav) - NB_SAMP_SPOOF) % step != 0:
            chunks.append(wav[-NB_SAMP_SPOOF:])

        llr_scores = []
        for chunk in chunks:
            inp = chunk.reshape(1, NB_SAMP_SPOOF).astype(np.float32)
            logits = self.spoof_sess.run(None, {self.spoof_input_name: inp})[0][0]
            # Index 0 = Real, Index 1 = Fake -> LLR = logits[1] - logits[0]
            llr = float(logits[1] - logits[0])
            llr_scores.append(llr)

        avg_llr = float(np.mean(llr_scores))
        is_fake = (avg_llr >= DEEPFAKE_THRESHOLD)
        return is_fake, avg_llr
