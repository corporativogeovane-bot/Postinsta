"""Testes do motor de cenas, legendas, áudio e montagem (rodam sem internet nem chaves)."""
import json
import subprocess
from pathlib import Path

import numpy as np
import pytest

from estudio import audio
from estudio.cenas import tipos
from estudio.cenas.base import Contexto, Tema, abreviar, formatar_numero
from estudio.legendas import Palavra, alinhar_estimado, casar_com_roteiro, escrever_srt, palavras_do_texto
from estudio.montagem import Montador, dividir_por_cena, momentos_da_cena, montar


def sondar(arq):
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_type,width,height:format=duration",
                        "-of", "json", str(arq)], capture_output=True, text=True, check=True)
    return json.loads(r.stdout)


def test_formatos_numero():
    assert formatar_numero(349496.4) == "349.496"
    assert formatar_numero(1234.5, 2) == "1.234,50"
    assert abreviar(349496) == "349 mil"
    assert abreviar(2_500_000) == "2,5 mi"
    assert abreviar(23004) == "23 mil"
    assert abreviar(1500, "en") == "1.5K"


def test_passos_eixo_redondos():
    assert tipos.passos_eixo(363000) == [100000, 200000, 300000]
    assert tipos.passos_eixo(0) == []


def test_todos_os_tipos_desenham_em_todos_os_formatos():
    from PIL import Image
    exemplos = {
        "texto_cinetico": {"linhas": [{"texto": "Olá mundo", "cor": "destaque"}]},
        "contador": {"de": 0, "ate": 100, "rotulo": "teste"},
        "grafico_linha": {"pontos": [0, 1, 4, 9], "marcadores": [{"indice": 3, "rotulo": "9"}]},
        "barras": {"itens": [{"rotulo": "A", "valor": 3}, {"rotulo": "B", "valor": 1}]},
        "grade_proporcao": {"grupos": [{"rotulo": "x", "quantidade": 30}, {"rotulo": "y", "quantidade": 70}]},
        "linha_do_tempo": {"eventos": [{"marco": "1", "texto": "a"}, {"marco": "2", "texto": "b"}]},
        "ranking": {"itens": [{"posicao": 1, "nome": "A"}, {"posicao": 2, "nome": "B"}]},
        "comparacao_tamanho": {"itens": [{"rotulo": "A", "valor": 2}, {"rotulo": "B", "valor": 1}]},
        "midia": {"titulo": "x"},
    }
    assert set(exemplos) == set(tipos.REGISTRO)
    for w, h in ((540, 960), (960, 540), (540, 540)):
        ctx = Contexto(w, h, Tema())
        for nome, p in exemplos.items():
            cena = tipos.criar(nome, p, ctx, 3.0)
            for t in (0.0, 1.0, 2.9):
                img = Image.new("RGBA", (w, h), (0, 0, 0, 255))
                cena.desenhar(img, t)


def test_tipo_desconhecido():
    with pytest.raises(ValueError):
        tipos.criar("nao_existe", {}, Contexto(100, 100, Tema()), 1)


def _palavras(texto, t0=0.0, passo=0.3):
    res = []
    for p in palavras_do_texto(texto):
        res.append(Palavra(p, t0, t0 + passo - 0.05))
        t0 += passo
    return res


def test_dividir_por_cena_e_gatilhos():
    cenas = [{"narracao": "um dois três", "visual": {"tipo": "texto_cinetico"}},
             {"narracao": "quatro cinco seis sete", "visual": {"tipo": "contador", "gatilho_fim": "seis sete"}}]
    ws = _palavras("um dois três") + _palavras("quatro cinco seis sete", t0=1.5)
    cps = dividir_por_cena(cenas, ws, 3.0)
    assert cps[0].inicio == 0 and cps[0].fim == cps[1].inicio
    assert 1.0 < cps[1].inicio <= 1.5
    assert cps[1].fim >= ws[-1].fim
    m = momentos_da_cena(cps[1])
    assert m["seis sete"] == pytest.approx(ws[5].inicio - cps[1].inicio)


def test_casar_com_roteiro_preserva_ortografia():
    ouvidas = [("cem", 0.0, 0.2), ("reais", 0.25, 0.5), ("por", 0.55, 0.7), ("mes", 0.75, 1.0), ("trinta", 1.2, 1.5)]
    r = casar_com_roteiro("Cem reais por mês. Durante trinta", ouvidas)
    assert [p.texto for p in r] == ["Cem", "reais", "por", "mês.", "Durante", "trinta"]
    assert r[3].inicio == 0.75
    assert 1.0 <= r[4].inicio < 1.2  # "Durante" não foi ouvida: interpolada entre vizinhas


def test_alinhamento_estimado_com_audio_real(tmp_path):
    # áudio: 1 s de tom, 0,6 s de silêncio, 1 s de tom
    wav = tmp_path / "fala.wav"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "sine=f=300:d=1", "-f", "lavfi", "-i",
                    "anullsrc=r=44100:cl=mono:d=0.6", "-f", "lavfi", "-i", "sine=f=300:d=1", "-filter_complex",
                    "[0][1][2]concat=n=3:v=0:a=1", str(wav)], check=True)
    r = alinhar_estimado(wav, "aaaa bbbb cccc dddd")
    assert len(r) == 4
    assert r[0].inicio == pytest.approx(0, abs=0.05)
    assert r[2].inicio == pytest.approx(1.6, abs=0.1)  # a terceira palavra começa depois do silêncio
    srt = escrever_srt(r, tmp_path / "x.srt")
    assert "00:00:00,000 -->" in srt.read_text(encoding="utf-8")


def test_mixagem_normaliza_volume(tmp_path):
    dur = 6.0
    voz = tmp_path / "voz.wav"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "sine=f=220:d=5", "-af", "volume=0.05", str(voz)], check=True)
    mus = audio.salvar(tmp_path / "m.wav", audio.gerar_musica(dur, "epico", semente=3))
    sfx = audio.salvar(tmp_path / "s.wav", audio.gerar_efeitos(dur, [(1.0, "whoosh"), (2.0, "pop"), (3.0, "impacto"), (5.0, "sino")]))
    out = audio.mixar(tmp_path / "final.wav", dur, voz, mus, sfx)
    v = audio.medir_volume(out)
    assert v["lufs"] == pytest.approx(-14, abs=1.5)
    assert v["pico_db"] <= -0.5


def test_render_curto_tem_resolucao_e_duracao_certas(tmp_path):
    cenas = [{"narracao": "Olá mundo bonito", "visual": {"tipo": "texto_cinetico", "linhas": [{"texto": "Olá"}]}},
             {"narracao": "dez mil pessoas", "visual": {"tipo": "contador", "de": 0, "ate": 10000}}]
    ws = _palavras("Olá mundo bonito") + _palavras("dez mil pessoas", t0=1.2)
    r = montar({"cenas": cenas}, tmp_path, None, ws, 2.4, formato="1:1", previa=True)
    info = sondar(r["video"])
    v = [s for s in info["streams"] if s["codec_type"] == "video"][0]
    assert (v["width"], v["height"]) == (540, 540)
    assert any(s["codec_type"] == "audio" for s in info["streams"])
    assert float(info["format"]["duration"]) == pytest.approx(r["duracao"], abs=0.15)
    assert (tmp_path / "trabalho" / "plano_cenas.json").exists()


def test_codificador_inexistente_cai_para_cpu():
    m = Montador({"cenas": []}, Path("."), codificador="h264_inexistente")
    assert m.cod == "libx264"


def test_musica_sem_estouro():
    s = audio.gerar_musica(4.0, "misterio", semente=5)
    assert np.isfinite(s).all() and np.abs(s).max() <= 1.0
