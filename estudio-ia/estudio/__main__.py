"""Linha de comando do Estúdio IA.  Uso: python -m estudio <comando> [opções]

Exemplos:
  python -m estudio demo                         (teste sem chaves: monta um vídeo de exemplo)
  python -m estudio credencial definir openai
  python -m estudio temas --perfil exemplo_financas
  python -m estudio novo --perfil exemplo_financas --tema "Juros compostos em 30 anos"
  python -m estudio aprovar projetos/<pasta>
  python -m estudio continuar projetos/<pasta>
  python -m estudio idioma projetos/<pasta> en
  python -m estudio lote --perfil exemplo_financas --quantidade 3
  python -m estudio kaggle cota
"""
from __future__ import annotations

import argparse
import getpass
import json
import os
import sys
from pathlib import Path


def _servicos():
    from .projeto import Servicos

    return Servicos.criar()


def _perfil(s, nome):
    from .perfis import perfis

    todos = perfis(s.cfg.raiz / "perfis")
    if nome not in todos:
        sys.exit(f"Perfil '{nome}' não encontrado. Perfis: {', '.join(todos) or 'nenhum'}")
    return todos[nome]


def _progresso(etapa, p, msg):
    print(f"[{etapa:>11}] {int(p * 100):3d}%  {msg}", flush=True)


def _rodar(s, proj, ate="exportar", audio=None):
    from .projeto import EtapaBloqueada

    try:
        parou = proj.executar(s, ate=ate, progresso=_progresso, audio_importado=Path(audio) if audio else None)
    except EtapaBloqueada as e:
        print(f"\n⏸  {e}")
        return
    print(f"\nProjeto: {proj.pasta}")
    if parou == "final" and proj.precisa_aprovacao(s):
        print(f"⏸  Prévia pronta: {proj.pasta / 'previa.mp4'}\n   Depois de assistir: python -m estudio aprovar \"{proj.pasta}\"")
    elif parou is None:
        print(f"✅ Pronto para publicar: {proj.pasta / 'publicar'}")
    for p in (proj.ler("roteiro.json") or {}).get("_problemas", []):
        print(f"   ⚠ {p}")


def cmd_demo(a):
    """Monta o vídeo de exemplo (juros compostos) sem precisar de nenhuma chave de API."""
    from .cenas.base import Tema
    from .legendas import Palavra, escrever_srt
    from .montagem import montar

    raiz = Path(__file__).resolve().parent.parent
    plano = json.loads((raiz / "exemplos" / "plano_juros.json").read_text(encoding="utf-8"))
    g = plano["cenas"][1]["visual"]
    g["pontos"] = [100 * ((1.01 ** m - 1) / 0.01) for m in range(361)]
    g["linha_base"] = [100 * m for m in range(361)]
    ws = [Palavra(*w) for w in json.loads((raiz / "exemplos" / "tempos_juros.json").read_text(encoding="utf-8"))]
    pasta = raiz / "projetos" / f"demo_{a.formato.replace(':', 'x')}"
    r = montar(plano, pasta, None, ws, 26.4, formato=a.formato, tema=Tema(nome_canal="DEMO"), previa=a.previa,
               codificador=a.codificador, progresso=lambda p, m: print(f"\r{int(p * 100):3d}% {m}", end="", flush=True))
    escrever_srt(ws, pasta / "legendas.srt")
    print(f"\n✅ {r['video']}  (codificador: {r['codificador']}, {r['duracao']:.1f} s)")


def cmd_credencial(a):
    from .config import CREDENCIAIS, Config

    cfg = Config.carregar()
    if a.acao == "estado":
        for n, ok in cfg.estado_credenciais().items():
            print(f"{'✅' if ok else '—'}  {n:15} ({CREDENCIAIS[n]})")
        return
    if a.nome not in CREDENCIAIS:
        sys.exit(f"Use um destes nomes: {', '.join(CREDENCIAIS)}")
    valor = getpass.getpass(f"Cole o valor de {a.nome} (não aparece na tela): ").strip()
    if not valor:
        sys.exit("Nada informado.")
    Config.salvar_credencial(a.nome, valor)
    print("✅ Guardado no Gerenciador de Credenciais do sistema.")


def cmd_temas(a):
    from .perfis import nichos

    s = _servicos()
    perfil = _perfil(s, a.perfil)
    for i, t in enumerate(s.roteirista.sugerir_temas(nichos()[perfil.nicho], perfil.idioma, a.n, perfil.id, nicho_id=perfil.nicho), 1):
        print(f"{i}. {t['tema']}\n   ângulo: {t['angulo']}\n   gancho: {t['gancho']}\n")
    print(f"Gasto hoje: US$ {s.custos.hoje()['usd']:.4f}")


def cmd_novo(a):
    from .projeto import Projeto

    s = _servicos()
    perfil = _perfil(s, a.perfil)
    parecidos = s.historico.parecidos(a.tema, perfil.id, perfil.nicho)
    if parecidos and not a.forcar:
        print("Tema parecido com vídeos já produzidos:")
        for nota, r in parecidos[:5]:
            print(f"  {nota:.0%}  {r['tema']} ({r['quando']})")
        sys.exit("Use --forcar para produzir mesmo assim.")
    for fmt in (a.formato.split(",") if a.formato else perfil.formatos[:1]):
        proj = Projeto.novo(s, perfil, a.tema, a.idioma, fmt, a.angulo)
        _rodar(s, proj, a.ate, a.audio)


def cmd_continuar(a):
    from .projeto import Projeto

    s = _servicos()
    _rodar(s, Projeto.abrir(Path(a.pasta)), a.ate)


def cmd_aprovar(a):
    from .projeto import Projeto

    s = _servicos()
    p = Projeto.abrir(Path(a.pasta))
    p.aprovar(a.aceitar_erros)
    print("Aprovado. Gerando o vídeo final…")
    _rodar(s, p)


def cmd_repetir(a):
    from .projeto import ETAPAS, Projeto

    if a.etapa not in ETAPAS:
        sys.exit(f"Etapas: {', '.join(ETAPAS)}")
    s = _servicos()
    p = Projeto.abrir(Path(a.pasta))
    p.invalidar_a_partir_de(a.etapa)
    _rodar(s, p, a.ate)


def cmd_idioma(a):
    from .projeto import Projeto

    s = _servicos()
    origem = Projeto.abrir(Path(a.pasta))
    for idi in a.idiomas:
        _rodar(s, origem.nova_versao_idioma(s, idi), a.ate)


def cmd_lote(a):
    """Sugere temas inéditos e produz cada um até a prévia (a aprovação continua humana)."""
    from .perfis import nichos
    from .projeto import Projeto

    s = _servicos()
    perfil = _perfil(s, a.perfil)
    temas = s.roteirista.sugerir_temas(nichos()[perfil.nicho], perfil.idioma, a.quantidade + 3, perfil.id, nicho_id=perfil.nicho)
    feitos = 0
    for t in temas:
        if feitos >= a.quantidade:
            break
        if s.custos.limite_usd and s.custos.hoje()["usd"] >= min(s.custos.limite_usd, perfil.gasto_maximo_diario_usd or 1e9):
            print("Limite de gasto do dia atingido; lote interrompido.")
            break
        print(f"\n=== {t['tema']} ===")
        proj = Projeto.novo(s, perfil, t["tema"], angulo=t["angulo"])
        try:
            _rodar(s, proj, "previa")
            feitos += 1
        except Exception as e:  # um vídeo com problema não derruba o lote
            print(f"❌ {e}")
    print(f"\n{feitos} prévias prontas para revisão.")


def cmd_kaggle(a):
    s = _servicos()
    if a.acao == "cota":
        c = s.kaggle.cota()
        print(f"GPU: {c.usadas_h:.1f} h usadas de {c.total_h:.1f} h — restam {c.restantes_h:.1f} h (renova em {c.renova_em})")
    elif a.acao == "fila":
        for t in s.kaggle.listar():
            print(f"#{t['id']:<4} {t['tipo']:9} {t['estado']:12} {t['projeto'][:40]:40} {t['segundos_gpu'] or 0:7.0f}s  {(t['erro'] or '')[:60]}")
    elif a.acao == "retomar":
        for tid in s.kaggle.retomar():
            print(f"Retomando tarefa {tid}…")
            print(s.kaggle.executar(tid, lambda e, m: print("  ", m))["estado"])


def cmd_custos(a):
    s = _servicos()
    h = s.custos.hoje()
    print(f"Hoje: US$ {h['usd']:.4f} em {h['chamadas']} chamadas ({h['tokens']:,} tokens)")
    for r in s.custos.resumo(a.dias):
        print(f"{r['dia']}  {r['servico']:7} {r['modelo']:16} entrada {r['entrada']:>9,}  saída {r['saida']:>8,}  US$ {(r['usd'] or 0):.4f}")


def cmd_voz(a):
    from .config import Config
    from .narracao import BancoDeVozes

    banco = BancoDeVozes(Config.carregar().raiz / "vozes")
    if a.acao == "listar":
        for v in banco.listar():
            print(f"{v.nome:20} dono: {v.dono:25} autorizado em {v.data}")
        return
    v = banco.adicionar(Path(a.arquivo), a.nome, a.dono, a.autorizacao)
    print(f"✅ Voz '{v.nome}' adicionada. Use no perfil: voz: chatterbox:{v.nome}")


def main(argv=None):
    ap = argparse.ArgumentParser(prog="estudio", description="Estúdio IA — produção de vídeos originais")
    sub = ap.add_subparsers(dest="cmd", required=True)
    d = sub.add_parser("demo")
    d.add_argument("--formato", default="9:16", choices=["9:16", "16:9", "1:1"])
    d.add_argument("--previa", action="store_true")
    d.add_argument("--codificador", default="libx264")
    d.set_defaults(f=cmd_demo)
    c = sub.add_parser("credencial")
    c.add_argument("acao", choices=["definir", "estado"])
    c.add_argument("nome", nargs="?")
    c.set_defaults(f=cmd_credencial)
    t = sub.add_parser("temas")
    t.add_argument("--perfil", required=True)
    t.add_argument("-n", type=int, default=8)
    t.set_defaults(f=cmd_temas)
    n = sub.add_parser("novo")
    n.add_argument("--perfil", required=True)
    n.add_argument("--tema", required=True)
    n.add_argument("--angulo", default="")
    n.add_argument("--idioma")
    n.add_argument("--formato", help="ex.: 9:16 ou 9:16,16:9")
    n.add_argument("--ate", default="exportar")
    n.add_argument("--audio", help="usar uma narração sua (WAV/MP3)")
    n.add_argument("--forcar", action="store_true")
    n.set_defaults(f=cmd_novo)
    for nome, fn in (("continuar", cmd_continuar), ("aprovar", cmd_aprovar)):
        x = sub.add_parser(nome)
        x.add_argument("pasta")
        x.add_argument("--ate", default="exportar")
        if nome == "aprovar":
            x.add_argument("--aceitar-erros", action="store_true", help="aceita erros do controle de qualidade")
        x.set_defaults(f=fn)
    r = sub.add_parser("repetir")
    r.add_argument("pasta")
    r.add_argument("etapa")
    r.add_argument("--ate", default="exportar")
    r.set_defaults(f=cmd_repetir)
    i = sub.add_parser("idioma")
    i.add_argument("pasta")
    i.add_argument("idiomas", nargs="+", choices=["pt-BR", "en", "es", "fr", "de", "it"])
    i.add_argument("--ate", default="exportar")
    i.set_defaults(f=cmd_idioma)
    lo = sub.add_parser("lote")
    lo.add_argument("--perfil", required=True)
    lo.add_argument("--quantidade", type=int, default=1)
    lo.set_defaults(f=cmd_lote)
    k = sub.add_parser("kaggle")
    k.add_argument("acao", choices=["cota", "fila", "retomar"])
    k.set_defaults(f=cmd_kaggle)
    cu = sub.add_parser("custos")
    cu.add_argument("--dias", type=int, default=30)
    cu.set_defaults(f=cmd_custos)
    v = sub.add_parser("voz")
    v.add_argument("acao", choices=["listar", "adicionar"])
    v.add_argument("arquivo", nargs="?")
    v.add_argument("--nome")
    v.add_argument("--dono", default="")
    v.add_argument("--autorizacao", default="")
    v.set_defaults(f=cmd_voz)
    a = ap.parse_args(argv)
    try:
        a.f(a)
    except KeyboardInterrupt:
        sys.exit("\nCancelado.")
    except Exception as e:  # mensagem legível; detalhes com ESTUDIO_DEBUG=1
        if os.environ.get("ESTUDIO_DEBUG"):
            raise
        sys.exit(f"❌ {type(e).__name__}: {e}")


if __name__ == "__main__":
    main()
