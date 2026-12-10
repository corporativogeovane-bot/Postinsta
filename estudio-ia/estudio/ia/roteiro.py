"""Roteirista: sugere temas, pesquisa com fontes, escreve o roteiro em cenas,
adapta para outros idiomas e revisa antes da produção."""
from __future__ import annotations

import json

from ..historico import Historico
from ..legendas import normalizar, palavras_do_texto
from ..perfis import IDIOMAS, estilos
from . import esquemas
from .cliente import ClienteIA, RespostaIA

PALAVRAS_POR_SEGUNDO = {"pt-BR": 2.6, "en": 2.7, "es": 2.8, "fr": 2.7, "de": 2.3, "it": 2.7}

REGRAS_GERAIS = """Você é roteirista de vídeos curtos verticais (Shorts, Reels, TikTok) de um canal sério.
Regras que não podem ser quebradas:
- Conteúdo ORIGINAL: não copie roteiros, frases marcantes ou estrutura de vídeos de outros canais. Use os fatos, não o texto de ninguém.
- Nada inventado: todo número, data ou afirmação factual precisa vir da pesquisa fornecida. Se faltar dado, não use o número.
- Gancho nos primeiros 2 segundos: a primeira frase cria uma pergunta ou surpresa, sem clickbait enganoso.
- Frases curtas e faladas, como uma pessoa contando a um amigo. Uma ideia por frase.
- Na narração, escreva números por extenso, do jeito que se fala ("trezentos e quarenta mil"), porque ela vai para um sintetizador de voz.
  Nos textos da tela (rótulos, títulos), use algarismos ("R$ 340 mil").
- Cada cena tem UM visual. Prefira cenas feitas em código (gráfico, contador, barras, grade, linha do tempo, ranking,
  comparação de tamanho, texto animado) sempre que o trecho tiver número, data, comparação, lista ou processo.
  Use "midia" quando o trecho pede algo concreto para ver (um animal, um lugar, uma pessoa, um objeto).
- Gatilhos: copie a palavra EXATAMENTE como está na narração daquela cena (mesma grafia), para o elemento aparecer na hora certa.
- Varie os tipos de cena; não use o mesmo tipo em duas cenas seguidas, salvo "midia".
- Termine com uma frase de fechamento forte e curta. Não peça like/inscrição.
- Liste em pontos_a_verificar qualquer afirmação que mereça conferência humana."""


def _nicho_txt(nicho: dict) -> str:
    regras = "\n".join(f"- {r}" for r in nicho.get("regras", []))
    return (f"Nicho: {nicho.get('nome', '')}\nTom: {nicho.get('tom', '')}\n"
            f"Cenas preferidas: {', '.join(nicho.get('cenas_preferidas', []))}\nRegras do nicho:\n{regras}")


def _fonte_txt(preferencia: str) -> str:
    return {
        "codigo": "Fonte visual preferida: cenas em código. Use 'midia' no máximo em 1 ou 2 cenas.",
        "banco": "Fonte visual preferida: vídeos de banco (midia com fonte='banco'), intercalados com cenas em código para dados.",
        "imagem_ia": "Fonte visual preferida: imagens geradas por IA (midia com fonte='imagem_ia'), intercaladas com cenas em código para dados.",
        "video_ia": "Fonte visual preferida: clipes gerados por IA (midia com fonte='video_ia') nas cenas principais.",
        "hibrido": "Combine cenas em código (dados), banco de vídeos (contexto real) e imagens de IA (o que não existe em banco).",
    }.get(preferencia, "")


class Roteirista:
    def __init__(self, ia: ClienteIA, historico: Historico | None = None):
        self.ia = ia
        self.historico = historico

    # ---------- temas ----------
    def sugerir_temas(self, nicho: dict, idioma: str = "pt-BR", quantidade: int = 8, perfil: str = "",
                      tendencias: list[str] | None = None, nicho_id: str = "") -> list[dict]:
        evitar = []
        if self.historico:
            evitar = [r["tema"] for r in self.historico.recentes(perfil, nicho_id, 80)]
        pedido = (f"{_nicho_txt(nicho)}\nIdioma do público: {IDIOMAS.get(idioma, idioma)}\n"
                  f"Sugira {quantidade} temas de vídeo curto com potencial de retenção e monetização.\n"
                  f"NÃO repita nem faça variações próximas destes temas já produzidos: {json.dumps(evitar, ensure_ascii=False)}\n")
        if tendencias:
            pedido += ("Assuntos em alta (use só como inspiração; o ângulo deve ser seu, sem copiar vídeos): "
                       + json.dumps(tendencias, ensure_ascii=False))
        r = self.ia.json("sugerir_temas", REGRAS_GERAIS, pedido, esquemas.TEMAS, "temas")
        temas = r.dados["temas"]
        if self.historico:
            temas = [t for t in temas if not self.historico.repetido(t["tema"], perfil, nicho_id)]
        return temas

    # ---------- pesquisa ----------
    def pesquisar(self, tema: str, idioma: str = "pt-BR", projeto: str = "") -> RespostaIA:
        pedido = (f"Pesquise na web fatos verificáveis para um vídeo curto sobre: {tema}\n"
                  f"Público: {IDIOMAS.get(idioma, idioma)}. Prefira fontes primárias (órgãos oficiais, artigos científicos, "
                  "museus, imprensa de referência). Para cada fato, informe a URL exata de onde veio. Não invente fontes.")
        instr = "Você é pesquisador. Só registre fatos que encontrou nas fontes consultadas, com a URL."
        r = self.ia.json("pesquisa", instr, pedido, esquemas.PESQUISA, "pesquisa", pesquisa_web=True, projeto=projeto)
        # junta as fontes citadas pela própria busca (mais confiáveis que as declaradas)
        urls = {f["url"] for f in r.dados.get("fontes", [])}
        for f in r.fontes:
            if f["url"] not in urls:
                r.dados.setdefault("fontes", []).append(f)
        return r

    # ---------- roteiro ----------
    def escrever(self, tema: str, nicho: dict, pesquisa: dict | None = None, idioma: str = "pt-BR", duracao_s: int = 40,
                 fonte_preferida: str = "hibrido", angulo: str = "", projeto: str = "") -> dict:
        alvo = int(duracao_s * PALAVRAS_POR_SEGUNDO.get(idioma, 2.6))
        estilo = estilos().get(nicho.get("estilo_visual", ""), "")
        pedido = (f"{_nicho_txt(nicho)}\n{_fonte_txt(fonte_preferida)}\n"
                  f"Idioma do roteiro: {IDIOMAS.get(idioma, idioma)}.\n"
                  f"Tema: {tema}\n" + (f"Ângulo desejado: {angulo}\n" if angulo else "") +
                  f"Duração: cerca de {duracao_s} segundos, ou seja, cerca de {alvo} palavras de narração no total"
                  f" (entre {int(alvo * 0.85)} e {int(alvo * 1.1)}).\n"
                  f"Estilo das imagens de IA (inclua no prompt_imagem): {estilo}\n"
                  f"Pesquisa disponível (única fonte de fatos permitida):\n{json.dumps(pesquisa or {}, ensure_ascii=False)}")
        r = self.ia.json("roteiro", REGRAS_GERAIS, pedido, esquemas.ROTEIRO, "roteiro", projeto=projeto)
        rot = esquemas.limpar(r.dados)
        rot["_meta"] = {"modelo": r.modelo, "tokens_entrada": r.uso.tokens_entrada, "tokens_saida": r.uso.tokens_saida,
                        "custo_usd": r.custo_usd, "idioma": idioma, "duracao_alvo": duracao_s}
        rot["_problemas"] = validar(rot, idioma, duracao_s)
        return rot

    # ---------- idiomas ----------
    def adaptar(self, roteiro: dict, idioma: str, nicho: dict, projeto: str = "") -> dict:
        base = {k: v for k, v in roteiro.items() if not k.startswith("_")}
        pedido = (f"{_nicho_txt(nicho)}\nAdapte este roteiro para {IDIOMAS.get(idioma, idioma)}.\n"
                  "Não é tradução literal: adapte expressões, exemplos, moedas e unidades à cultura do público, mantendo os fatos"
                  " e as fontes. Mantenha a mesma quantidade e ordem de cenas e o mesmo tipo de visual em cada cena."
                  " Traduza os textos da tela e refaça os gatilhos para que sejam palavras EXATAS da nova narração."
                  " termos_busca e prompt_imagem continuam em inglês.\n"
                  f"Roteiro original:\n{json.dumps(base, ensure_ascii=False)}")
        r = self.ia.json(f"adaptar_{idioma}", REGRAS_GERAIS, pedido, esquemas.ROTEIRO, "roteiro", projeto=projeto)
        rot = esquemas.limpar(r.dados)
        rot["_meta"] = {"modelo": r.modelo, "custo_usd": r.custo_usd, "idioma": idioma, "origem": roteiro.get("titulo"),
                        "duracao_alvo": roteiro.get("_meta", {}).get("duracao_alvo", 40)}
        rot["_problemas"] = validar(rot, idioma, rot["_meta"]["duracao_alvo"])
        if len(rot["cenas"]) != len(roteiro["cenas"]):
            rot["_problemas"].append("A adaptação mudou a quantidade de cenas.")
        return rot

    # ---------- revisão ----------
    def revisar(self, roteiro: dict, pesquisa: dict | None, projeto: str = "") -> dict:
        base = {k: v for k, v in roteiro.items() if not k.startswith("_")}
        pedido = ("Revise o roteiro abaixo antes da produção. Aponte: erros de ortografia e gramática; afirmações que não estão"
                  " apoiadas pela pesquisa; números divergentes entre narração e tela; frases que parecem copiadas de outros"
                  " vídeos; tom inadequado. Seja rigoroso e objetivo.\n"
                  f"Pesquisa:\n{json.dumps(pesquisa or {}, ensure_ascii=False)}\nRoteiro:\n{json.dumps(base, ensure_ascii=False)}")
        r = self.ia.json("revisao", "Você é editor-chefe e checador de fatos.", pedido, esquemas.REVISAO, "revisao", projeto=projeto)
        return r.dados


def validar(rot: dict, idioma: str = "pt-BR", duracao_s: int = 40) -> list[str]:
    """Verificações locais (sem custo) do roteiro devolvido pela IA. Corrige o que der e lista o resto."""
    problemas = []
    total = 0
    anterior = None
    for i, c in enumerate(rot.get("cenas", []), 1):
        narr = c.get("narracao", "")
        total += len(palavras_do_texto(narr))
        norm = [normalizar(p) for p in palavras_do_texto(narr)]
        v = c.get("visual", {})
        tipo = v.get("tipo")
        if tipo == anterior and tipo != "midia":
            problemas.append(f"Cena {i}: mesmo tipo de visual da cena anterior ({tipo}).")
        anterior = tipo
        # gatilhos que não existem na narração são removidos (o motor distribui no tempo)
        for g_dict, chave in _gatilhos(v):
            alvo = [normalizar(x) for x in str(g_dict[chave]).split() if normalizar(x)]
            ok = any(norm[k:k + len(alvo)] == alvo for k in range(len(norm) - len(alvo) + 1)) if alvo else False
            if not ok:
                problemas.append(f"Cena {i}: gatilho '{g_dict[chave]}' não está na narração; removido.")
                del g_dict[chave]
        if tipo == "grade_proporcao":
            soma = sum(int(g.get("quantidade", 0)) for g in v.get("grupos", []))
            if soma > 100:
                problemas.append(f"Cena {i}: grade soma {soma} (máximo 100).")
        if tipo == "grafico_linha":
            n = len(v.get("pontos", []))
            for m in v.get("marcadores", []):
                if not 0 <= int(m.get("indice", 0)) < n:
                    problemas.append(f"Cena {i}: marcador fora do gráfico; ajustado.")
                    m["indice"] = max(0, min(n - 1, int(m.get("indice", 0))))
    esperado = duracao_s * PALAVRAS_POR_SEGUNDO.get(idioma, 2.6)
    if total < esperado * 0.7 or total > esperado * 1.3:
        problemas.append(f"Narração com {total} palavras; o esperado para {duracao_s}s é cerca de {int(esperado)}.")
    if not rot.get("fontes"):
        problemas.append("Roteiro sem fontes: revise os fatos antes de publicar.")
    return problemas


def _gatilhos(o):
    if isinstance(o, dict):
        for k in list(o):
            if k.startswith("gatilho") and isinstance(o[k], str):
                yield o, k
            else:
                yield from _gatilhos(o[k])
    elif isinstance(o, list):
        for v in o:
            yield from _gatilhos(v)


def texto_narracao(rot: dict) -> str:
    return " ".join(c["narracao"].strip() for c in rot["cenas"])
