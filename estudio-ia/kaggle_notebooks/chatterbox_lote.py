"""Notebook (script) do Kaggle: gera narrações em lote com Chatterbox TTS.

Executado pelo Kaggle com GPU. Lê `job.json` do dataset de entrada, carrega o
modelo UMA vez e gera todos os itens. Cada áudio é salvo assim que fica pronto,
junto com `resultado.json`, para que um lote interrompido possa ser retomado
(o programa local reenvia só o que faltou).

Formato do job.json:
{
  "itens": [{"id": "proj1_pt", "texto": "...", "idioma": "pt", "voz": "minha_voz.wav" | null,
             "expressividade": 0.5, "cfg": 0.5, "temperatura": 0.8,
             "pausa_frase_ms": 250, "pausa_paragrafo_ms": 600}],
  "versao": 1
}
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
import traceback
from pathlib import Path

ENTRADA_PADRAO = "/kaggle/input"
SAIDA_PADRAO = "/kaggle/working"
MAX_CARACTERES = 280  # trechos maiores perdem qualidade no Chatterbox


def instalar():
    try:
        import chatterbox  # noqa: F401
        return
    except ImportError:
        pass
    subprocess.check_call([sys.executable, "-m", "pip", "install", "-q", "chatterbox-tts"])


def achar_job(raiz: Path) -> Path:
    achados = sorted(raiz.rglob("job.json"))
    if not achados:
        raise FileNotFoundError(f"job.json não encontrado em {raiz}")
    return achados[0]


def dividir_texto(texto: str, limite: int = MAX_CARACTERES) -> list[tuple[str, str]]:
    """Divide em frases (respeitando o limite). Devolve [(trecho, tipo_de_pausa_depois)]."""
    res = []
    paragrafos = [p.strip() for p in re.split(r"\n\s*\n", texto) if p.strip()]
    for pi, par in enumerate(paragrafos):
        frases = [f.strip() for f in re.split(r"(?<=[.!?…])\s+", par) if f.strip()]
        atual = ""
        for f in frases:
            if len(atual) + len(f) + 1 <= limite:
                atual = (atual + " " + f).strip()
            else:
                if atual:
                    res.append((atual, "frase"))
                while len(f) > limite:  # frase gigante: corta em vírgulas/espaços
                    corte = max(f.rfind(",", 0, limite), f.rfind(" ", 0, limite))
                    corte = corte if corte > 0 else limite
                    res.append((f[:corte + 1].strip(), "frase"))
                    f = f[corte + 1:].strip()
                atual = f
        if atual:
            res.append((atual, "paragrafo" if pi < len(paragrafos) - 1 else "fim"))
    return res


class Gerador:
    """Mantém os modelos carregados durante toda a sessão (um por família)."""

    def __init__(self, dispositivo: str):
        self.disp = dispositivo
        self._mtl = None

    def modelo(self):
        if self._mtl is None:
            from chatterbox.mtl_tts import ChatterboxMultilingualTTS

            self._mtl = ChatterboxMultilingualTTS.from_pretrained(device=self.disp)
        return self._mtl

    def gerar(self, texto: str, idioma: str, voz: str | None, expressividade: float, cfg: float, temperatura: float):
        m = self.modelo()
        kw = dict(language_id=idioma, exaggeration=expressividade, cfg_weight=cfg, temperature=temperatura)
        if voz:
            kw["audio_prompt_path"] = voz
        wav = m.generate(texto, **kw)
        return wav, m.sr


def processar(job: dict, pasta_job: Path, saida: Path, gerador, torch_mod, torchaudio_mod) -> dict:
    saida.mkdir(parents=True, exist_ok=True)
    arq_res = saida / "resultado.json"
    resultado = json.loads(arq_res.read_text()) if arq_res.exists() else {"itens": {}}
    resultado.update({"inicio": resultado.get("inicio", time.time()), "gpu": _gpu(torch_mod)})
    for item in job["itens"]:
        iid = item["id"]
        if resultado["itens"].get(iid, {}).get("estado") == "ok":
            continue
        t0 = time.time()
        try:
            voz = item.get("voz")
            voz = str(pasta_job / voz) if voz else None
            pedacos = []
            sr = None
            for trecho, pausa in dividir_texto(item["texto"]):
                wav, sr = gerador.gerar(trecho, item.get("idioma", "pt"), voz, float(item.get("expressividade", 0.5)),
                                        float(item.get("cfg", 0.5)), float(item.get("temperatura", 0.8)))
                pedacos.append(wav)
                ms = {"frase": item.get("pausa_frase_ms", 250), "paragrafo": item.get("pausa_paragrafo_ms", 600)}.get(pausa, 0)
                if ms:
                    pedacos.append(torch_mod.zeros((wav.shape[0], int(sr * ms / 1000))))
            audio = torch_mod.cat(pedacos, dim=-1)
            destino = saida / f"{iid}.wav"
            torchaudio_mod.save(str(destino), audio.cpu(), sr)
            resultado["itens"][iid] = {"estado": "ok", "arquivo": destino.name, "segundos_audio": round(audio.shape[-1] / sr, 2),
                                       "segundos_gpu": round(time.time() - t0, 1)}
        except Exception as e:  # registra e segue para o próximo item
            resultado["itens"][iid] = {"estado": "erro", "erro": f"{type(e).__name__}: {e}", "detalhe": traceback.format_exc()[-1500:],
                                       "segundos_gpu": round(time.time() - t0, 1)}
        resultado["atualizado"] = time.time()
        arq_res.write_text(json.dumps(resultado, ensure_ascii=False, indent=1))
    resultado["fim"] = time.time()
    arq_res.write_text(json.dumps(resultado, ensure_ascii=False, indent=1))
    return resultado


def _gpu(torch_mod) -> dict:
    try:
        if torch_mod.cuda.is_available():
            p = torch_mod.cuda.get_device_properties(0)
            return {"nome": p.name, "vram_gb": round(p.total_memory / 1e9, 1)}
    except Exception:
        pass
    return {"nome": "cpu", "vram_gb": 0}


def main():
    entrada = Path(os.environ.get("ESTUDIO_ENTRADA", ENTRADA_PADRAO))
    saida = Path(os.environ.get("ESTUDIO_SAIDA", SAIDA_PADRAO))
    arq_job = achar_job(entrada)
    job = json.loads(arq_job.read_text(encoding="utf-8"))
    instalar()
    import torch
    import torchaudio

    disp = "cuda" if torch.cuda.is_available() else "cpu"
    print(f"Dispositivo: {disp} | itens: {len(job['itens'])}", flush=True)
    r = processar(job, arq_job.parent, saida, Gerador(disp), torch, torchaudio)
    ok = sum(1 for v in r["itens"].values() if v["estado"] == "ok")
    print(f"Concluído: {ok}/{len(job['itens'])} itens", flush=True)


if __name__ == "__main__":
    main()
