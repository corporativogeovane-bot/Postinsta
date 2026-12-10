"""Roteirista, custos e histórico com um cliente OpenAI falso (sem rede)."""
import json
import types

import jsonschema
import pytest

from estudio.banco import Banco
from estudio.config import Config
from estudio.custos import Custos, LimiteDeGastoAtingido, Uso
from estudio.historico import Historico, similaridade
from estudio.ia import esquemas
from estudio.ia.cliente import ClienteIA, ErroIA
from estudio.ia.roteiro import Roteirista, texto_narracao, validar
from estudio.perfis import nichos

ROTEIRO_OK = {
    "tema": "Juros compostos", "angulo": "R$ 100 por mês", "titulo": "R$ 100 por mês por 30 anos",
    "descricao": "Simulação.", "hashtags": ["#juros", "#dinheiro", "#investimentos"], "clima_musica": "tensao",
    "cenas": [
        {"narracao": "Cem reais por mês durante trinta anos.", "objetivo": "gancho",
         "visual": {"tipo": "texto_cinetico", "linhas": [{"texto": "R$ 100/mês", "cor": "texto", "gatilho": "Cem", "tremer": False},
                                                          {"texto": "30 anos", "cor": "destaque", "gatilho": "quarenta", "tremer": True}]}},
        {"narracao": "Em trinta anos vira trezentos mil.", "objetivo": "dado",
         "visual": {"tipo": "grafico_linha", "titulo": "Saldo", "prefixo": "R$ ", "pontos": [0, 10, 300], "linha_base": None,
                    "rotulos_x": [{"indice": 2, "texto": "30 anos"}],
                    "marcadores": [{"indice": 9, "rotulo": "R$ 300 mil", "gatilho": "trezentos mil"}]}},
        {"narracao": "Veja a cidade.", "objetivo": "fechamento",
         "visual": {"tipo": "midia", "fonte": "banco", "termos_busca": ["city skyline night"], "prompt_imagem": "city",
                    "movimento": "zoom_in", "titulo": None}},
    ],
    "fontes": [{"titulo": "BCB", "url": "https://www.bcb.gov.br"}], "avisos": ["Não é recomendação de investimento"],
    "pontos_a_verificar": [],
}


class Falso:
    """Imita client.responses.create devolvendo respostas pré-definidas."""

    def __init__(self, respostas):
        self.respostas = list(respostas)
        self.chamadas = []
        self.responses = types.SimpleNamespace(create=self._create)

    def _create(self, **kw):
        self.chamadas.append(kw)
        dados = self.respostas.pop(0)
        if isinstance(dados, Exception):
            raise dados
        ann = types.SimpleNamespace(type="url_citation", url="https://exemplo.org/a", title="A")
        out = [types.SimpleNamespace(type="web_search_call"),
               types.SimpleNamespace(type="message", content=[types.SimpleNamespace(annotations=[ann])])]
        usage = types.SimpleNamespace(input_tokens=1000, output_tokens=500, input_tokens_details=types.SimpleNamespace(cached_tokens=200))
        return types.SimpleNamespace(output_text=json.dumps(dados), usage=usage, output=out)


@pytest.fixture
def ambiente(tmp_path):
    cfg = Config.carregar(tmp_path)
    cfg.dados["openai"]["precos"] = {"gpt-5.4-mini": {"entrada": 1.0, "entrada_cache": 0.1, "saida": 4.0}}
    banco = Banco(tmp_path / "x.db")
    custos = Custos(banco, cfg["openai"]["precos"], limite_usd=1.0)
    return cfg, banco, custos


def test_esquemas_sao_json_schema_validos_e_aceitam_exemplo():
    for s in (esquemas.ROTEIRO, esquemas.TEMAS, esquemas.PESQUISA, esquemas.REVISAO):
        jsonschema.Draft202012Validator.check_schema(s)
    jsonschema.validate(ROTEIRO_OK, esquemas.ROTEIRO)


def test_esquema_estrito_todo_objeto_fechado():
    def checar(s):
        if isinstance(s, dict):
            if s.get("type") == "object" or (isinstance(s.get("type"), list) and "object" in s["type"]):
                assert s["additionalProperties"] is False
                assert set(s["required"]) == set(s["properties"])
            for v in s.values():
                checar(v)
        elif isinstance(s, list):
            for v in s:
                checar(v)
    checar(esquemas.ROTEIRO)
    checar(esquemas.TEMAS)


def test_roteiro_com_cliente_falso_registra_custo_e_valida(ambiente):
    cfg, banco, custos = ambiente
    falso = Falso([ROTEIRO_OK])
    rot = Roteirista(ClienteIA(cfg, custos, falso)).escrever("Juros compostos", nichos()["noticias_financeiras"], {"fatos": []},
                                                          duracao_s=8, fonte_preferida="codigo")
    pedido = falso.chamadas[0]
    assert pedido["text"]["format"]["strict"] is True and pedido["model"] == "gpt-5.4-mini"
    assert "tools" not in pedido  # roteiro não usa pesquisa na web
    assert rot["_meta"]["custo_usd"] == pytest.approx((800 * 1.0 + 200 * 0.1 + 500 * 4.0) / 1e6)
    # gatilho inexistente é removido e reportado; marcador fora do gráfico é ajustado
    assert "gatilho" not in rot["cenas"][0]["visual"]["linhas"][1]
    assert any("quarenta" in p for p in rot["_problemas"])
    assert rot["cenas"][1]["visual"]["marcadores"][0]["indice"] == 2
    assert "linha_base" not in rot["cenas"][1]["visual"]  # null removido
    assert rot["cenas"][1]["visual"]["rotulos_x"] == {"2": "30 anos"}
    assert texto_narracao(rot).startswith("Cem reais")
    assert custos.hoje()["chamadas"] == 1


def test_pesquisa_usa_busca_e_junta_fontes(ambiente):
    cfg, banco, custos = ambiente
    falso = Falso([{"resumo": "x", "fatos": [], "fontes": [{"titulo": "B", "url": "https://b.org"}], "controversias": []}])
    r = Roteirista(ClienteIA(cfg, custos, falso)).pesquisar("tema")
    assert falso.chamadas[0]["tools"] == [{"type": "web_search"}]
    assert {f["url"] for f in r.dados["fontes"]} == {"https://b.org", "https://exemplo.org/a"}
    assert r.uso.buscas_web == 1


def test_limite_de_gasto_bloqueia_antes_de_chamar(ambiente):
    cfg, banco, custos = ambiente
    custos.registrar("openai", "gpt-5.4-mini", "x", Uso(tokens_entrada=2_000_000))
    falso = Falso([ROTEIRO_OK])
    with pytest.raises(LimiteDeGastoAtingido):
        ClienteIA(cfg, custos, falso).json("x", "i", "p", esquemas.ROTEIRO, "r")
    assert falso.chamadas == []


def test_erro_de_autenticacao_nao_repete(ambiente):
    cfg, banco, custos = ambiente
    AuthenticationError = type("AuthenticationError", (Exception,), {})
    falso = Falso([AuthenticationError("chave sk-abcdef123456 inválida"), ROTEIRO_OK])
    cfg.dados["openai"]["tentativas"] = 3
    with pytest.raises(ErroIA):
        ClienteIA(cfg, custos, falso).json("x", "i", "p", esquemas.ROTEIRO, "r")
    assert len(falso.chamadas) == 1


def test_sem_chave_mensagem_clara(ambiente, monkeypatch):
    cfg, banco, custos = ambiente
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.setattr(cfg, "credencial", lambda n: None)
    with pytest.raises(ErroIA, match="Chave da OpenAI"):
        ClienteIA(cfg, custos).cliente


def test_preco_desconhecido_conta_tokens_sem_custo(tmp_path):
    c = Custos(Banco(tmp_path / "y.db"), {"gpt-5.4-mini": {"entrada": 0, "saida": 0}})
    assert c.registrar("openai", "gpt-5.4-mini", "x", Uso(10, 0, 10)) is None
    assert c.hoje()["tokens"] == 20


def test_historico_detecta_repeticao(tmp_path):
    h = Historico(Banco(tmp_path / "h.db"))
    h.registrar("Por que o guepardo é o animal mais rápido do mundo", nicho="animais")
    assert h.repetido("O guepardo: o animal mais rápido do mundo?", nicho="animais")
    assert not h.repetido("Como as baleias se comunicam no oceano", nicho="animais")
    assert similaridade("juros compostos 30 anos", "30 anos de juros compostos") > 0.9


def test_temas_repetidos_sao_filtrados(ambiente):
    cfg, banco, custos = ambiente
    h = Historico(banco)
    h.registrar("Velocidade do guepardo", nicho="curiosidades_animais")
    temas = {"temas": [
        {"tema": "Velocidade do guepardo", "angulo": "a", "gancho": "g", "por_que_funciona": "p", "visual_principal": "barras", "precisa_pesquisa": True},
        {"tema": "Memória dos elefantes", "angulo": "a", "gancho": "g", "por_que_funciona": "p", "visual_principal": "contador", "precisa_pesquisa": True}]}
    jsonschema.validate(temas, esquemas.TEMAS)
    falso = Falso([temas])
    r = Roteirista(ClienteIA(cfg, custos, falso), h).sugerir_temas(nichos()["curiosidades_animais"], nicho_id="curiosidades_animais")
    assert [t["tema"] for t in r] == ["Memória dos elefantes"]
    assert "Velocidade do guepardo" in falso.chamadas[0]["input"]


def test_validar_aponta_duracao_e_tipos_repetidos():
    rot = {"cenas": [{"narracao": "a b", "visual": {"tipo": "barras"}}, {"narracao": "c d", "visual": {"tipo": "barras"}}], "fontes": []}
    p = validar(rot, "pt-BR", 40)
    assert any("mesmo tipo" in x for x in p) and any("palavras" in x for x in p) and any("fontes" in x for x in p)
