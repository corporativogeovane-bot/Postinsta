"""Narração: Chatterbox no Kaggle (principal), Edge TTS local (reserva gratuita,
a mesma do MoneyPrinterTurbo) e importação de arquivos WAV/MP3.

Banco de vozes autorizadas: só é possível usar uma voz de referência que tenha
um registro de autorização (quem é o dono da voz e quando autorizou).
"""
from __future__ import annotations

import asyncio
import datetime as dt
import json
import subprocess
from dataclasses import dataclass
from pathlib import Path

IDIOMA_CHATTERBOX = {"pt-BR": "pt", "en": "en", "es": "es", "fr": "fr", "de": "de", "it": "it"}
VOZES_EDGE = {"pt-BR": "pt-BR-AntonioNeural", "en": "en-US-AndrewNeural", "es": "es-MX-JorgeNeural",
              "fr": "fr-FR-HenriNeural", "de": "de-DE-ConradNeural", "it": "it-IT-DiegoNeural"}


class VozNaoAutorizada(PermissionError):
    pass


@dataclass
class Voz:
    nome: str
    arquivo: Path
    dono: str
    autorizacao: str
    data: str


class BancoDeVozes:
    def __init__(self, pasta: Path):
        self.pasta = Path(pasta)
        self.pasta.mkdir(parents=True, exist_ok=True)

    def listar(self) -> list[Voz]:
        res = []
        for j in sorted(self.pasta.glob("*.json")):
            d = json.loads(j.read_text(encoding="utf-8"))
            wav = j.with_suffix(".wav")
            if wav.exists() and d.get("autorizacao"):
                res.append(Voz(j.stem, wav, d.get("dono", ""), d["autorizacao"], d.get("data", "")))
        return res

    def obter(self, nome: str) -> Voz:
        nome = nome.removeprefix("chatterbox:")
        for v in self.listar():
            if v.nome == nome:
                return v
        raise VozNaoAutorizada(f"A voz '{nome}' não está no banco de vozes autorizadas (falta o arquivo ou o registro de autorização).")

    def adicionar(self, arquivo: Path, nome: str, dono: str, autorizacao: str) -> Voz:
        """Importa WAV/MP3 como voz de referência (mono 24 kHz, até 20 s, volume normalizado)."""
        if not autorizacao.strip() or not dono.strip():
            raise VozNaoAutorizada("Informe o dono da voz e o registro de autorização (consentimento) para usar a voz.")
        destino = self.pasta / f"{nome}.wav"
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(arquivo), "-t", "20", "-ac", "1", "-ar", "24000",
                        "-af", "silenceremove=start_periods=1:start_threshold=-45dB,loudnorm=I=-18:TP=-2", str(destino)], check=True)
        reg = {"dono": dono, "autorizacao": autorizacao, "data": dt.date.today().isoformat(), "origem": Path(arquivo).name}
        (self.pasta / f"{nome}.json").write_text(json.dumps(reg, ensure_ascii=False, indent=1), encoding="utf-8")
        return self.obter(nome)


def normalizar_audio(entrada: Path, saida: Path) -> Path:
    """WAV 48 kHz mono, sem silêncio sobrando nas pontas, volume padronizado (-16 LUFS)."""
    filtro = ("silenceremove=start_periods=1:start_threshold=-50dB,areverse,"
              "silenceremove=start_periods=1:start_threshold=-50dB,areverse,"
              "loudnorm=I=-16:TP=-2:LRA=11,apad=pad_dur=0.25")
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(entrada), "-ac", "1", "-ar", "48000", "-af", filtro, str(saida)], check=True)
    return saida


def importar_audio(arquivo: Path, destino: Path) -> Path:
    """Narração gravada por você ou feita em outro programa (WAV ou MP3)."""
    if Path(arquivo).suffix.lower() not in {".wav", ".mp3", ".m4a", ".ogg", ".flac"}:
        raise ValueError("Formato de áudio não suportado (use WAV ou MP3).")
    return normalizar_audio(Path(arquivo), destino)


def edge_tts(texto: str, idioma: str, destino_wav: Path, voz: str | None = None, velocidade: str = "+0%") -> tuple[Path, list[dict]]:
    """Voz gratuita da Microsoft (precisa de internet). Devolve o WAV e o tempo de cada palavra."""
    import edge_tts as et

    voz = voz or VOZES_EDGE.get(idioma, VOZES_EDGE["pt-BR"])
    mp3 = destino_wav.with_suffix(".edge.mp3")
    palavras: list[dict] = []

    async def rodar():
        c = et.Communicate(texto, voz, rate=velocidade, boundary="WordBoundary")
        with open(mp3, "wb") as f:
            async for ch in c.stream():
                if ch["type"] == "audio":
                    f.write(ch["data"])
                elif ch["type"] == "WordBoundary":
                    palavras.append({"texto": ch["text"], "inicio": ch["offset"] / 1e7,
                                     "fim": (ch["offset"] + ch["duration"]) / 1e7})

    asyncio.run(rodar())
    # sem cortar silêncio inicial aqui, para não deslocar os tempos das palavras
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(mp3), "-ac", "1", "-ar", "48000", "-af", "loudnorm=I=-16:TP=-2",
                    str(destino_wav)], check=True)
    mp3.unlink(missing_ok=True)
    return destino_wav, palavras


def item_chatterbox(id_item: str, texto: str, idioma: str, voz: Voz | None, expressividade: float = 0.5,
                    cfg: float = 0.5, temperatura: float = 0.8, pausa_frase_ms: int = 250) -> dict:
    """Monta um item do job.json do notebook do Kaggle."""
    return {"id": id_item, "texto": texto, "idioma": IDIOMA_CHATTERBOX.get(idioma, idioma[:2]),
            "voz": voz.arquivo.name if voz else None, "expressividade": expressividade, "cfg": cfg,
            "temperatura": temperatura, "pausa_frase_ms": pausa_frase_ms, "pausa_paragrafo_ms": 600}
