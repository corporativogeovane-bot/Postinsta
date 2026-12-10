"""Busca de mídia: Pexels, Pixabay e biblioteca local, com registro de licença
e controle de repetição."""
from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path

import requests

from .banco import Banco
from .cenas.fonte_midia import EXT_IMAGEM, EXT_VIDEO
from .config import Config, mascarar
from .legendas import normalizar

LICENCAS = {
    "pexels": ("Licença Pexels (uso comercial gratuito, sem atribuição obrigatória)", "https://www.pexels.com/license/"),
    "pixabay": ("Licença de Conteúdo Pixabay (uso comercial gratuito)", "https://pixabay.com/service/license-summary/"),
}


@dataclass
class ItemMidia:
    provedor: str
    id_externo: str
    tipo: str  # video | imagem
    url_arquivo: str
    pagina: str = ""
    autor: str = ""
    autor_url: str = ""
    largura: int = 0
    altura: int = 0
    duracao: float = 0.0
    licenca: str = ""
    licenca_url: str = ""
    termo: str = ""
    arquivo_local: str = ""
    extra: dict = field(default_factory=dict)

    def registro(self) -> dict:
        d = asdict(self)
        d.pop("url_arquivo", None)
        return d


def _orientacao(formato: str) -> str:
    return {"9:16": "portrait", "16:9": "landscape", "1:1": "square"}.get(formato, "portrait")


def _ajuste(w: int, h: int, formato: str) -> float:
    """Quanto o arquivo combina com o formato (1 = perfeito)."""
    alvo = {"9:16": 9 / 16, "16:9": 16 / 9, "1:1": 1.0}[formato]
    if not w or not h:
        return 0.3
    r = w / h
    return min(r, alvo) / max(r, alvo)


class Pexels:
    nome = "pexels"

    def __init__(self, chave: str, sessao=None):
        self.chave = chave
        self.s = sessao or requests.Session()

    def buscar(self, termo: str, formato: str, tipo: str = "video", n: int = 12) -> list[ItemMidia]:
        url = "https://api.pexels.com/videos/search" if tipo == "video" else "https://api.pexels.com/v1/search"
        r = self.s.get(url, params={"query": termo, "orientation": _orientacao(formato), "per_page": n},
                       headers={"Authorization": self.chave}, timeout=30)
        r.raise_for_status()
        dados = r.json()
        lic, lic_url = LICENCAS["pexels"]
        res = []
        if tipo == "video":
            for v in dados.get("videos", []):
                arquivos = [f for f in v.get("video_files", []) if f.get("file_type") == "video/mp4" and f.get("width")]
                if not arquivos:
                    continue
                # o menor arquivo que ainda cobre 1080 no lado menor (economiza banda e memória)
                arquivos.sort(key=lambda f: (min(f["width"], f["height"]) < 1080, f["width"] * f["height"]))
                f = arquivos[0]
                u = v.get("user") or {}
                res.append(ItemMidia("pexels", str(v["id"]), "video", f["link"], v.get("url", ""), u.get("name", ""), u.get("url", ""),
                                     f["width"], f["height"], float(v.get("duration", 0)), lic, lic_url, termo))
        else:
            for p in dados.get("photos", []):
                res.append(ItemMidia("pexels", str(p["id"]), "imagem", p["src"].get("large2x") or p["src"]["original"], p.get("url", ""),
                                     p.get("photographer", ""), p.get("photographer_url", ""), p.get("width", 0), p.get("height", 0),
                                     0, lic, lic_url, termo))
        return res


class Pixabay:
    nome = "pixabay"

    def __init__(self, chave: str, sessao=None):
        self.chave = chave
        self.s = sessao or requests.Session()

    def buscar(self, termo: str, formato: str, tipo: str = "video", n: int = 12) -> list[ItemMidia]:
        url = "https://pixabay.com/api/videos/" if tipo == "video" else "https://pixabay.com/api/"
        params = {"key": self.chave, "q": termo[:100], "per_page": max(3, n), "safesearch": "true"}
        if tipo != "video":
            params.update({"image_type": "photo", "orientation": "vertical" if formato == "9:16" else "horizontal" if formato == "16:9" else "all"})
        r = self.s.get(url, params=params, timeout=30)
        r.raise_for_status()
        lic, lic_url = LICENCAS["pixabay"]
        res = []
        for h in r.json().get("hits", []):
            if tipo == "video":
                vs = h.get("videos", {})
                opc = [vs[k] for k in ("large", "medium", "small") if vs.get(k, {}).get("url")]
                if not opc:
                    continue
                f = next((o for o in opc if min(o["width"], o["height"]) >= 1080), opc[0])
                res.append(ItemMidia("pixabay", str(h["id"]), "video", f["url"], h.get("pageURL", ""), h.get("user", ""),
                                     f"https://pixabay.com/users/{h.get('user', '')}-{h.get('user_id', '')}/", f["width"], f["height"],
                                     float(h.get("duration", 0)), lic, lic_url, termo))
            else:
                res.append(ItemMidia("pixabay", str(h["id"]), "imagem", h.get("largeImageURL") or h.get("webformatURL"), h.get("pageURL", ""),
                                     h.get("user", ""), "", h.get("imageWidth", 0), h.get("imageHeight", 0), 0, lic, lic_url, termo))
        return res


class BibliotecaLocal:
    """Pasta de mídias suas. Cada arquivo pode ter um `<arquivo>.licenca.json` ao lado:
    {"origem": "...", "licenca": "...", "autor": "...", "tags": ["..."]}. Sem esse arquivo,
    a licença fica como 'não registrada' e o controle de qualidade avisa."""

    nome = "local"

    def __init__(self, pasta: Path):
        self.pasta = Path(pasta)
        self.pasta.mkdir(parents=True, exist_ok=True)

    def _info(self, arq: Path) -> dict:
        lic = arq.with_name(arq.name + ".licenca.json")
        return json.loads(lic.read_text(encoding="utf-8")) if lic.exists() else {}

    def buscar(self, termo: str, formato: str, tipo: str = "video", n: int = 12) -> list[ItemMidia]:
        palavras = {normalizar(p) for p in termo.split() if len(p) > 2}
        res = []
        for arq in self.pasta.rglob("*"):
            ext = arq.suffix.lower()
            if ext not in EXT_VIDEO | EXT_IMAGEM:
                continue
            info = self._info(arq)
            alvo = {normalizar(p) for p in re.split(r"[\W_]+", arq.stem + " " + " ".join(info.get("tags", []))) if p}
            pontos = len(palavras & alvo)
            if pontos:
                res.append((pontos, ItemMidia("local", str(arq.relative_to(self.pasta)), "video" if ext in EXT_VIDEO else "imagem",
                                              str(arq), info.get("origem", "arquivo local"), info.get("autor", ""), "", 0, 0, 0,
                                              info.get("licenca", "não registrada"), info.get("licenca_url", ""), termo, str(arq))))
        res.sort(key=lambda x: -x[0])
        return [i for _, i in res[:n]]


class BuscadorMidia:
    def __init__(self, cfg: Config, banco: Banco, sessao=None):
        self.cfg = cfg
        self.banco = banco
        self.fontes = []
        provs = cfg["midia"].get("provedores", ["pexels", "pixabay", "local"])
        for p in provs:
            if p == "pexels" and cfg.tem("pexels"):
                self.fontes.append(Pexels(cfg.credencial("pexels"), sessao))
            elif p == "pixabay" and cfg.tem("pixabay"):
                self.fontes.append(Pixabay(cfg.credencial("pixabay"), sessao))
            elif p == "local":
                self.fontes.append(BibliotecaLocal(cfg.raiz / cfg["midia"].get("pasta_local", "biblioteca")))
        self.sessao = sessao or requests.Session()
        self.erros: list[str] = []

    def usados_recentemente(self, perfil: str = "") -> set[tuple[str, str]]:
        dias = int(self.cfg["midia"].get("evitar_repetir_dias", 30))
        r = self.banco.consultar("SELECT provedor, id_externo FROM midias_usadas WHERE quando >= datetime('now', ?)"
                                 + (" AND perfil=?" if perfil else ""), (f"-{dias} days", perfil) if perfil else (f"-{dias} days",))
        return {(x["provedor"], x["id_externo"]) for x in r}

    def escolher(self, termos: list[str], formato: str, duracao_min: float, evitar: set[tuple[str, str]],
                 tipo_preferido: str = "video") -> ItemMidia | None:
        """Melhor candidato entre todos os provedores para os termos, sem repetir."""
        candidatos = []
        for termo in termos:
            for f in self.fontes:
                for tipo in (tipo_preferido, "imagem" if tipo_preferido == "video" else "video"):
                    try:
                        itens = f.buscar(termo, formato, tipo)
                    except Exception as e:
                        self.erros.append(mascarar(f"{f.nome}: {e}", getattr(f, "chave", None)))
                        continue
                    for pos, it in enumerate(itens):
                        if (it.provedor, it.id_externo) in evitar:
                            continue
                        nota = 1.0 / (1 + pos * 0.15) * _ajuste(it.largura, it.altura, formato)
                        nota *= 1.0 if it.tipo == tipo_preferido else 0.7
                        if it.tipo == "video" and it.duracao and it.duracao < duracao_min:
                            nota *= 0.6
                        if min(it.largura, it.altura) and min(it.largura, it.altura) < 720:
                            nota *= 0.5
                        candidatos.append((nota, it))
                    if itens:
                        break  # achou no tipo preferido; não precisa do alternativo
            if len(candidatos) >= 6:
                break
        if not candidatos:
            return None
        return max(candidatos, key=lambda x: x[0])[1]

    def baixar(self, item: ItemMidia, pasta: Path, nome: str) -> Path:
        pasta.mkdir(parents=True, exist_ok=True)
        if item.provedor == "local":
            item.arquivo_local = item.url_arquivo
            return Path(item.url_arquivo)
        ext = ".mp4" if item.tipo == "video" else (Path(item.url_arquivo.split("?")[0]).suffix or ".jpg")
        destino = pasta / f"{nome}{ext}"
        with self.sessao.get(item.url_arquivo, stream=True, timeout=120) as r:
            r.raise_for_status()
            with open(destino, "wb") as f:
                for bloco in r.iter_content(1 << 16):
                    f.write(bloco)
        item.arquivo_local = str(destino)
        return destino

    def registrar_uso(self, item: ItemMidia, projeto: str, perfil: str = ""):
        self.banco.executar("INSERT INTO midias_usadas(provedor, id_externo, arquivo, projeto, perfil) VALUES (?,?,?,?,?)",
                            (item.provedor, item.id_externo, item.arquivo_local, projeto, perfil))
