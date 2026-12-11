import os
import time
import subprocess
import signal

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
TEMP_DIR = os.path.join(BASE_DIR, "temp_calls")
os.makedirs(TEMP_DIR, exist_ok=True)
OUTPUT_FILE = os.path.join(TEMP_DIR, "current_call.wav")

DEVICE = "plughw:2,0"

class CallAudioRecorder:
    def __init__(self, device=DEVICE, output_path=OUTPUT_FILE):
        self.device = device
        self.output_path = output_path
        self.process = None
        self.start_time = 0

    def start_recording(self):
        """Bat dau ghi am ngay khi nhac may"""
        if self.process is not None:
            return  # Dang ghi am roi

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
        self.process = subprocess.Popen(
            cmd,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL
        )
        print(f"\n[RECORDER] >>> DANG THU AM TRUC TIEP TU MICRO (Card 2)...")

    def stop_recording(self):
        """Ngat ghi am ngay khi gac may"""
        if self.process:
            duration = time.time() - self.start_time
            print(f"[RECORDER] >>> DA GAC MAY! Dung ghi am. Do dai thuc te: {duration:.2f} giay.")
            
            # Gui tin hieu SIGINT de arecord dong header WAV chuan
            self.process.send_signal(signal.SIGINT)
            try:
                self.process.wait(timeout=2)
            except Exception:
                self.process.kill()
            self.process = None

            time.sleep(0.5)  # Cho he dieu hanh hoan tat ghi file
            if os.path.exists(self.output_path):
                size = os.path.getsize(self.output_path)
                print(f"[RECORDER] File ghi am hop le: {self.output_path} ({size} bytes)")
                return self.output_path
        return None
