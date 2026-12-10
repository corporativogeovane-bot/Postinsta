"""Gerenciador Kaggle com API falsa e lógica do notebook com modelo falso (sem rede, sem GPU)."""
import datetime as dt
import json
import sys
import types
from pathlib import Path

import numpy as np
import pytest

from estudio.banco import Banco
from estudio.config import Config
from estudio.kaggle.gerenciador import CotaInsuficiente, GerenciadorKaggle, _estado

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "kaggle_notebooks"))
import chatterbox_lote as nb  # noqa: E402


class ApiFalsa:
    """Simula o servidor: guarda o dataset enviado e 'executa' o notebook rodando o script de verdade."""

    def __init__(self, tmp, usado_h=1.0, total_h=30.0, falhar_ids=()):
        self.tmp = Path(tmp)
        self.usado_h, self.total_h = usado_h, total_h
        self.falhar_ids = set(falhar_ids)
        self.datasets = {}
        self.pushes = []
        self.status_seq = []

    def quota_view(self):
        g = types.SimpleNamespace(time_used=dt.timedelta(hours=self.usado_h), total_time_allowed=dt.timedelta(hours=self.total_h))
        return types.SimpleNamespace(gpu_quota=g, quota_refresh_time=dt.datetime(2026, 12, 12))

    def dataset_status(self, ref):
        return "ready" if ref in self.datasets else None

    def _guardar(self, pasta):
        meta = json.loads((Path(pasta) / "dataset-metadata.json").read_text())
        self.datasets[meta["id"]] = json.loads((Path(pasta) / "job.json").read_text())

    def dataset_create_new(self, pasta, public=False, **kw):
        assert public is False  # nunca público
        self._guardar(pasta)

    def dataset_create_version(self, pasta, notas, **kw):
        self._guardar(pasta)

    def kernels_push(self, pasta, timeout=None):
        meta = json.loads((Path(pasta) / "kernel-metadata.json").read_text())
        assert meta["is_private"] and meta["enable_gpu"]
        self.pushes.append(meta)
        self.status_seq = ["KernelWorkerStatus.QUEUED", "KernelWorkerStatus.RUNNING", "KernelWorkerStatus.COMPLETE"]
        return types.SimpleNamespace(error=None, version_number=len(self.pushes))

    def kernels_status(self, ref):
        s = self.status_seq.pop(0) if len(self.status_seq) > 1 else self.status_seq[0]
        return types.SimpleNamespace(status=s, failure_message="")

    def kernels_output(self, ref, path, force=False, quiet=True):
        job = self.datasets[self.pushes[-1]["dataset_sources"][0]]
        out = Path(path)
        res = {"itens": {}}
        for it in job["itens"]:
            if it["id"] in self.falhar_ids:
                res["itens"][it["id"]] = {"estado": "erro", "erro": "CUDA out of memory", "segundos_gpu": 3}
                self.falhar_ids.discard(it["id"])  # falha só na primeira vez
            else:
                (out / f"{it['id']}.wav").write_bytes(b"RIFF")
                res["itens"][it["id"]] = {"estado": "ok", "arquivo": f"{it['id']}.wav", "segundos_audio": 5, "segundos_gpu": 7}
        (out / "resultado.json").write_text(json.dumps(res))
        return [], "ok"


@pytest.fixture
def ger(tmp_path):
    cfg = Config.carregar(tmp_path)
    cfg.dados["kaggle"]["usuario"] = "fulano"
    banco = Banco(tmp_path / "k.db")

    def criar(**kw):
        api = ApiFalsa(tmp_path, **kw)
        return GerenciadorKaggle(cfg, banco, api=api, dormir=lambda s: None), api
    return criar


def _itens(*ids):
    return [{"id": i, "texto": "Olá.", "idioma": "pt"} for i in ids]


def test_estados():
    assert _estado(types.SimpleNamespace(status="KernelWorkerStatus.COMPLETE")) == "concluida"
    assert _estado("error") == "falhou"
    assert _estado("KernelWorkerStatus.CANCEL_ACKNOWLEDGED") == "cancelada"
    assert _estado("KernelWorkerStatus.RUNNING") == "executando"
    assert _estado("KernelWorkerStatus.QUEUED") == "na_fila"


def test_lote_completo(ger, tmp_path):
    g, api = ger()
    voz = tmp_path / "voz.wav"
    voz.write_bytes(b"RIFF")
    tid = g.enfileirar("narracao", "p1", _itens("a", "b"), [voz], unidades=60)
    t = g.executar(tid)
    assert t["estado"] == "concluida" and t["segundos_gpu"] >= 14
    assert set(g.arquivos_de(tid)) == {"a", "b"}
    assert api.pushes[0]["machine_shape"] == "NvidiaTeslaT4"
    assert api.datasets["fulano/estudio-ia-entrada-narracao"]["itens"][0]["id"] == "a"


def test_falha_parcial_reenfileira_so_o_que_faltou(ger):
    g, api = ger(falhar_ids={"b"})
    tid = g.enfileirar("narracao", "p1", _itens("a", "b", "c"), [], unidades=90)
    t = g.executar(tid)
    assert t["estado"] == "falhou" and "out of memory" in t["erro"]
    assert set(g.arquivos_de(tid)) == {"a", "c"}
    nova = [x for x in g.listar() if x["id"] != tid][0]
    assert [i["id"] for i in json.loads(nova["entrada"])["itens"]] == ["b"]
    assert g.executar(nova["id"])["estado"] == "concluida"


def test_cota_insuficiente_nao_envia(ger):
    g, api = ger(usado_h=29.5, total_h=30)
    tid = g.enfileirar("narracao", "p1", _itens("a"), [], unidades=60)
    with pytest.raises(CotaInsuficiente):
        g.executar(tid)
    assert api.pushes == [] and g.tarefa(tid)["estado"] == "na_fila"


def test_retomar_tarefa_em_execucao_nao_reenvia(ger):
    g, api = ger()
    tid = g.enfileirar("narracao", "p1", _itens("a"), [], unidades=10)
    api._guardar  # dataset já enviado antes do programa fechar:
    api.datasets["fulano/estudio-ia-entrada-narracao"] = {"itens": _itens("a")}
    api.pushes.append({"dataset_sources": ["fulano/estudio-ia-entrada-narracao"]})
    api.status_seq = ["KernelWorkerStatus.RUNNING", "KernelWorkerStatus.COMPLETE"]
    g._atualizar(tid, estado="executando")
    assert g.retomar() == [tid]
    assert g.executar(tid)["estado"] == "concluida"
    assert len(api.pushes) == 1  # não enviou de novo


def test_estimativa_aprende_com_historico(ger):
    g, api = ger()
    inicial = g.estimar_segundos("narracao", 100)
    for _ in range(3):
        tid = g.enfileirar("narracao", "p", _itens("a"), [], unidades=100)
        g._atualizar(tid, estado="concluida", segundos_gpu=300 + 100 * 0.5)
    assert g.estimar_segundos("narracao", 100) < inicial


# ---------- notebook ----------
class TorchFalso:
    """Só o necessário de torch: zeros, cat, cuda."""
    class _T(np.ndarray):
        def cpu(self):
            return self
    cuda = types.SimpleNamespace(is_available=lambda: False)

    @staticmethod
    def zeros(forma):
        return np.zeros(forma).view(TorchFalso._T)

    @staticmethod
    def cat(lst, dim=-1):
        return np.concatenate(lst, axis=dim).view(TorchFalso._T)


class GeradorFalso:
    def __init__(self, falhar_em=None):
        self.chamadas = []
        self.falhar_em = falhar_em

    def gerar(self, texto, idioma, voz, expr, cfg, temp):
        self.chamadas.append((texto, idioma, voz, expr))
        if self.falhar_em and self.falhar_em in texto:
            raise RuntimeError("falhou")
        return TorchFalso.zeros((1, 100)) + 0.1, 1000


def test_dividir_texto_respeita_limite_e_pausas():
    t = "Primeira frase. Segunda frase!\n\nNovo parágrafo aqui. " + "palavra " * 60
    partes = nb.dividir_texto(t, limite=80)
    assert all(len(p) <= 80 for p, _ in partes)
    assert partes[0][1] == "paragrafo" or partes[0][1] == "frase"
    assert partes[-1][1] == "fim"
    assert " ".join(p for p, _ in partes).split() == t.split()


def test_notebook_processa_salva_e_retoma(tmp_path):
    salvos = {}
    ta = types.SimpleNamespace(save=lambda caminho, audio, sr: (salvos.__setitem__(Path(caminho).name, audio.shape), Path(caminho).write_bytes(b"x")))
    job = {"itens": [{"id": "x", "texto": "Uma frase. Outra frase.", "idioma": "pt", "voz": "v.wav", "pausa_frase_ms": 100},
                     {"id": "y", "texto": "Esta quebra.", "idioma": "en"}]}
    g = GeradorFalso(falhar_em="quebra")
    r = nb.processar(job, tmp_path, tmp_path / "out", g, TorchFalso, ta)
    assert r["itens"]["x"]["estado"] == "ok" and r["itens"]["y"]["estado"] == "erro"
    assert g.chamadas[0][2].endswith("v.wav")
    assert salvos["x.wav"] == (1, 100)  # as duas frases cabem num só trecho; sem pausa depois do fim
    # segunda execução (retomada): não refaz o que já está ok
    g2 = GeradorFalso()
    r2 = nb.processar(job, tmp_path, tmp_path / "out", g2, TorchFalso, ta)
    assert [c[0] for c in g2.chamadas] == ["Esta quebra."]
    assert r2["itens"]["y"]["estado"] == "ok"
