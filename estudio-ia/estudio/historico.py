"""Histórico de assuntos produzidos, para não repetir conteúdo."""
from __future__ import annotations

import difflib
import re
import unicodedata

from .banco import Banco

PALAVRAS_VAZIAS = set("""a o as os um uma uns umas de do da dos das em no na nos nas por para com sem que e ou se
the of and to in on for with is are why how what quem como por que qual quais seu sua seus suas voce você isso
esse essa este esta mais menos muito muita sobre entre ao aos à às""".split())


def chave_assunto(texto: str) -> str:
    t = unicodedata.normalize("NFKD", texto.lower())
    t = "".join(c for c in t if not unicodedata.combining(c))
    palavras = [p for p in re.findall(r"[a-z0-9]+", t) if p not in PALAVRAS_VAZIAS and len(p) > 2]
    return " ".join(sorted(set(palavras)))


def similaridade(a: str, b: str) -> float:
    ka, kb = set(chave_assunto(a).split()), set(chave_assunto(b).split())
    if not ka or not kb:
        return 0.0
    jaccard = len(ka & kb) / len(ka | kb)
    # um tema curto totalmente contido em outro também é repetição ("guepardo velocidade" x "a velocidade do guepardo na savana")
    contido = len(ka & kb) / min(len(ka), len(kb)) if min(len(ka), len(kb)) >= 2 else 0.0
    jaccard = max(jaccard, contido * 0.85)
    seq = difflib.SequenceMatcher(None, chave_assunto(a), chave_assunto(b)).ratio()
    return max(jaccard, seq * 0.9)


class Historico:
    def __init__(self, banco: Banco):
        self.banco = banco

    def registrar(self, tema: str, titulo: str = "", perfil: str = "", nicho: str = "", idioma: str = "", projeto: str = "",
                  status: str = "produzido") -> int:
        return self.banco.executar(
            "INSERT INTO assuntos(perfil, nicho, idioma, tema, titulo, chave, projeto, status) VALUES (?,?,?,?,?,?,?,?)",
            (perfil, nicho, idioma, tema, titulo, chave_assunto(tema + " " + titulo), projeto, status))

    def recentes(self, perfil: str = "", nicho: str = "", limite: int = 60) -> list[dict]:
        sql = "SELECT * FROM assuntos WHERE 1=1"
        p: list = []
        if perfil:
            sql += " AND perfil=?"
            p.append(perfil)
        if nicho:
            sql += " AND nicho=?"
            p.append(nicho)
        sql += " ORDER BY id DESC LIMIT ?"
        p.append(limite)
        return self.banco.consultar(sql, p)

    def parecidos(self, tema: str, perfil: str = "", nicho: str = "", limiar: float = 0.6) -> list[tuple[float, dict]]:
        res = []
        for r in self.recentes(perfil, nicho, 500):
            s = max(similaridade(tema, r["tema"] or ""), similaridade(tema, r["titulo"] or ""))
            if s >= limiar:
                res.append((round(s, 2), r))
        return sorted(res, key=lambda x: -x[0])

    def repetido(self, tema: str, perfil: str = "", nicho: str = "", limiar: float = 0.6) -> bool:
        return bool(self.parecidos(tema, perfil, nicho, limiar))
