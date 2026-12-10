"""JSON Schemas (modo estrito da OpenAI) das respostas da IA.

No modo estrito todos os campos são obrigatórios; campos opcionais aceitam null.
`limpar()` remove os null antes de entregar ao motor.
"""
from __future__ import annotations

S = {"type": "string"}
N = {"type": "number"}
I = {"type": "integer"}
B = {"type": "boolean"}


def anulavel(s: dict) -> dict:
    s = dict(s)
    t = s.get("type")
    if isinstance(t, str):
        s["type"] = [t, "null"]
    elif "anyOf" in s:
        s["anyOf"] = s["anyOf"] + [{"type": "null"}]
    return s


def obj(props: dict, opcionais: set[str] = frozenset(), descricao: str = "") -> dict:
    o = {
        "type": "object",
        "properties": {k: (anulavel(v) if k in opcionais else v) for k, v in props.items()},
        "required": list(props),
        "additionalProperties": False,
    }
    if descricao:
        o["description"] = descricao
    return o


def lista(item: dict, maximo: int | None = None, minimo: int | None = None) -> dict:
    s = {"type": "array", "items": item}
    if maximo:
        s["maxItems"] = maximo
    if minimo:
        s["minItems"] = minimo
    return s


def enum(*valores) -> dict:
    return {"type": "string", "enum": list(valores)}


GAT = {"type": "string", "description": "Palavra ou expressão curta copiada EXATAMENTE da narração desta cena; o elemento aparece quando ela é falada."}
COR = enum("texto", "destaque", "primaria", "texto_suave")

VISUAIS = {
    "texto_cinetico": obj({"tipo": enum("texto_cinetico"),
                           "linhas": lista(obj({"texto": S, "cor": COR, "gatilho": GAT, "tremer": B}, {"gatilho"}), 4, 1)},
                          descricao="Frases curtas e grandes. Bom para gancho, revelação e fechamento."),
    "contador": obj({"tipo": enum("contador"), "de": N, "ate": N, "prefixo": S, "sufixo": S, "casas": I, "rotulo": S,
                     "gatilho_inicio": GAT, "gatilho_fim": GAT}, {"gatilho_inicio", "gatilho_fim"},
                    "Um número grande contando. Use quando um único número é o centro da cena."),
    "grafico_linha": obj({"tipo": enum("grafico_linha"), "titulo": S, "prefixo": S,
                          "pontos": lista(N, 61, 2), "linha_base": lista(N, 61),
                          "rotulos_x": lista(obj({"indice": I, "texto": S}), 6),
                          "marcadores": lista(obj({"indice": I, "rotulo": S, "gatilho": GAT}, {"gatilho"}), 4)},
                         {"linha_base"}, "Evolução ao longo do tempo. Pontos igualmente espaçados; índices referem-se a `pontos`."),
    "barras": obj({"tipo": enum("barras"), "titulo": S,
                   "itens": lista(obj({"rotulo": S, "valor": N, "texto_valor": S, "gatilho": GAT}, {"gatilho"}), 6, 2)},
                  descricao="Comparação de quantidades."),
    "grade_proporcao": obj({"tipo": enum("grade_proporcao"), "titulo": S, "subtitulo": S,
                            "grupos": lista(obj({"rotulo": S, "quantidade": I, "gatilho": GAT}, {"gatilho"}), 4, 1)},
                           descricao="Proporção em 100 bolinhas (a soma das quantidades deve ser 100)."),
    "linha_do_tempo": obj({"tipo": enum("linha_do_tempo"), "titulo": S,
                           "eventos": lista(obj({"marco": S, "texto": S, "gatilho": GAT}, {"gatilho"}), 5, 2)},
                          descricao="Datas e acontecimentos em ordem."),
    "ranking": obj({"tipo": enum("ranking"), "titulo": S,
                    "itens": lista(obj({"posicao": I, "nome": S, "valor": S, "gatilho": GAT}, {"gatilho", "valor"}), 6, 2)},
                   descricao="Top N. O 1º lugar é revelado por último."),
    "comparacao_tamanho": obj({"tipo": enum("comparacao_tamanho"), "titulo": S, "forma": enum("circulo", "coluna"),
                               "itens": lista(obj({"rotulo": S, "valor": N, "texto_valor": S, "gatilho": GAT}, {"gatilho"}), 4, 2)},
                              descricao="Coisas lado a lado em escala (tamanho, distância, peso)."),
    "midia": obj({"tipo": enum("midia"), "fonte": enum("banco", "imagem_ia", "video_ia"),
                  "termos_busca": lista(S, 4, 1), "prompt_imagem": S,
                  "movimento": enum("zoom_in", "zoom_out", "pan_esquerda", "pan_direita"), "titulo": S},
                 {"titulo"}, "Imagem ou vídeo. termos_busca EM INGLÊS, concretos e visuais (ex.: 'cheetah running savanna')."
                             " prompt_imagem em inglês, descrevendo a cena para geração por IA."),
}

CENA = obj({
    "narracao": {"type": "string", "description": "Texto falado nesta cena. Números escritos por extenso."},
    "objetivo": {"type": "string", "description": "Função da cena: gancho, contexto, dado, virada, revelação, fechamento..."},
    "visual": {"anyOf": list(VISUAIS.values())},
})

ROTEIRO = obj({
    "tema": S,
    "angulo": {"type": "string", "description": "O que torna este vídeo diferente dos outros sobre o mesmo assunto."},
    "titulo": {"type": "string", "description": "Título para a plataforma (até 70 caracteres), sem clickbait enganoso."},
    "descricao": {"type": "string", "description": "Descrição para publicação, 2 a 4 frases, com fontes quando houver."},
    "hashtags": lista(S, 8, 3),
    "clima_musica": enum("tensao", "epico", "inspirador", "misterio"),
    "cenas": lista(CENA, 14, 3),
    "fontes": lista(obj({"titulo": S, "url": S}), 10),
    "avisos": {"type": "array", "items": S, "description": "Avisos que devem aparecer no vídeo ou na descrição (ex.: 'Não é recomendação de investimento')."},
    "pontos_a_verificar": {"type": "array", "items": S, "description": "Afirmações que um humano deve conferir antes de publicar."},
})

TEMAS = obj({"temas": lista(obj({
    "tema": S, "angulo": S, "gancho": S, "por_que_funciona": S,
    "visual_principal": enum(*VISUAIS.keys()), "precisa_pesquisa": B}), 15, 1)})

PESQUISA = obj({
    "resumo": S,
    "fatos": lista(obj({"fato": S, "numero": S, "fonte_url": S, "confianca": enum("alta", "media", "baixa")}, {"numero"}), 15),
    "fontes": lista(obj({"titulo": S, "url": S}), 12),
    "controversias": {"type": "array", "items": S},
})

REVISAO = obj({
    "aprovado": B,
    "problemas": lista(obj({"cena": I, "tipo": enum("ortografia", "fato", "sincronia", "originalidade", "tom", "outro"),
                            "descricao": S, "sugestao": S}), 30),
})


def limpar(o):
    """Remove campos null recursivamente e converte rotulos_x em dicionário {indice: texto}."""
    if isinstance(o, dict):
        res = {k: limpar(v) for k, v in o.items() if v is not None}
        if isinstance(res.get("rotulos_x"), list):
            res["rotulos_x"] = {str(r["indice"]): r["texto"] for r in res["rotulos_x"]}
        return res
    if isinstance(o, list):
        return [limpar(v) for v in o]
    return o
