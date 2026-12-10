"""Controle de qualidade antes da exportação definitiva.

Cada verificação devolve: ok | aviso | erro. Erros bloqueiam a exportação até
serem corrigidos ou aceitos explicitamente na revisão humana.
"""
from __future__ import annotations

import json
import re
import subprocess
from collections import Counter
from dataclasses import asdict, dataclass
from pathlib import Path

from . import audio as audio_mod


@dataclass
class Verificacao:
    item: str
    estado: str  # ok | aviso | erro
    detalhe: str


def _probe(arq: Path) -> dict:
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_type,width,height,r_frame_rate:format=duration",
                        "-of", "json", str(arq)], capture_output=True, text=True, check=True)
    return json.loads(r.stdout)


def _tela_preta(arq: Path) -> float:
    r = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", "-i", str(arq), "-vf", "blackdetect=d=0.4:pix_th=0.08", "-an", "-f", "null", "-"],
                       capture_output=True, text=True)
    return sum(float(d) for d in re.findall(r"black_duration:([\d.]+)", r.stderr))


def verificar(video: Path, formato_esperado: tuple[int, int], duracao_alvo: float, roteiro: dict, licencas: list[dict],
              metodo_alinhamento: str, revisao: dict | None = None, narracao: Path | None = None) -> list[Verificacao]:
    v: list[Verificacao] = []
    info = _probe(video)
    vid = next((s for s in info["streams"] if s["codec_type"] == "video"), None)
    dur = float(info["format"]["duration"])

    # resolução
    if vid and (vid["width"], vid["height"]) == formato_esperado:
        v.append(Verificacao("Resolução", "ok", f"{vid['width']}x{vid['height']}"))
    else:
        v.append(Verificacao("Resolução", "erro", f"esperado {formato_esperado}, obtido {(vid or {}).get('width')}x{(vid or {}).get('height')}"))

    # duração
    desvio = abs(dur - duracao_alvo) / max(1, duracao_alvo)
    estado = "ok" if desvio <= 0.25 else "aviso" if desvio <= 0.5 else "erro"
    limite_shorts = "" if dur <= 60 else " (acima de 60 s: verifique o limite de cada plataforma)"
    v.append(Verificacao("Duração", estado if dur <= 180 else "erro", f"{dur:.1f} s (alvo {duracao_alvo:.0f} s){limite_shorts}"))

    # volume final
    vol = audio_mod.medir_volume(video)
    if "lufs" in vol:
        st = "ok" if abs(vol["lufs"] + 14) <= 2 else "aviso"
        v.append(Verificacao("Volume final", st, f"{vol['lufs']:.1f} LUFS (alvo -14), pico {vol.get('pico_db', 0):.1f} dBTP"))
    else:
        v.append(Verificacao("Volume final", "erro", "sem áudio"))

    # narração
    if narracao and narracao.exists():
        nv = audio_mod.medir_volume(narracao)
        v.append(Verificacao("Qualidade da narração", "ok" if nv.get("pico_db", 0) < -0.5 else "aviso",
                             f"{nv.get('lufs', 0):.1f} LUFS, pico {nv.get('pico_db', 0):.1f} dBTP"))
    else:
        v.append(Verificacao("Qualidade da narração", "aviso", "vídeo sem narração"))

    # sincronização das legendas
    st = {"tts": "ok", "whisper": "ok", "estimado": "aviso"}.get(metodo_alinhamento, "aviso")
    v.append(Verificacao("Sincronização das legendas", st, {
        "tts": "tempos informados pelo próprio sintetizador de voz",
        "whisper": "tempos medidos por transcrição local (faster-whisper)",
        "estimado": "tempos estimados pelas pausas da fala: confira na prévia"}.get(metodo_alinhamento, metodo_alinhamento)))

    # telas pretas (falhas de mídia/transição)
    preto = _tela_preta(video)
    v.append(Verificacao("Transições e telas pretas", "ok" if preto < 0.5 else "aviso", f"{preto:.1f} s de tela preta"))

    # repetição de cenas e correspondência roteiro x imagem
    arquivos = [c["visual"].get("arquivo") for c in roteiro.get("cenas", []) if c["visual"].get("tipo") == "midia"]
    rep = [a for a, n in Counter(a for a in arquivos if a).items() if n > 1]
    v.append(Verificacao("Repetição de cenas", "aviso" if rep else "ok", f"repetidas: {rep}" if rep else "nenhuma mídia repetida"))
    sem_midia = [i + 1 for i, c in enumerate(roteiro.get("cenas", [])) if c["visual"].get("tipo") == "midia" and not c["visual"].get("arquivo")]
    v.append(Verificacao("Correspondência roteiro x imagens", "erro" if sem_midia else "ok",
                         f"cenas sem mídia: {sem_midia}" if sem_midia else "todas as cenas têm visual"))

    # direitos de uso
    sem_lic = [l.get("arquivo_local") or l.get("id_externo") for l in licencas if not l.get("licenca") or l.get("licenca") == "não registrada"]
    v.append(Verificacao("Direitos de uso dos materiais", "erro" if sem_lic else "ok",
                         f"sem licença registrada: {sem_lic}" if sem_lic else f"{len(licencas)} materiais com licença registrada"))

    # ortografia, fatos e pontos do roteirista
    probs = roteiro.get("_problemas", [])
    verificar_humano = roteiro.get("pontos_a_verificar", [])
    if revisao:
        ort = [p for p in revisao.get("problemas", []) if p["tipo"] == "ortografia"]
        fat = [p for p in revisao.get("problemas", []) if p["tipo"] == "fato"]
        v.append(Verificacao("Ortografia", "aviso" if ort else "ok", "; ".join(p["descricao"] for p in ort) or "nenhum erro apontado"))
        v.append(Verificacao("Exatidão das informações", "erro" if fat else ("aviso" if verificar_humano else "ok"),
                             "; ".join(p["descricao"] for p in fat) or ("conferir: " + "; ".join(verificar_humano) if verificar_humano else "fatos apoiados pela pesquisa")))
    else:
        v.append(Verificacao("Ortografia e exatidão", "aviso", "revisão por IA não executada: revise manualmente"))
    if probs:
        v.append(Verificacao("Validação do roteiro", "aviso", "; ".join(probs)))
    if not roteiro.get("fontes"):
        v.append(Verificacao("Fontes", "aviso", "roteiro sem fontes registradas"))
    return v


def resumo(vs: list[Verificacao]) -> str:
    return "erro" if any(x.estado == "erro" for x in vs) else "aviso" if any(x.estado == "aviso" for x in vs) else "ok"


def relatorio_md(vs: list[Verificacao]) -> str:
    icone = {"ok": "✅", "aviso": "⚠️", "erro": "❌"}
    linhas = ["# Controle de qualidade", "", f"Resultado: {icone[resumo(vs)]} {resumo(vs)}", "", "| Item | Estado | Detalhe |", "|---|---|---|"]
    linhas += [f"| {x.item} | {icone[x.estado]} | {x.detalhe.replace('|', '/')} |" for x in vs]
    return "\n".join(linhas) + "\n"


def para_json(vs: list[Verificacao]) -> list[dict]:
    return [asdict(x) for x in vs]
