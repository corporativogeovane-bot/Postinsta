"""Perfis de canal, nichos e estilos: arquivos YAML editáveis, sem mexer no código."""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import yaml

DADOS = Path(__file__).resolve().parent / "dados"

IDIOMAS = {
    "pt-BR": "português do Brasil", "en": "inglês (EUA)", "es": "espanhol (América Latina)",
    "fr": "francês", "de": "alemão", "it": "italiano",
}


def _ler(arq: Path) -> dict:
    return yaml.safe_load(arq.read_text(encoding="utf-8")) or {}


def nichos(pasta_extra: Path | None = None) -> dict[str, dict]:
    res = {}
    for pasta in [DADOS / "nichos"] + ([pasta_extra] if pasta_extra else []):
        if pasta and pasta.exists():
            for a in sorted(pasta.glob("*.yaml")):
                res[a.stem] = _ler(a)
    return res


def estilos() -> dict[str, str]:
    return _ler(DADOS / "estilos.yaml")


@dataclass
class Perfil:
    id: str
    nome_canal: str
    nicho: str
    idioma: str = "pt-BR"
    voz: str = ""
    expressividade: float = 0.5
    duracao_segundos: int = 40
    videos_por_dia: int = 1
    formatos: list[str] = field(default_factory=lambda: ["9:16"])
    fonte_midia_preferida: str = "hibrido"
    gasto_maximo_diario_usd: float = 1.0
    usar_kaggle: bool = True
    tema_visual: dict = field(default_factory=dict)
    legenda: dict = field(default_factory=dict)

    @classmethod
    def de_arquivo(cls, arq: Path) -> "Perfil":
        d = _ler(arq)
        campos = {k: v for k, v in d.items() if k in cls.__dataclass_fields__}
        return cls(id=arq.stem, **campos)

    def salvar(self, pasta: Path) -> Path:
        pasta.mkdir(parents=True, exist_ok=True)
        d = {k: getattr(self, k) for k in self.__dataclass_fields__ if k != "id"}
        arq = pasta / f"{self.id}.yaml"
        arq.write_text(yaml.safe_dump(d, allow_unicode=True, sort_keys=False), encoding="utf-8")
        return arq


def perfis(pasta: Path | None = None) -> dict[str, Perfil]:
    res = {}
    for p in [DADOS / "perfis"] + ([pasta] if pasta else []):
        if p and p.exists():
            for a in sorted(p.glob("*.yaml")):
                res[a.stem] = Perfil.de_arquivo(a)
    return res
