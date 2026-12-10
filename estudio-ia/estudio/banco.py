"""Banco local (SQLite): custos de API, histórico de assuntos, mídias usadas e fila do Kaggle."""
from __future__ import annotations

import sqlite3
import threading
from contextlib import contextmanager
from pathlib import Path

ESQUEMA = """
CREATE TABLE IF NOT EXISTS custos (
    id INTEGER PRIMARY KEY, quando TEXT DEFAULT (datetime('now','localtime')),
    servico TEXT, modelo TEXT, etapa TEXT, projeto TEXT,
    tokens_entrada INTEGER DEFAULT 0, tokens_cache INTEGER DEFAULT 0, tokens_saida INTEGER DEFAULT 0,
    custo_usd REAL, buscas_web INTEGER DEFAULT 0
);
CREATE TABLE IF NOT EXISTS assuntos (
    id INTEGER PRIMARY KEY, quando TEXT DEFAULT (datetime('now','localtime')),
    perfil TEXT, nicho TEXT, idioma TEXT, tema TEXT, titulo TEXT, chave TEXT, projeto TEXT, status TEXT DEFAULT 'produzido'
);
CREATE TABLE IF NOT EXISTS midias_usadas (
    id INTEGER PRIMARY KEY, quando TEXT DEFAULT (datetime('now','localtime')),
    provedor TEXT, id_externo TEXT, arquivo TEXT, projeto TEXT, perfil TEXT
);
CREATE INDEX IF NOT EXISTS i_midias ON midias_usadas(provedor, id_externo);
CREATE TABLE IF NOT EXISTS tarefas_kaggle (
    id INTEGER PRIMARY KEY, criada TEXT DEFAULT (datetime('now','localtime')), atualizada TEXT,
    tipo TEXT, projeto TEXT, estado TEXT DEFAULT 'na_fila', tentativas INTEGER DEFAULT 0,
    versao_notebook TEXT, entrada TEXT, saida TEXT, erro TEXT, segundos_gpu REAL DEFAULT 0
);
"""


class Banco:
    _trava = threading.Lock()

    def __init__(self, arquivo: Path):
        self.arquivo = Path(arquivo)
        self.arquivo.parent.mkdir(parents=True, exist_ok=True)
        with self.conexao() as c:
            c.executescript(ESQUEMA)

    @contextmanager
    def conexao(self):
        with self._trava:
            c = sqlite3.connect(self.arquivo, timeout=30)
            c.row_factory = sqlite3.Row
            try:
                yield c
                c.commit()
            finally:
                c.close()

    def executar(self, sql: str, params=()) -> int:
        with self.conexao() as c:
            return c.execute(sql, params).lastrowid

    def consultar(self, sql: str, params=()) -> list[dict]:
        with self.conexao() as c:
            return [dict(r) for r in c.execute(sql, params).fetchall()]
