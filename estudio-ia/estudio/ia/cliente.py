"""Cliente OpenAI (Responses API) com saída em JSON validado, pesquisa na web
opcional, novas tentativas e registro de tokens e custos."""
from __future__ import annotations

import json
import time
from dataclasses import dataclass, field

from ..config import Config, mascarar
from ..custos import Custos, Uso


class ErroIA(RuntimeError):
    pass


@dataclass
class RespostaIA:
    dados: dict
    fontes: list[dict] = field(default_factory=list)  # [{titulo, url}] citadas pela pesquisa na web
    uso: Uso = field(default_factory=Uso)
    custo_usd: float | None = None
    modelo: str = ""


class ClienteIA:
    def __init__(self, cfg: Config, custos: Custos, cliente=None):
        self.cfg = cfg
        self.custos = custos
        self._cliente = cliente  # permite injetar um cliente de teste

    @property
    def cliente(self):
        if self._cliente is None:
            chave = self.cfg.credencial("openai")
            if not chave:
                raise ErroIA("Chave da OpenAI não configurada. Abra Configurações de APIs e informe OPENAI_API_KEY.")
            from openai import OpenAI

            kw = {"api_key": chave, "max_retries": 0, "timeout": 180}
            if self.cfg["openai"].get("base_url"):
                kw["base_url"] = self.cfg["openai"]["base_url"]
            self._cliente = OpenAI(**kw)
        return self._cliente

    def json(self, etapa: str, instrucoes: str, pedido: str, esquema: dict, nome_esquema: str,
             pesquisa_web: bool = False, modelo: str | None = None, projeto: str = "") -> RespostaIA:
        """Pede uma resposta que obedece ao `esquema` (JSON Schema estrito)."""
        self.custos.verificar_limite()
        oc = self.cfg["openai"]
        modelo = modelo or (oc.get("modelo_pesquisa") if pesquisa_web else oc.get("modelo")) or "gpt-5.4-mini"
        args = {
            "model": modelo,
            "instructions": instrucoes,
            "input": pedido,
            "text": {"format": {"type": "json_schema", "name": nome_esquema, "schema": esquema, "strict": True}},
        }
        if oc.get("esforco_raciocinio"):
            args["reasoning"] = {"effort": oc["esforco_raciocinio"]}
        if pesquisa_web and oc.get("pesquisa_na_web", True):
            args["tools"] = [{"type": "web_search"}]
        ultimo_erro = None
        for tentativa in range(int(oc.get("tentativas", 3))):
            try:
                r = self.cliente.responses.create(**args)
            except Exception as e:  # rede, limite de taxa, etc.
                ultimo_erro = e
                nome = type(e).__name__
                if nome in ("AuthenticationError", "PermissionDeniedError", "NotFoundError", "BadRequestError"):
                    break
                time.sleep(2 * (tentativa + 1))
                continue
            uso = _uso(r)
            custo = self.custos.registrar("openai", modelo, etapa, uso, projeto)
            texto = getattr(r, "output_text", "") or ""
            try:
                dados = json.loads(texto)
            except json.JSONDecodeError as e:
                ultimo_erro = e
                continue
            return RespostaIA(dados, _fontes(r), uso, custo, modelo)
        msg = mascarar(str(ultimo_erro), self.cfg.credencial("openai"))
        raise ErroIA(f"Falha na etapa '{etapa}' com o modelo {modelo}: {msg}")


def _uso(r) -> Uso:
    u = getattr(r, "usage", None)
    if not u:
        return Uso()
    det = getattr(u, "input_tokens_details", None)
    buscas = sum(1 for item in (getattr(r, "output", None) or []) if getattr(item, "type", "") == "web_search_call")
    return Uso(int(getattr(u, "input_tokens", 0) or 0), int(getattr(det, "cached_tokens", 0) or 0) if det else 0,
               int(getattr(u, "output_tokens", 0) or 0), buscas)


def _fontes(r) -> list[dict]:
    vistas, res = set(), []
    for item in getattr(r, "output", None) or []:
        for c in getattr(item, "content", None) or []:
            for a in getattr(c, "annotations", None) or []:
                if getattr(a, "type", "") == "url_citation" and a.url not in vistas:
                    vistas.add(a.url)
                    res.append({"titulo": getattr(a, "title", "") or "", "url": a.url})
    return res
