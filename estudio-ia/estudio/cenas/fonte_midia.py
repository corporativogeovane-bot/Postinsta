"""Fornece quadros de vídeos e imagens (banco de mídia, biblioteca local ou IA).

- Vídeo: decodificado pelo FFmpeg já no tamanho do quadro (cobre e recorta),
  repetido em loop se for mais curto que a cena.
- Imagem: efeito Ken Burns (zoom e panorâmica suaves) calculado por quadro.
"""
from __future__ import annotations

import subprocess
from pathlib import Path

import numpy as np
from PIL import Image

from .base import suave

EXT_IMAGEM = {".jpg", ".jpeg", ".png", ".webp", ".bmp"}
EXT_VIDEO = {".mp4", ".mov", ".m4v", ".webm", ".mkv", ".avi"}


def ffmpeg_bin() -> str:
    return "ffmpeg"


class FonteMidia:
    def __init__(self, arquivo: str | Path, largura: int, altura: int, fps: int, duracao: float, movimento: str = "zoom_in"):
        self.arq = Path(arquivo)
        self.W, self.H, self.fps, self.dur = largura, altura, fps, duracao
        self.mov = movimento or "zoom_in"
        self._proc = None
        self._img = None
        self._ultimo = None
        if not self.arq.exists():
            raise FileNotFoundError(self.arq)
        if self.arq.suffix.lower() in EXT_IMAGEM:
            self._preparar_imagem()
        elif self.arq.suffix.lower() in EXT_VIDEO:
            self._abrir_video()
        else:
            raise ValueError(f"Formato de mídia não suportado: {self.arq.suffix}")

    # ---------- imagem ----------
    def _preparar_imagem(self):
        im = Image.open(self.arq).convert("RGB")
        folga = 1.18  # margem para o movimento
        esc = max(self.W * folga / im.width, self.H * folga / im.height)
        self._img = im.resize((int(im.width * esc) + 1, int(im.height * esc) + 1), Image.LANCZOS)

    def _quadro_imagem(self, t: float) -> Image.Image:
        im = self._img
        p = suave(t / max(0.1, self.dur)) * 0.85 + 0.15 * (t / max(0.1, self.dur))
        z0, z1 = {"zoom_in": (1.0, 1.15), "zoom_out": (1.15, 1.0)}.get(self.mov, (1.08, 1.08))
        if self.mov == "parado":
            z0 = z1 = 1.0
        z = z0 + (z1 - z0) * p
        cw, ch = self.W * 1.18 / z, self.H * 1.18 / z
        cw, ch = min(cw, im.width), min(ch, im.height)
        folga_x, folga_y = im.width - cw, im.height - ch
        if self.mov == "pan_esquerda":
            fx = 1 - p
        elif self.mov == "pan_direita":
            fx = p
        else:
            fx = 0.5
        x, y = folga_x * fx, folga_y * 0.5
        return im.resize((self.W, self.H), Image.BILINEAR, box=(x, y, x + cw, y + ch))

    # ---------- vídeo ----------
    def _abrir_video(self):
        filtro = (f"scale={self.W}:{self.H}:force_original_aspect_ratio=increase,"
                  f"crop={self.W}:{self.H},fps={self.fps},format=rgb24")
        cmd = [ffmpeg_bin(), "-v", "error", "-stream_loop", "-1", "-i", str(self.arq), "-t", f"{self.dur + 0.5:.3f}",
               "-an", "-vf", filtro, "-f", "rawvideo", "-"]
        self._proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        self._tam = self.W * self.H * 3

    def _quadro_video(self, t: float) -> Image.Image:
        dados = self._proc.stdout.read(self._tam) if self._proc else b""
        if len(dados) == self._tam:
            self._ultimo = Image.frombytes("RGB", (self.W, self.H), dados)
        if self._ultimo is None:
            self._ultimo = Image.new("RGB", (self.W, self.H), (0, 0, 0))
        im = self._ultimo
        # leve zoom contínuo também nos vídeos, para não ficarem "parados"
        if self.mov in ("zoom_in", "zoom_out"):
            p = t / max(0.1, self.dur)
            z = 1 + 0.06 * (p if self.mov == "zoom_in" else 1 - p)
            cw, ch = self.W / z, self.H / z
            x, y = (self.W - cw) / 2, (self.H - ch) / 2
            im = im.resize((self.W, self.H), Image.BILINEAR, box=(x, y, x + cw, y + ch))
        return im

    def quadro(self, t: float) -> Image.Image:
        return self._quadro_imagem(t) if self._img is not None else self._quadro_video(t)

    def fechar(self):
        if self._proc:
            try:
                self._proc.stdout.close()
            except Exception:
                pass
            self._proc.kill()
            self._proc.wait()
            self._proc = None


def escurecer(im: Image.Image, forca: float) -> Image.Image:
    """Escurece a parte de baixo (onde fica a legenda) e um pouco o todo."""
    if forca <= 0:
        return im
    a = np.asarray(im).astype(np.float32)
    h = a.shape[0]
    grad = np.linspace(0, 1, h)[:, None, None]
    fator = 1 - forca * (0.35 + 0.45 * grad ** 2)
    return Image.fromarray(np.clip(a * fator, 0, 255).astype(np.uint8))
