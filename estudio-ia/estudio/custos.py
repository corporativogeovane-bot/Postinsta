"""Controle de tokens e custos das APIs, com limite diário."""
from __future__ import annotations

from dataclasses import dataclass

from .banco import Banco


class LimiteDeGastoAtingido(RuntimeError):
    pass


@dataclass
class Uso:
    tokens_entrada: int = 0
    tokens_cache: int = 0
    tokens_saida: int = 0
    buscas_web: int = 0


class Custos:
    def __init__(self, banco: Banco, precos: dict, limite_usd: float | None = None, limite_tokens: int | None = None):
        self.banco = banco
        self.precos = precos or {}
        self.limite_usd = limite_usd
        self.limite_tokens = limite_tokens

    def preco_conhecido(self, modelo: str) -> bool:
        p = self.precos.get(modelo) or {}
        return bool(p.get("entrada") or p.get("saida"))

    def calcular(self, modelo: str, uso: Uso) -> float | None:
        p = self.precos.get(modelo)
        if not p or not self.preco_conhecido(modelo):
            return None
        sem_cache = max(0, uso.tokens_entrada - uso.tokens_cache)
        custo = (sem_cache * p.get("entrada", 0) + uso.tokens_cache * p.get("entrada_cache", p.get("entrada", 0))
                 + uso.tokens_saida * p.get("saida", 0)) / 1e6
        custo += uso.buscas_web * p.get("busca_web", 0)
        return round(custo, 6)

    def registrar(self, servico: str, modelo: str, etapa: str, uso: Uso, projeto: str = "") -> float | None:
        custo = self.calcular(modelo, uso)
        self.banco.executar(
            "INSERT INTO custos(servico, modelo, etapa, projeto, tokens_entrada, tokens_cache, tokens_saida, custo_usd, buscas_web)"
            " VALUES (?,?,?,?,?,?,?,?,?)",
            (servico, modelo, etapa, projeto, uso.tokens_entrada, uso.tokens_cache, uso.tokens_saida, custo, uso.buscas_web))
        return custo

    def hoje(self) -> dict:
        r = self.banco.consultar(
            "SELECT COALESCE(SUM(custo_usd),0) usd, COALESCE(SUM(tokens_entrada+tokens_saida),0) tokens, COUNT(*) chamadas"
            " FROM custos WHERE date(quando)=date('now','localtime')")[0]
        return r

    def verificar_limite(self):
        h = self.hoje()
        if self.limite_usd and h["usd"] >= self.limite_usd:
            raise LimiteDeGastoAtingido(f"Limite diário de US$ {self.limite_usd:.2f} atingido (gasto hoje: US$ {h['usd']:.4f}).")
        if self.limite_tokens and h["tokens"] >= self.limite_tokens:
            raise LimiteDeGastoAtingido(f"Limite diário de {self.limite_tokens:,} tokens atingido.")

    def resumo(self, dias: int = 30) -> list[dict]:
        return self.banco.consultar(
            "SELECT date(quando) dia, servico, modelo, SUM(tokens_entrada) entrada, SUM(tokens_saida) saida,"
            " SUM(custo_usd) usd, COUNT(*) chamadas FROM custos WHERE quando >= datetime('now', ?)"
            " GROUP BY dia, servico, modelo ORDER BY dia DESC", (f"-{dias} days",))

    def por_projeto(self, projeto: str) -> dict:
        return self.banco.consultar(
            "SELECT COALESCE(SUM(tokens_entrada),0) entrada, COALESCE(SUM(tokens_saida),0) saida, SUM(custo_usd) usd"
            " FROM custos WHERE projeto=?", (projeto,))[0]
