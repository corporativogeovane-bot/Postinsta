"""Configurações e credenciais.

- Configurações comuns ficam em `config.toml` (pode versionar; não tem segredos).
- Chaves de API NUNCA ficam no config.toml. Ordem de busca:
  1. variável de ambiente (ex.: OPENAI_API_KEY);
  2. Gerenciador de Credenciais do Windows (biblioteca keyring), serviço "estudio-ia";
  3. arquivo `.env` na pasta do programa (fora do Git).
"""
from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
SERVICO_KEYRING = "estudio-ia"

# nome interno -> variável de ambiente
CREDENCIAIS = {
    "openai": "OPENAI_API_KEY",
    "pexels": "PEXELS_API_KEY",
    "pixabay": "PIXABAY_API_KEY",
    "youtube": "YOUTUBE_API_KEY",
    "kaggle_usuario": "KAGGLE_USERNAME",
    "kaggle_chave": "KAGGLE_KEY",
    "kaggle_token": "KAGGLE_API_TOKEN",
}

PADRAO = {
    "geral": {"pasta_projetos": "projetos", "pasta_dados": "dados_locais", "idioma_interface": "pt-BR"},
    "openai": {
        "modelo": "gpt-5.4-mini",
        "modelo_pesquisa": "gpt-5.4-mini",
        "base_url": "",
        "pesquisa_na_web": True,
        "esforco_raciocinio": "low",
        "tentativas": 3,
        # Preço em dólares por 1 milhão de tokens. Confira na página de preços da OpenAI
        # e preencha; enquanto estiver 0, o programa conta os tokens mas não estima o custo.
        "precos": {"gpt-5.4-mini": {"entrada": 0.0, "entrada_cache": 0.0, "saida": 0.0}},
    },
    "limites": {"gasto_diario_usd": 2.0, "tokens_diarios": 2_000_000},
    "video": {"formato": "9:16", "fps": 30, "codificador": "auto", "previa_antes_de_exportar": True},
    "legendas": {"usar_whisper": True, "modelo_whisper": "small"},
    "kaggle": {
        "usuario": "",
        "notebook_chatterbox": "",
        "dataset_entrada": "",
        "acelerador": "NvidiaTeslaT4",
        "reserva_cota_horas": 2.0,
        "intervalo_consulta_s": 30,
        "tempo_maximo_min": 120,
    },
    "narracao": {"provedor": "kaggle_chatterbox", "reserva": "edge_tts", "voz_reserva": "pt-BR-AntonioNeural"},
    "midia": {"provedores": ["pexels", "pixabay", "local"], "pasta_local": "biblioteca", "evitar_repetir_dias": 30},
}


def _mesclar(base: dict, extra: dict) -> dict:
    res = dict(base)
    for k, v in extra.items():
        res[k] = _mesclar(res[k], v) if isinstance(v, dict) and isinstance(res.get(k), dict) else v
    return res


def _ler_env(arq: Path) -> dict[str, str]:
    res = {}
    if arq.exists():
        for linha in arq.read_text(encoding="utf-8").splitlines():
            linha = linha.strip()
            if linha and not linha.startswith("#") and "=" in linha:
                k, v = linha.split("=", 1)
                res[k.strip()] = v.strip().strip('"').strip("'")
    return res


@dataclass
class Config:
    dados: dict = field(default_factory=lambda: dict(PADRAO))
    raiz: Path = RAIZ

    @classmethod
    def carregar(cls, raiz: Path | None = None) -> "Config":
        raiz = Path(raiz or RAIZ)
        dados = dict(PADRAO)
        arq = raiz / "config.toml"
        if arq.exists():
            with open(arq, "rb") as f:
                dados = _mesclar(dados, tomllib.load(f))
        return cls(dados, raiz)

    def __getitem__(self, secao: str) -> dict:
        return self.dados.get(secao, {})

    def caminho(self, chave: str) -> Path:
        p = Path(self.dados["geral"][chave])
        p = p if p.is_absolute() else self.raiz / p
        p.mkdir(parents=True, exist_ok=True)
        return p

    # ---------- credenciais ----------
    def credencial(self, nome: str) -> str | None:
        var = CREDENCIAIS[nome]
        if os.environ.get(var):
            return os.environ[var]
        try:
            import keyring

            v = keyring.get_password(SERVICO_KEYRING, nome)
            if v:
                return v
        except Exception:
            pass
        return _ler_env(self.raiz / ".env").get(var) or None

    def tem(self, nome: str) -> bool:
        return bool(self.credencial(nome))

    @staticmethod
    def salvar_credencial(nome: str, valor: str) -> None:
        """Guarda no Gerenciador de Credenciais do Windows (ou chaveiro do sistema)."""
        import keyring

        if nome not in CREDENCIAIS:
            raise KeyError(nome)
        keyring.set_password(SERVICO_KEYRING, nome, valor)

    def estado_credenciais(self) -> dict[str, bool]:
        """Só diz se existe; nunca devolve o valor."""
        return {n: self.tem(n) for n in CREDENCIAIS}


def mascarar(texto: str, *segredos: str | None) -> str:
    """Remove chaves de mensagens de erro e registros."""
    for s in segredos:
        if s and len(s) > 6:
            texto = texto.replace(s, s[:3] + "…" + s[-2:])
    return texto
