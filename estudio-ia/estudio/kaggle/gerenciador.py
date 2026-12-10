"""Gerenciador de tarefas remotas no Kaggle (API oficial `kaggle`).

Fluxo de um lote:
  1. empacota as entradas (job.json + arquivos) e publica como nova versão de um
     dataset PRIVADO do usuário;
  2. envia (push) o notebook privado com GPU, que lê esse dataset;
  3. consulta o estado até terminar, registrando o tempo de GPU usado;
  4. baixa a saída (áudios/imagens + resultado.json);
  5. itens que falharam voltam para a fila (até `max_tentativas`).

Respeita a cota: antes de enviar, consulta a cota semanal oficial de GPU e só
envia se sobrar a reserva configurada. Não há nenhum mecanismo para contornar
cotas ou limites de sessão.
"""
from __future__ import annotations

import json
import os
import shutil
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from ..banco import Banco
from ..config import Config, mascarar

RAIZ = Path(__file__).resolve().parent.parent.parent
NOTEBOOKS = RAIZ / "kaggle_notebooks"

TIPOS = {
    "narracao": {"script": "chatterbox_lote.py", "slug": "estudio-ia-chatterbox", "dataset": "estudio-ia-entrada-narracao"},
    "imagens": {"script": "imagens_lote.py", "slug": "estudio-ia-imagens", "dataset": "estudio-ia-entrada-imagens"},
    "video": {"script": "video_lote.py", "slug": "estudio-ia-video", "dataset": "estudio-ia-entrada-video"},
}

TERMINAIS = {"concluida", "falhou", "cancelada"}


class ErroKaggle(RuntimeError):
    pass


class CotaInsuficiente(ErroKaggle):
    pass


@dataclass
class Cota:
    usadas_h: float
    total_h: float
    renova_em: str

    @property
    def restantes_h(self) -> float:
        return max(0.0, self.total_h - self.usadas_h)


def _estado(status_obj) -> str:
    """Converte o estado do Kaggle (enum ou texto) em: na_fila, executando, concluida, falhou, cancelada."""
    s = str(getattr(status_obj, "status", status_obj)).lower()
    if "complete" in s:
        return "concluida"
    if "error" in s:
        return "falhou"
    if "cancel" in s:
        return "cancelada"
    if "running" in s:
        return "executando"
    return "na_fila"


class GerenciadorKaggle:
    def __init__(self, cfg: Config, banco: Banco, api=None, dormir: Callable[[float], None] = time.sleep):
        self.cfg = cfg
        self.kc = cfg["kaggle"]
        self.banco = banco
        self._api = api
        self.dormir = dormir
        self.trabalho = cfg.caminho("pasta_dados") / "kaggle"
        self.trabalho.mkdir(parents=True, exist_ok=True)

    # ---------------- conexão ----------------
    @property
    def api(self):
        if self._api is None:
            token = self.cfg.credencial("kaggle_token")
            usuario, chave = self.cfg.credencial("kaggle_usuario"), self.cfg.credencial("kaggle_chave")
            if not token and not (usuario and chave):
                raise ErroKaggle("Credenciais do Kaggle não configuradas. Informe o token da API (kaggle.com/settings/api) "
                                 "em Configurações de APIs ou com: python -m estudio credencial definir kaggle_token")
            if token:
                os.environ["KAGGLE_API_TOKEN"] = token
            if usuario and chave:
                os.environ["KAGGLE_USERNAME"], os.environ["KAGGLE_KEY"] = usuario, chave
            from kaggle.api.kaggle_api_extended import KaggleApi

            api = KaggleApi()
            try:
                api.authenticate()
            except (Exception, SystemExit) as e:  # a biblioteca do Kaggle chama exit() quando falha
                raise ErroKaggle("Não foi possível autenticar no Kaggle. Informe o token da API em Configurações de APIs. "
                                 + mascarar(str(e), token, chave)) from None
            self._api = api
        return self._api

    @property
    def usuario(self) -> str:
        u = self.kc.get("usuario") or self.cfg.credencial("kaggle_usuario")
        if not u:
            raise ErroKaggle("Informe o nome de usuário do Kaggle em config.toml ([kaggle] usuario).")
        return u

    def disponivel(self) -> tuple[bool, str]:
        try:
            c = self.cota()
            return c.restantes_h > float(self.kc.get("reserva_cota_horas", 2)), f"{c.restantes_h:.1f} h de GPU restantes"
        except Exception as e:
            return False, str(e)

    # ---------------- cota ----------------
    def cota(self) -> Cota:
        r = self.api.quota_view()
        g = getattr(r, "gpu_quota", None)
        if g is None:
            raise ErroKaggle("O Kaggle não informou a cota de GPU desta conta.")
        renova = getattr(r, "quota_refresh_time", None)
        return Cota(g.time_used.total_seconds() / 3600, g.total_time_allowed.total_seconds() / 3600,
                    renova.isoformat() if renova else "")

    def estimar_segundos(self, tipo: str, unidades: float) -> float:
        """Estima o tempo de GPU com base no histórico (segundos de GPU por unidade); começa conservador."""
        hist = self.banco.consultar(
            "SELECT segundos_gpu, entrada FROM tarefas_kaggle WHERE tipo=? AND estado='concluida' AND segundos_gpu>0"
            " ORDER BY id DESC LIMIT 20", (tipo,))
        por_unidade, fixo = {"narracao": (1.5, 300), "imagens": (25, 420), "video": (240, 600)}[tipo]
        amostras = []
        for h in hist:
            u = json.loads(h["entrada"] or "{}").get("unidades")
            if u:
                amostras.append(max(0.0, h["segundos_gpu"] - fixo) / u)
        if amostras:
            amostras.sort()
            por_unidade = amostras[len(amostras) // 2] * 1.2
        return fixo + por_unidade * unidades

    def verificar_cota(self, segundos_estimados: float):
        c = self.cota()
        reserva = float(self.kc.get("reserva_cota_horas", 2))
        precisa = segundos_estimados / 3600
        if c.restantes_h - precisa < reserva:
            raise CotaInsuficiente(
                f"Cota de GPU insuficiente: restam {c.restantes_h:.1f} h, o lote precisa de ~{precisa:.2f} h e a reserva é {reserva} h."
                f" A cota renova em {c.renova_em or 'data não informada'}.")

    # ---------------- fila ----------------
    def enfileirar(self, tipo: str, projeto: str, itens: list[dict], arquivos: list[Path], unidades: float) -> int:
        entrada = {"itens": itens, "arquivos": [str(a) for a in arquivos], "unidades": unidades}
        return self.banco.executar("INSERT INTO tarefas_kaggle(tipo, projeto, entrada, atualizada) VALUES (?,?,?,datetime('now','localtime'))",
                                   (tipo, projeto, json.dumps(entrada, ensure_ascii=False)))

    def tarefa(self, tid: int) -> dict:
        r = self.banco.consultar("SELECT * FROM tarefas_kaggle WHERE id=?", (tid,))
        if not r:
            raise KeyError(tid)
        return r[0]

    def listar(self, limite: int = 50) -> list[dict]:
        return self.banco.consultar("SELECT * FROM tarefas_kaggle ORDER BY id DESC LIMIT ?", (limite,))

    def _atualizar(self, tid: int, **campos):
        sets = ", ".join(f"{k}=?" for k in campos) + ", atualizada=datetime('now','localtime')"
        self.banco.executar(f"UPDATE tarefas_kaggle SET {sets} WHERE id=?", (*campos.values(), tid))

    def cancelar(self, tid: int):
        """Cancela na fila local. (Uma execução já iniciada no Kaggle termina por lá; o resultado é ignorado.)"""
        self._atualizar(tid, estado="cancelada")

    # ---------------- execução ----------------
    def _preparar_dataset(self, tipo: str, tid: int, entrada: dict) -> Path:
        pasta = self.trabalho / f"dataset_{tipo}"
        if pasta.exists():
            shutil.rmtree(pasta)
        pasta.mkdir(parents=True)
        for a in entrada["arquivos"]:
            shutil.copy2(a, pasta / Path(a).name)
        (pasta / "job.json").write_text(json.dumps({"versao": 1, "tarefa": tid, "itens": entrada["itens"]}, ensure_ascii=False),
                                        encoding="utf-8")
        (pasta / "dataset-metadata.json").write_text(json.dumps({
            "title": TIPOS[tipo]["dataset"], "id": f"{self.usuario}/{TIPOS[tipo]['dataset']}",
            "licenses": [{"name": "other"}]}), encoding="utf-8")
        return pasta

    def _publicar_dataset(self, tipo: str, pasta: Path, tid: int):
        ref = f"{self.usuario}/{TIPOS[tipo]['dataset']}"
        try:
            existe = bool(self.api.dataset_status(ref))
        except Exception:
            existe = False
        if existe:
            self.api.dataset_create_version(str(pasta), f"tarefa {tid}", quiet=True, convert_to_csv=False, delete_old_versions=True)
        else:
            self.api.dataset_create_new(str(pasta), public=False, quiet=True, convert_to_csv=False)
        # espera o dataset ficar pronto antes de rodar o notebook
        for _ in range(60):
            try:
                if str(self.api.dataset_status(ref)).lower() == "ready":
                    return
            except Exception:
                pass
            self.dormir(5)
        raise ErroKaggle("O dataset de entrada não ficou pronto no Kaggle a tempo.")

    def _preparar_notebook(self, tipo: str) -> Path:
        pasta = self.trabalho / f"notebook_{tipo}"
        if pasta.exists():
            shutil.rmtree(pasta)
        pasta.mkdir(parents=True)
        script = TIPOS[tipo]["script"]
        shutil.copy2(NOTEBOOKS / script, pasta / script)
        (pasta / "kernel-metadata.json").write_text(json.dumps({
            "id": f"{self.usuario}/{TIPOS[tipo]['slug']}",
            "title": TIPOS[tipo]["slug"],
            "code_file": script,
            "language": "python",
            "kernel_type": "script",
            "is_private": True,
            "enable_gpu": True,
            "enable_internet": True,
            "machine_shape": self.kc.get("acelerador", "NvidiaTeslaT4"),
            "dataset_sources": [f"{self.usuario}/{TIPOS[tipo]['dataset']}"],
            "competition_sources": [], "kernel_sources": [], "model_sources": [],
        }), encoding="utf-8")
        return pasta

    def executar(self, tid: int, progresso: Callable[[str, str], None] | None = None) -> dict:
        """Executa uma tarefa até o fim (bloqueia). Devolve a tarefa atualizada."""
        avisar = progresso or (lambda e, m: None)
        t = self.tarefa(tid)
        if t["estado"] in TERMINAIS:
            return t
        tipo = t["tipo"]
        entrada = json.loads(t["entrada"])
        estimado = self.estimar_segundos(tipo, entrada.get("unidades", 1))
        try:
            if t["estado"] == "executando":
                # programa foi fechado com o lote rodando: só volta a acompanhar (não reenvia, não gasta GPU de novo)
                avisar("executando", "Retomando acompanhamento do lote no Kaggle")
            else:
                self.verificar_cota(estimado)
                avisar("enviando", "Enviando arquivos para o Kaggle")
                self._atualizar(tid, estado="enviando", tentativas=t["tentativas"] + 1)
                self._publicar_dataset(tipo, self._preparar_dataset(tipo, tid, entrada), tid)
                r = self.api.kernels_push(str(self._preparar_notebook(tipo)), timeout=str(int(self.kc.get("tempo_maximo_min", 120)) * 60))
                if getattr(r, "error", None):
                    raise ErroKaggle(f"Kaggle recusou o notebook: {r.error}")
                versao = str(getattr(r, "version_number", "") or "")
                self._atualizar(tid, estado="executando", versao_notebook=versao)
            t = self.tarefa(tid)
            ref = f"{self.usuario}/{TIPOS[tipo]['slug']}"
            inicio_exec = None
            limite = time.time() + int(self.kc.get("tempo_maximo_min", 120)) * 60 + 900
            while True:
                if self.tarefa(tid)["estado"] == "cancelada":
                    return self.tarefa(tid)
                st = self.api.kernels_status(ref)
                e = _estado(st)
                if e == "executando" and inicio_exec is None:
                    inicio_exec = time.time()
                avisar(e, f"Kaggle: {e}")
                if e in TERMINAIS:
                    break
                if time.time() > limite:
                    raise ErroKaggle("Tempo máximo de espera excedido.")
                self.dormir(int(self.kc.get("intervalo_consulta_s", 30)))
            seg_gpu = (time.time() - inicio_exec) if inicio_exec else 0
            avisar("baixando", "Baixando resultados")
            saida = self.cfg.caminho("pasta_dados") / "kaggle" / f"saida_{tid}"
            saida.mkdir(parents=True, exist_ok=True)
            self.api.kernels_output(ref, str(saida), force=True, quiet=True)
            res_arq = saida / "resultado.json"
            resultado = json.loads(res_arq.read_text(encoding="utf-8")) if res_arq.exists() else {"itens": {}}
            itens_ok = {k for k, v in resultado.get("itens", {}).items() if v.get("estado") == "ok"}
            faltando = [i for i in entrada["itens"] if i["id"] not in itens_ok]
            seg_gpu = max(seg_gpu, sum(v.get("segundos_gpu", 0) for v in resultado.get("itens", {}).values()))
            if not faltando:
                self._atualizar(tid, estado="concluida", saida=str(saida), segundos_gpu=seg_gpu, erro=None)
            else:
                msg = getattr(st, "failure_message", "") or "; ".join(
                    f"{k}: {v.get('erro')}" for k, v in resultado.get("itens", {}).items() if v.get("estado") != "ok")
                self._atualizar(tid, estado="falhou", saida=str(saida), segundos_gpu=seg_gpu, erro=msg[:2000] or e)
                self._reenfileirar_faltando(t, entrada, faltando)
        except CotaInsuficiente as e:
            self._atualizar(tid, estado="na_fila", erro=str(e))
            raise
        except Exception as e:
            msg = mascarar(str(e), self.cfg.credencial("kaggle_chave"), self.cfg.credencial("kaggle_token"))
            self._atualizar(tid, estado="falhou", erro=msg[:2000])
            if not isinstance(e, ErroKaggle):
                raise ErroKaggle(msg) from None
            raise
        return self.tarefa(tid)

    def _reenfileirar_faltando(self, t: dict, entrada: dict, faltando: list[dict]):
        max_t = 3
        if t["tentativas"] + 1 >= max_t:
            return
        nova = dict(entrada, itens=faltando, unidades=entrada.get("unidades", 1) * len(faltando) / max(1, len(entrada["itens"])))
        tid = self.banco.executar(
            "INSERT INTO tarefas_kaggle(tipo, projeto, entrada, tentativas, atualizada) VALUES (?,?,?,?,datetime('now','localtime'))",
            (t["tipo"], t["projeto"], json.dumps(nova, ensure_ascii=False), t["tentativas"] + 1))
        return tid

    def retomar(self) -> list[int]:
        """Tarefas interrompidas (programa fechado no meio) voltam a ser acompanhadas/enviadas."""
        pendentes = self.banco.consultar("SELECT id FROM tarefas_kaggle WHERE estado IN ('na_fila','enviando','executando') ORDER BY id")
        return [p["id"] for p in pendentes]

    def arquivos_de(self, tid: int) -> dict[str, Path]:
        """{id_do_item: caminho_do_arquivo} de uma tarefa concluída (ou parcialmente concluída)."""
        t = self.tarefa(tid)
        if not t["saida"]:
            return {}
        saida = Path(t["saida"])
        res_arq = saida / "resultado.json"
        if not res_arq.exists():
            return {}
        res = json.loads(res_arq.read_text(encoding="utf-8"))
        return {k: saida / v["arquivo"] for k, v in res.get("itens", {}).items() if v.get("estado") == "ok" and (saida / v["arquivo"]).exists()}
