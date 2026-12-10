"""Projeto completo, ponta a ponta, com serviços externos falsos e mídia/áudio/render reais."""
import json
import subprocess
import types
from pathlib import Path

import pytest

from estudio.config import Config
from estudio.perfis import Perfil
from estudio.projeto import ETAPAS, EtapaBloqueada, Projeto, Servicos
from tests.test_kaggle import ApiFalsa
from tests.test_roteiro import Falso

PESQUISA = {"resumo": "r", "fatos": [{"fato": "O guepardo chega a 110 km/h", "numero": "110", "fonte_url": "https://x.org", "confianca": "alta"}],
            "fontes": [{"titulo": "X", "url": "https://x.org"}], "controversias": []}
ROTEIRO = {
    "tema": "Guepardo", "angulo": "velocidade", "titulo": "O animal mais rápido da terra", "descricao": "Curiosidade.",
    "hashtags": ["#animais", "#curiosidades", "#natureza"], "clima_musica": "inspirador",
    "cenas": [
        {"narracao": "Qual é o animal mais rápido da terra?", "objetivo": "gancho",
         "visual": {"tipo": "texto_cinetico", "linhas": [{"texto": "O mais rápido?", "cor": "destaque", "gatilho": "rápido", "tremer": False}]}},
        {"narracao": "É o guepardo, que vive na savana africana.", "objetivo": "contexto",
         "visual": {"tipo": "midia", "fonte": "banco", "termos_busca": ["cheetah savanna"], "prompt_imagem": "cheetah", "movimento": "zoom_in", "titulo": None}},
        {"narracao": "Ele chega a cento e dez quilômetros por hora.", "objetivo": "dado",
         "visual": {"tipo": "contador", "de": 0, "ate": 110, "prefixo": "", "sufixo": " km/h", "casas": 0, "rotulo": "velocidade",
                    "gatilho_inicio": None, "gatilho_fim": "cento"}},
    ],
    "fontes": [{"titulo": "X", "url": "https://x.org"}], "avisos": [], "pontos_a_verificar": [],
}
REVISAO = {"aprovado": True, "problemas": []}


def _wav(destino: Path, dur=7.5):
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"sine=f=200:d={dur}", "-af", "volume=0.3", str(destino)], check=True)


class Resp:
    def __init__(self, dados=None, corpo=b""):
        self.dados, self.corpo = dados, corpo

    def raise_for_status(self):
        pass

    def json(self):
        return self.dados

    def iter_content(self, n):
        yield self.corpo

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class SessaoFalsa:
    def __init__(self, mp4: Path):
        self.mp4 = mp4
        self.pedidos = []

    def get(self, url, params=None, headers=None, timeout=None, stream=False):
        self.pedidos.append((url, params, headers))
        if "api.pexels.com/videos" in url:
            return Resp({"videos": [{"id": 77, "url": "https://www.pexels.com/video/77/", "duration": 12, "user": {"name": "Ana", "url": "u"},
                                     "video_files": [{"link": "https://videos.pexels.com/77.mp4", "width": 1080, "height": 1920, "file_type": "video/mp4"}]}]})
        if url.endswith("77.mp4"):
            return Resp(corpo=self.mp4.read_bytes())
        return Resp({"videos": [], "photos": [], "hits": []})


class ApiKaggleComAudio(ApiFalsa):
    def kernels_output(self, ref, path, force=False, quiet=True):
        job = self.datasets[self.pushes[-1]["dataset_sources"][0]]
        res = {"itens": {}}
        for it in job["itens"]:
            _wav(Path(path) / f"{it['id']}.wav")
            res["itens"][it["id"]] = {"estado": "ok", "arquivo": f"{it['id']}.wav", "segundos_gpu": 20}
        (Path(path) / "resultado.json").write_text(json.dumps(res))
        return [], "ok"


@pytest.fixture
def servicos(tmp_path, monkeypatch):
    monkeypatch.setenv("PEXELS_API_KEY", "chave-teste-pexels")
    monkeypatch.delenv("PIXABAY_API_KEY", raising=False)
    cfg = Config.carregar(tmp_path)
    cfg.dados["kaggle"]["usuario"] = "fulano"
    cfg.dados["midia"]["provedores"] = ["pexels"]
    cfg.dados["video"]["codificador"] = "libx264"
    mp4 = tmp_path / "fonte.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=s=720x1280:r=30:d=4", str(mp4)], check=True)
    sessao = SessaoFalsa(mp4)
    s = Servicos.criar(cfg, cliente_openai=Falso([PESQUISA, ROTEIRO, REVISAO]), api_kaggle=ApiKaggleComAudio(tmp_path), sessao_http=sessao)
    s.kaggle.dormir = lambda x: None
    return s, sessao


def test_projeto_ponta_a_ponta(servicos):
    s, sessao = servicos
    perfil = Perfil(id="teste", nome_canal="Teste", nicho="curiosidades_animais", duracao_segundos=8, formatos=["1:1"],
                    tema_visual={"nome_canal": "TESTE"})
    p = Projeto.novo(s, perfil, "Velocidade do guepardo")
    eventos = []
    parou = p.executar(s, progresso=lambda e, pr, m: eventos.append(e))
    assert parou == "final"  # parou esperando a aprovação humana da prévia
    assert p.etapa_ok("previa") and (p.pasta / "previa.mp4").exists()
    assert p.estado["etapas"]["narracao"]["provedor"] == "chatterbox (kaggle)"
    assert p.estado["etapas"]["alinhamento"]["metodo"] in ("estimado", "whisper")
    assert p.estado["etapas"]["final"]["estado"] == "aguardando_aprovacao"
    assert p.executar(s) == "final" and not (p.pasta / "video_final.mp4").exists()  # sem aprovação, não renderiza
    with pytest.raises(EtapaBloqueada):  # proteção extra: chamar a etapa direto também é bloqueado
        p._e_final(s, lambda *a: None, lambda: False, None)
    p.aprovar()
    assert p.executar(s) is None
    out = p.pasta / "publicar"
    for nome in ("video.mp4", "narracao.wav", "legendas.srt", "roteiro.txt", "titulo.txt", "descricao.txt", "hashtags.txt",
                 "fontes_e_licencas.md", "thumbnail.jpg", "qualidade.md"):
        assert (out / nome).exists(), nome
    assert list((out / "cenas").glob("*.mp4"))
    lic = (out / "fontes_e_licencas.md").read_text(encoding="utf-8")
    assert "pexels #77" in lic and "Licença Pexels" in lic and "Ana" in lic
    assert "https://x.org" in (out / "descricao.txt").read_text(encoding="utf-8")
    q = json.loads((p.pasta / "qualidade.json").read_text(encoding="utf-8"))
    estados = {x["item"]: x["estado"] for x in q}
    assert estados["Resolução"] == "ok" and estados["Direitos de uso dos materiais"] == "ok"
    assert estados["Volume final"] == "ok"
    # a chave do Pexels foi no cabeçalho, nunca na URL
    assert all("chave-teste-pexels" not in u for u, _, _ in sessao.pedidos)
    # histórico registrado: o mesmo tema agora conta como repetido
    assert s.historico.repetido("Velocidade do guepardo", "teste", "curiosidades_animais")
    # reabrir do disco preserva o estado
    p2 = Projeto.abrir(p.pasta)
    assert p2.proxima_etapa() is None and set(p2.estado["etapas"]) == set(ETAPAS)


def test_kaggle_indisponivel_usa_voz_de_reserva(servicos, monkeypatch, tmp_path):
    s, _ = servicos
    s.kaggle._api.usado_h = 30  # sem cota
    chamadas = []

    def edge_falso(texto, idioma, destino, voz=None, velocidade="+0%"):
        chamadas.append(idioma)
        _wav(destino, 5)
        return destino, [{"texto": w, "inicio": i * 0.3, "fim": i * 0.3 + 0.25} for i, w in enumerate(texto.split())]

    monkeypatch.setattr("estudio.projeto.edge_tts", edge_falso)
    perfil = Perfil(id="t2", nome_canal="T", nicho="curiosidades_animais", duracao_segundos=8, formatos=["9:16"])
    p = Projeto.novo(s, perfil, "Guepardo 2")
    p.executar(s, ate="alinhamento")
    assert p.estado["etapas"]["narracao"]["provedor"] == "edge_tts (reserva)"
    assert "Cota de GPU insuficiente" in p.estado["etapas"]["narracao"]["motivo_reserva"]
    assert p.estado["etapas"]["alinhamento"]["metodo"] == "tts"
    assert chamadas == ["pt-BR"]


def test_repetir_etapa_invalida_as_seguintes(servicos):
    s, _ = servicos
    perfil = Perfil(id="t3", nome_canal="T", nicho="curiosidades_animais", duracao_segundos=8, formatos=["9:16"])
    p = Projeto.novo(s, perfil, "Guepardo 3")
    p.executar(s, ate="revisao")
    p.invalidar_a_partir_de("roteiro")
    assert p.proxima_etapa() == "roteiro" and p.etapa_ok("pesquisa")
