


# pyinstaller --onefile --windowed --name mp3-downloader --add-binary "ffmpeg/bin/ffmpeg.exe;ffmpeg/bin" --add-binary "ffmpeg/bin/ffprobe.exe;ffmpeg/bin" mp3.py




# arquivo: mp3.py
"""
MP3 Downloader com barra de progresso e seletor de qualidade (bitrate)

Requisitos:
    pip install yt_dlp pydub

Estrutura esperada (antes de empacotar):
  /seu_projeto/
    ├─ mp3.py
    └─ ffmpeg/
        └─ bin/
            ├─ ffmpeg.exe
            └─ ffprobe.exe
"""

import sys
import os
import re
import subprocess
import threading
import tkinter as tk
from tkinter import ttk, filedialog, messagebox

from yt_dlp import YoutubeDL
from pydub import AudioSegment


# ---------------------- util: base dir (suporta PyInstaller) ----------------------
def _base_dir() -> str:
    if getattr(sys, "frozen", False):
        return getattr(sys, "_MEIPASS", os.path.dirname(sys.executable))
    return os.path.dirname(os.path.abspath(__file__))


BASE_DIR = _base_dir()

# Candidatos a diretório de binários do ffmpeg
FFMPEG_BIN_DIRS = [
    os.path.join(BASE_DIR, "ffmpeg", "bin"),
    BASE_DIR,  # caso os .exe estejam no mesmo diretório do executável
]


def _resolver_ffmpeg_paths():
    for d in FFMPEG_BIN_DIRS:
        ffmpeg_exe = os.path.join(d, "ffmpeg.exe")
        ffprobe_exe = os.path.join(d, "ffprobe.exe")
        if os.path.exists(ffmpeg_exe) and os.path.exists(ffprobe_exe):
            return d, ffmpeg_exe, ffprobe_exe
    return None, "ffmpeg", "ffprobe"


FFMPEG_DIR, FFMPEG_EXE, FFPROBE_EXE = _resolver_ffmpeg_paths()
if FFMPEG_DIR:
    os.environ["PATH"] = FFMPEG_DIR + os.pathsep + os.environ.get("PATH", "")


def ffmpeg_disponivel() -> bool:
    try:
        subprocess.run([FFMPEG_EXE, "-version"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)
        subprocess.run([FFPROBE_EXE, "-version"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)
        return True
    except Exception:
        return False


def limpar_nome_arquivo(nome: str) -> str:
    return re.sub(r'[\\/*?"<>|]', "", nome)


# ------------------------------- GUI ---------------------------------------------
class MP3DownloaderGUI(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("MP3 Downloader")
        self.resizable(False, False)
        self.geometry("560x280")

        # ====== estado ======
        self.url_var = tk.StringVar()
        default_download = os.path.join(os.getcwd(), "downloads")
        self.destino_var = tk.StringVar(value=default_download)

        self.progress_var = tk.DoubleVar(value=0.0)  # 0..100
        self._progress_mode = "determinate"  # alterna para "indeterminate" na conversão

        # qualidade (bitrate)
        self.bitrate_display_options = [
            "96 kbps",
            "128 kbps (padrão)",
            "160 kbps",
            "192 kbps",
            "256 kbps",
            "320 kbps",
        ]
        self.bitrate_map = {
            "96 kbps": "96k",
            "128 kbps (padrão)": "128k",
            "160 kbps": "160k",
            "192 kbps": "192k",
            "256 kbps": "256k",
            "320 kbps": "320k",
        }
        self.bitrate_var = tk.StringVar(value="128 kbps (padrão)")

        # ====== UI ======
        ttk.Label(self, text="URL do YouTube:").pack(anchor=tk.W, padx=10, pady=(10, 0))
        ttk.Entry(self, textvariable=self.url_var, width=72).pack(padx=10)

        # Linha: pasta de saída
        frame_destino = ttk.Frame(self)
        frame_destino.pack(fill=tk.X, padx=10, pady=(10, 0))
        ttk.Label(frame_destino, text="Pasta de saída:").pack(side=tk.LEFT)
        ttk.Entry(frame_destino, textvariable=self.destino_var, width=50).pack(side=tk.LEFT, padx=(5, 0))
        ttk.Button(frame_destino, text="Escolher...", command=self.browse_folder).pack(side=tk.LEFT, padx=5)

        # Linha: seletor de qualidade (bitrate)
        frame_quality = ttk.Frame(self)
        frame_quality.pack(fill=tk.X, padx=10, pady=(8, 0))
        ttk.Label(frame_quality, text="Qualidade (bitrate):").pack(side=tk.LEFT)
        self.quality_combo = ttk.Combobox(
            frame_quality,
            textvariable=self.bitrate_var,
            values=self.bitrate_display_options,
            state="readonly",
            width=22,
        )
        self.quality_combo.pack(side=tk.LEFT, padx=(6, 0))

        self.btn_download = ttk.Button(self, text="Baixar MP3", command=self.start_download_thread)
        self.btn_download.pack(pady=14)

        # Status + barra de progresso
        self.status_label = ttk.Label(self, text="Aguardando ação...")
        self.status_label.pack()

        self.progressbar = ttk.Progressbar(
            self, orient="horizontal", length=520, mode="determinate", maximum=100, variable=self.progress_var
        )
        self.progressbar.pack(pady=(6, 10))

        # dica rápida sobre tamanhos
        ttk.Label(
            self,
            text="Dica: 128 kbps é leve e suficiente para voz. 192–320 kbps oferecem melhor qualidade, porém geram arquivos maiores.",
            foreground="#555"
        ).pack(padx=10)

    # ----------------- helpers de UI (thread-safe via .after) -----------------
    def set_status(self, text: str):
        self.after(0, lambda: self.status_label.config(text=text))

    def set_progress(self, value: float):
        v = max(0.0, min(100.0, float(value)))
        self.after(0, lambda: self.progress_var.set(v))

    def set_progress_mode(self, mode: str):
        def _apply():
            if mode == "indeterminate":
                self.progressbar.config(mode="indeterminate")
                self.progressbar.start(10)  # velocidade do “marquee”
            else:
                self.progressbar.stop()
                self.progressbar.config(mode="determinate")
        self.after(0, _apply)

    # ------------------------ ações ------------------------
    def browse_folder(self):
        folder = filedialog.askdirectory(title="Selecione a pasta de saída")
        if folder:
            self.destino_var.set(folder)

    def start_download_thread(self):
        self.btn_download.config(state=tk.DISABLED)
        self.set_status("Preparando...")
        self.set_progress_mode("determinate")
        self.set_progress(0)
        threading.Thread(target=self.download_worker, daemon=True).start()

    # progress hook do yt_dlp (é chamado em thread separada)
    def ytdlp_hook(self, d: dict):
        if d.get("status") == "downloading":
            total = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
            downloaded = d.get("downloaded_bytes", 0)
            pct = (downloaded / total * 100.0) if total else 0.0

            # formatações amigáveis
            speed = d.get("speed")
            eta = d.get("eta")
            spd = f" | {speed/1024/1024:.2f} MB/s" if speed else ""
            eta_txt = f" | ETA {eta:d}s" if isinstance(eta, int) else ""

            self.set_status(f"Baixando... {pct:0.1f}%{spd}{eta_txt}")
            self.set_progress(pct)

        elif d.get("status") == "finished":
            self.set_status("Download concluído. Preparando conversão...")
            self.set_progress(100.0)

    def download_worker(self):
        url = self.url_var.get().strip()
        destino = self.destino_var.get().strip()

        if not url:
            messagebox.showerror("Erro", "Informe uma URL do YouTube.")
            self.btn_download.config(state=tk.NORMAL)
            return

        if not ffmpeg_disponivel():
            dica = (
                "FFmpeg/FFprobe não encontrados.\n\n"
                "Soluções:\n"
                "1) Instale o FFmpeg no Windows e adicione 'C:\\ffmpeg\\bin' ao PATH\n"
                "ou\n"
                "2) Empacote os binários junto com o exe (PyInstaller --add-binary)."
            )
            messagebox.showerror("Erro", dica)
            self.btn_download.config(state=tk.NORMAL)
            return

        try:
            os.makedirs(destino, exist_ok=True)

            # configura yt_dlp com hook de progresso
            outtmpl = os.path.join(destino, "temp_audio.%(ext)s")
            ydl_opts = {
                "format": "bestaudio/best",
                "outtmpl": outtmpl,
                "quiet": True,
                "noplaylist": True,
                "progress_hooks": [self.ytdlp_hook],
            }

            with YoutubeDL(ydl_opts) as ydl:
                info = ydl.extract_info(url, download=True)

            titulo = limpar_nome_arquivo(info.get("title", "audio"))
            ext = info.get("ext", "m4a")
            temp_path = os.path.join(destino, f"temp_audio.{ext}")
            final_path = os.path.join(destino, f"{titulo}.mp3")

            # ---- conversão: barra em indeterminate ----
            self.set_progress_mode("indeterminate")
            self.set_status("Convertendo para MP3...")

            # garante binários para pydub
            AudioSegment.converter = FFMPEG_EXE
            AudioSegment.ffmpeg = FFMPEG_EXE
            AudioSegment.ffprobe = FFPROBE_EXE

            # bitrate escolhido no combo (ex.: "192k")
            bitrate_display = self.bitrate_var.get()
            bitrate_value = self.bitrate_map.get(bitrate_display, "128k")

            audio = AudioSegment.from_file(temp_path)
            # Export com bitrate selecionado
            audio.export(final_path, format="mp3", bitrate=bitrate_value)
            try:
                os.remove(temp_path)
            except OSError:
                pass

            # finalização
            self.set_progress_mode("determinate")
            self.set_progress(100.0)
            self.set_status(f"Concluído: {final_path}")
            messagebox.showinfo("Sucesso", f"Arquivo salvo em:\n{final_path}")

        except Exception as e:
            self.set_progress_mode("determinate")
            self.set_status("Erro na operação.")
            messagebox.showerror("Erro", str(e))
        finally:
            self.btn_download.config(state=tk.NORMAL)


if __name__ == "__main__":
    app = MP3DownloaderGUI()
    app.mainloop()
