"""Projeto de vídeo: executa as etapas em ordem, salva o estado de cada uma e
permite repetir/retomar. Cada projeto é uma pasta com tudo o que foi gerado.

Etapas: pesquisa → roteiro → revisao → narracao → alinhamento → midia → previa → final → qualidade → exportar
"""
from __future__ import annotations

import datetime as dt
import json
import re
import shutil
import subprocess
import unicodedata
import zlib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from PIL import Image, ImageDraw

from . import legendas, qualidade
from .banco import Banco
from .cenas.base import FORMATOS, Contexto, Tema
from .config import Config
from .custos import Custos
from .historico import Historico
from .ia.cliente import ClienteIA
from .ia.roteiro import Roteirista, texto_narracao
from .kaggle.gerenciador import ErroKaggle, GerenciadorKaggle
from .midia import BuscadorMidia
from .montagem import montar
from .narracao import BancoDeVozes, edge_tts, importar_audio, item_chatterbox, normalizar_audio
from .perfis import Perfil, nichos

ETAPAS = ["pesquisa", "roteiro", "revisao", "narracao", "alinhamento", "midia", "previa", "final", "qualidade", "exportar"]


class EtapaBloqueada(RuntimeError):
    pass


def slug(texto: str, n: int = 40) -> str:
    t = unicodedata.normalize("NFKD", texto.lower())
    t = "".join(c for c in t if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]+", "-", t).strip("-")[:n] or "video"


@dataclass
class Servicos:
    """Tudo que um projeto usa; criado uma vez e compartilhado (interface, lote, linha de comando)."""
    cfg: Config
    banco: Banco = None
    custos: Custos = None
    historico: Historico = None
    ia: ClienteIA = None
    roteirista: Roteirista = None
    kaggle: GerenciadorKaggle = None
    midia: BuscadorMidia = None
    vozes: BancoDeVozes = None

    @classmethod
    def criar(cls, cfg: Config | None = None, **injetar) -> "Servicos":
        cfg = cfg or Config.carregar()
        s = cls(cfg)
        dados = cfg.caminho("pasta_dados")
        s.banco = injetar.get("banco") or Banco(dados / "estudio.db")
        lim = cfg["limites"]
        s.custos = Custos(s.banco, cfg["openai"].get("precos", {}), lim.get("gasto_diario_usd"), lim.get("tokens_diarios"))
        s.historico = Historico(s.banco)
        s.ia = ClienteIA(cfg, s.custos, injetar.get("cliente_openai"))
        s.roteirista = Roteirista(s.ia, s.historico)
        s.kaggle = GerenciadorKaggle(cfg, s.banco, api=injetar.get("api_kaggle"))
        s.midia = BuscadorMidia(cfg, s.banco, injetar.get("sessao_http"))
        s.vozes = BancoDeVozes(cfg.raiz / "vozes")
        return s


@dataclass
class Projeto:
    pasta: Path
    estado: dict = field(default_factory=dict)

    # ---------- criação e persistência ----------
    @classmethod
    def novo(cls, servicos: Servicos, perfil: Perfil, tema: str, idioma: str | None = None, formato: str | None = None,
             angulo: str = "", origem: str | None = None) -> "Projeto":
        idioma = idioma or perfil.idioma
        formato = formato or (perfil.formatos[0] if perfil.formatos else "9:16")
        nome = f"{dt.datetime.now():%Y-%m-%d_%H%M%S}_{slug(tema)}_{idioma}_{formato.replace(':', 'x')}"
        pasta = servicos.cfg.caminho("pasta_projetos") / nome
        pasta.mkdir(parents=True)
        p = cls(pasta, {"id": nome, "tema": tema, "angulo": angulo, "idioma": idioma, "formato": formato, "perfil": perfil.id,
                        "perfil_dados": {k: getattr(perfil, k) for k in perfil.__dataclass_fields__}, "origem": origem,
                        "criado": dt.datetime.now().isoformat(timespec="seconds"), "etapas": {}, "aprovado": False})
        p.salvar()
        return p

    @classmethod
    def abrir(cls, pasta: Path) -> "Projeto":
        return cls(Path(pasta), json.loads((Path(pasta) / "projeto.json").read_text(encoding="utf-8")))

    def salvar(self):
        tmp = self.pasta / "projeto.json.tmp"
        tmp.write_text(json.dumps(self.estado, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
        tmp.replace(self.pasta / "projeto.json")

    @property
    def perfil(self) -> Perfil:
        return Perfil(**self.estado["perfil_dados"])

    def ler(self, nome: str):
        arq = self.pasta / nome
        return json.loads(arq.read_text(encoding="utf-8")) if arq.exists() else None

    def escrever(self, nome: str, dados):
        (self.pasta / nome).write_text(json.dumps(dados, ensure_ascii=False, indent=1), encoding="utf-8")

    def _marcar(self, etapa: str, estado: str, **extra):
        self.estado["etapas"][etapa] = {"estado": estado, "quando": dt.datetime.now().isoformat(timespec="seconds"), **extra}
        self.salvar()

    def etapa_ok(self, etapa: str) -> bool:
        return self.estado["etapas"].get(etapa, {}).get("estado") == "ok"

    def proxima_etapa(self) -> str | None:
        return next((e for e in ETAPAS if not self.etapa_ok(e)), None)

    def precisa_aprovacao(self, s: "Servicos") -> bool:
        return bool(s.cfg["video"].get("previa_antes_de_exportar", True)) and not self.estado.get("aprovado")

    def aprovar(self, aceitar_erros_qualidade: bool = False):
        """Revisão humana: libera a renderização final (e, se pedido, aceita os avisos de erro do controle de qualidade)."""
        self.estado["aprovado"] = True
        self.estado["aprovado_em"] = dt.datetime.now().isoformat(timespec="seconds")
        if aceitar_erros_qualidade:
            self.estado["aceitar_erros_qualidade"] = True
            self.estado["etapas"].pop("qualidade", None)
        if self.estado["etapas"].get("final", {}).get("estado") != "ok":
            self.estado["etapas"].pop("final", None)
        self.salvar()

    def invalidar_a_partir_de(self, etapa: str):
        """Repetir uma etapa invalida as seguintes."""
        for e in ETAPAS[ETAPAS.index(etapa):]:
            self.estado["etapas"].pop(e, None)
        self.salvar()

    # ---------- execução ----------
    def executar(self, s: Servicos, ate: str = "exportar", progresso: Callable[[str, float, str], None] | None = None,
                 cancelado: Callable[[], bool] | None = None, audio_importado: Path | None = None) -> str | None:
        avisar = progresso or (lambda e, p, m: None)
        cancel = cancelado or (lambda: False)
        while True:
            etapa = self.proxima_etapa()
            if etapa is None or ETAPAS.index(etapa) > ETAPAS.index(ate):
                return etapa
            if cancel():
                return etapa
            if etapa == "final" and self.precisa_aprovacao(s):
                self._marcar("final", "aguardando_aprovacao")
                avisar(etapa, 0.0, "Prévia pronta: assista e aprove para gerar o vídeo final")
                return etapa
            avisar(etapa, 0.0, f"Iniciando: {etapa}")
            self._marcar(etapa, "executando")
            try:
                extra = getattr(self, f"_e_{etapa}")(s, lambda p, m: avisar(etapa, p, m), cancel, audio_importado) or {}
            except Exception as e:
                self._marcar(etapa, "erro", erro=str(e)[:1500])
                raise
            self._marcar(etapa, "ok", **extra)
            avisar(etapa, 1.0, f"Concluído: {etapa}")

    # ---------- etapas ----------
    def _nicho(self) -> dict:
        return nichos().get(self.perfil.nicho, {"nome": self.perfil.nicho})

    def _e_pesquisa(self, s, avisar, cancel, _):
        r = s.roteirista.pesquisar(self.estado["tema"], self.estado["idioma"], projeto=self.estado["id"])
        self.escrever("pesquisa.json", r.dados)
        return {"fontes": len(r.dados.get("fontes", [])), "custo_usd": r.custo_usd}

    def _e_roteiro(self, s, avisar, cancel, _):
        if self.estado.get("origem"):  # versão em outro idioma: adapta o roteiro original
            orig = Projeto.abrir(Path(self.estado["origem"])).ler("roteiro.json")
            rot = s.roteirista.adaptar(orig, self.estado["idioma"], self._nicho(), projeto=self.estado["id"])
            # mesmas cenas: reaproveita as mídias já escolhidas (e as licenças) da versão original
            for c_nova, c_orig in zip(rot["cenas"], orig["cenas"]):
                if c_nova["visual"].get("tipo") == "midia" and c_orig["visual"].get("arquivo"):
                    c_nova["visual"]["arquivo"] = c_orig["visual"]["arquivo"]
            lic = Projeto.abrir(Path(self.estado["origem"])).ler("licencas.json")
            if lic:
                self.escrever("licencas_origem.json", lic)
        else:
            rot = s.roteirista.escrever(self.estado["tema"], self._nicho(), self.ler("pesquisa.json"), self.estado["idioma"],
                                        self.perfil.duracao_segundos, self.perfil.fonte_midia_preferida, self.estado.get("angulo", ""),
                                        projeto=self.estado["id"])
        self.escrever("roteiro.json", rot)
        (self.pasta / "roteiro.txt").write_text(texto_narracao(rot), encoding="utf-8")
        return {"cenas": len(rot["cenas"]), "problemas": len(rot.get("_problemas", []))}

    def _e_revisao(self, s, avisar, cancel, _):
        rev = s.roteirista.revisar(self.ler("roteiro.json"), self.ler("pesquisa.json"), projeto=self.estado["id"])
        self.escrever("revisao.json", rev)
        return {"aprovado_ia": rev.get("aprovado"), "problemas": len(rev.get("problemas", []))}

    def _e_narracao(self, s, avisar, cancel, audio_importado):
        rot = self.ler("roteiro.json")
        texto = "\n\n".join(c["narracao"].strip() for c in rot["cenas"])
        destino = self.pasta / "narracao.wav"
        perfil = self.perfil
        if audio_importado:
            importar_audio(audio_importado, destino)
            return {"provedor": "arquivo importado"}
        motivo = ""
        if perfil.usar_kaggle and s.cfg["narracao"].get("provedor") == "kaggle_chatterbox":
            try:
                voz = s.vozes.obter(perfil.voz) if perfil.voz else None
                item = item_chatterbox(self.estado["id"], texto, self.estado["idioma"], voz, perfil.expressividade)
                tid = s.kaggle.enfileirar("narracao", self.estado["id"], [item], [voz.arquivo] if voz else [],
                                          unidades=len(texto.split()) / 2.6)
                avisar(0.1, f"Lote enviado ao Kaggle (tarefa {tid})")
                t = s.kaggle.executar(tid, lambda e, m: avisar(0.5, m))
                arqs = s.kaggle.arquivos_de(tid)
                if t["estado"] == "concluida" and self.estado["id"] in arqs:
                    normalizar_audio(arqs[self.estado["id"]], destino)
                    return {"provedor": "chatterbox (kaggle)", "tarefa_kaggle": tid}
                motivo = t.get("erro") or t["estado"]
            except (ErroKaggle, PermissionError) as e:
                motivo = str(e)
        # reserva: Edge TTS (a voz gratuita do MoneyPrinterTurbo)
        avisar(0.6, "Usando a voz de reserva (Edge TTS)" + (f" — motivo: {motivo[:120]}" if motivo else ""))
        _, palavras = edge_tts(texto.replace("\n\n", " "), self.estado["idioma"], destino)
        self.escrever("tempos_tts.json", palavras)
        return {"provedor": "edge_tts (reserva)", "motivo_reserva": motivo[:300]}

    def _e_alinhamento(self, s, avisar, cancel, _):
        rot = self.ler("roteiro.json")
        lc = s.cfg["legendas"]
        ws, metodo = legendas.alinhar(self.pasta / "narracao.wav", texto_narracao(rot), self.estado["idioma"],
                                      self.ler("tempos_tts.json"), lc.get("usar_whisper", True), lc.get("modelo_whisper", "small"))
        self.escrever("palavras.json", legendas.para_json(ws))
        legendas.escrever_srt(ws, self.pasta / "legendas.srt")
        return {"metodo": metodo, "palavras": len(ws)}

    def _e_midia(self, s, avisar, cancel, _):
        rot = self.ler("roteiro.json")
        pasta = self.pasta / "cenas"
        evitar = s.midia.usados_recentemente(self.perfil.id)
        palavras = [legendas.Palavra(**p) for p in self.ler("palavras.json")]
        dur_media = (palavras[-1].fim if palavras else 30) / max(1, len(rot["cenas"]))
        licencas, faltando = [], []
        for i, c in enumerate(rot["cenas"]):
            v = c["visual"]
            if v["tipo"] != "midia" or v.get("arquivo"):
                continue
            avisar(i / len(rot["cenas"]), f"Buscando mídia da cena {i + 1}")
            # imagem_ia/video_ia: geração no Kaggle ainda não implementada -> usa banco de mídia
            it = s.midia.escolher(v.get("termos_busca", []), self.estado["formato"], dur_media, evitar)
            if not it:
                faltando.append(i + 1)
                v.update({"tipo": "texto_cinetico", "linhas": [{"texto": (v.get("titulo") or c["narracao"][:40]), "cor": "texto"}],
                          "_substituida": "sem mídia encontrada"})
                continue
            arq = s.midia.baixar(it, pasta, f"cena_{i + 1:02d}_{it.provedor}_{it.id_externo}"[:80])
            v["arquivo"] = str(arq.resolve())
            v["_fonte_pedida"] = v.get("fonte")
            evitar.add((it.provedor, it.id_externo))
            s.midia.registrar_uso(it, self.estado["id"], self.perfil.id)
            licencas.append({"cena": i + 1, **it.registro()})
        self.escrever("roteiro.json", rot)
        licencas = (self.ler("licencas_origem.json") or []) + licencas
        self.escrever("licencas.json", licencas)
        return {"midias": len(licencas), "cenas_sem_midia": faltando, "erros_busca": s.midia.erros[-5:]}

    def _render(self, s, avisar, cancel, previa: bool):
        rot = self.ler("roteiro.json")
        palavras = [legendas.Palavra(**p) for p in self.ler("palavras.json")]
        narr = self.pasta / "narracao.wav"
        dur = legendas.duracao_audio(narr) if narr.exists() else (palavras[-1].fim + 0.8)
        plano = {"cenas": rot["cenas"], "estilo_legenda": self.perfil.legenda}
        cod = s.cfg["video"].get("codificador", "auto")
        cod = "h264_amf" if cod == "auto" else cod
        r = montar(plano, self.pasta, narr if narr.exists() else None, palavras, dur, self.estado["formato"],
                   Tema.de_dict(self.perfil.tema_visual), clima=rot.get("clima_musica", "tensao"), codificador=cod,
                   progresso=avisar, cancelado=cancel, previa=previa, semente=zlib.crc32(self.estado["id"].encode()) % 1000)
        return {"arquivo": Path(r["video"]).name, "duracao": round(r["duracao"], 2), "codificador": r["codificador"]}

    def _e_previa(self, s, avisar, cancel, _):
        return self._render(s, avisar, cancel, previa=True)

    def _e_final(self, s, avisar, cancel, _):
        if s.cfg["video"].get("previa_antes_de_exportar", True) and not self.estado.get("aprovado"):
            raise EtapaBloqueada("Assista à prévia (previa.mp4) e aprove o projeto antes da renderização final.")
        return self._render(s, avisar, cancel, previa=False)

    def _e_qualidade(self, s, avisar, cancel, _):
        rot = self.ler("roteiro.json")
        vs = qualidade.verificar(self.pasta / "video_final.mp4", FORMATOS[self.estado["formato"]], self.perfil.duracao_segundos,
                                 rot, self.ler("licencas.json") or [], self.estado["etapas"]["alinhamento"].get("metodo", "estimado"),
                                 self.ler("revisao.json"), self.pasta / "narracao.wav")
        self.escrever("qualidade.json", qualidade.para_json(vs))
        (self.pasta / "qualidade.md").write_text(qualidade.relatorio_md(vs), encoding="utf-8")
        res = qualidade.resumo(vs)
        if res == "erro" and not self.estado.get("aceitar_erros_qualidade"):
            raise EtapaBloqueada("O controle de qualidade encontrou erros (veja qualidade.md). Corrija ou aceite explicitamente.")
        return {"resultado": res}

    def _e_exportar(self, s, avisar, cancel, _):
        rot = self.ler("roteiro.json")
        out = self.pasta / "publicar"
        out.mkdir(exist_ok=True)
        shutil.copy2(self.pasta / "video_final.mp4", out / "video.mp4")
        if (self.pasta / "narracao.wav").exists():
            shutil.copy2(self.pasta / "narracao.wav", out / "narracao.wav")
        shutil.copy2(self.pasta / "legendas.srt", out / "legendas.srt")
        (out / "roteiro.txt").write_text(texto_narracao(rot), encoding="utf-8")
        (out / "titulo.txt").write_text(rot.get("titulo", ""), encoding="utf-8")
        avisos = rot.get("avisos", [])
        fontes = "\n".join(f"- {f.get('titulo', '')}: {f['url']}" for f in rot.get("fontes", []))
        desc = rot.get("descricao", "") + ("\n\n" + "\n".join(avisos) if avisos else "") + ("\n\nFontes:\n" + fontes if fontes else "")
        (out / "descricao.txt").write_text(desc, encoding="utf-8")
        (out / "hashtags.txt").write_text(" ".join(rot.get("hashtags", [])), encoding="utf-8")
        lic = self.ler("licencas.json") or []
        linhas = ["# Fontes e licenças", "", "## Fontes das informações", ""] + [f"- [{f.get('titulo') or f['url']}]({f['url']})" for f in rot.get("fontes", [])]
        linhas += ["", "## Materiais visuais", ""]
        for l in lic:
            linhas.append(f"- Cena {l['cena']}: {l['provedor']} #{l['id_externo']} — {l.get('autor') or 'autor não informado'} — "
                          f"{l.get('licenca')} ({l.get('licenca_url', '')}) — {l.get('pagina', '')}")
        linhas += ["- Cenas animadas em código, música e efeitos sonoros: gerados pelo próprio programa.",
                   "- Fonte tipográfica Inter: SIL Open Font License 1.1.",
                   f"- Narração: {self.estado['etapas'].get('narracao', {}).get('provedor', '')}"]
        (out / "fontes_e_licencas.md").write_text("\n".join(linhas) + "\n", encoding="utf-8")
        cenas = out / "cenas"
        cenas.mkdir(exist_ok=True)
        for c in rot["cenas"]:
            a = c["visual"].get("arquivo")
            if a and Path(a).exists():
                shutil.copy2(a, cenas / Path(a).name)
        if (self.pasta / "qualidade.md").exists():
            shutil.copy2(self.pasta / "qualidade.md", out / "qualidade.md")
        if self.estado.get("thumbnail", True):
            self.thumbnail(out / "thumbnail.jpg", rot.get("titulo", ""))
        s.historico.registrar(self.estado["tema"], rot.get("titulo", ""), self.perfil.id, self.perfil.nicho, self.estado["idioma"],
                              self.estado["id"])
        custo = s.custos.por_projeto(self.estado["id"])
        return {"pasta": str(out), "custo_usd": custo.get("usd"), "tokens": (custo.get("entrada") or 0) + (custo.get("saida") or 0)}

    def thumbnail(self, destino: Path, titulo: str):
        """Quadro do vídeo com o título por cima."""
        quadro = self.pasta / "trabalho" / "quadro_thumb.png"
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-ss", "1.2", "-i", str(self.pasta / "video_final.mp4"), "-frames:v", "1", str(quadro)],
                       check=True)
        im = Image.open(quadro).convert("RGBA")
        ctx = Contexto(im.width, im.height, Tema.de_dict(self.perfil.tema_visual))
        escuro = Image.new("RGBA", im.size, (0, 0, 0, 0))
        ImageDraw.Draw(escuro).rectangle((0, int(im.height * 0.55), im.width, im.height), fill=(0, 0, 0, 150))
        im.alpha_composite(escuro)
        from .cenas.base import colar
        y = im.height * 0.62
        for li in ctx.texto_quebrado(titulo.upper(), "black", 95, ctx.tema.c("destaque"), im.width * 0.88)[:4]:
            colar(im, li, im.width / 2, y + li.height / 2)
            y += li.height * 1.15
        im.convert("RGB").save(destino, quality=92)

    # ---------- versões em outros idiomas ----------
    def nova_versao_idioma(self, s: Servicos, idioma: str) -> "Projeto":
        p = Projeto.novo(s, self.perfil, self.estado["tema"], idioma, self.estado["formato"], self.estado.get("angulo", ""),
                         origem=str(self.pasta))
        # a pesquisa é reaproveitada; mídias são reaproveitadas após a adaptação (mesmas cenas)
        if (self.pasta / "pesquisa.json").exists():
            shutil.copy2(self.pasta / "pesquisa.json", p.pasta / "pesquisa.json")
            p._marcar("pesquisa", "ok", reaproveitada=True)
        return p
