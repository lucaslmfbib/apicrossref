"""Indicadores bibliométricos e redes a partir dos registros planos de metadata_lookup.

Funções puras (sem Streamlit), usadas por todas as buscas do app:
  * indicadores gerais (produção, citações, índice h, cobertura de resumos e licenças);
  * distribuições (ano, tipo, periódico, editora, idioma, autores, assuntos);
  * leis de Lotka (produtividade de autores) e Bradford (núcleo de periódicos);
  * palavras e expressões frequentes em títulos e resumos;
  * redes de coautoria e de coocorrência (assuntos ou palavras), em DOT para o Graphviz.

Citações = "is-referenced-by-count" da Crossref (citações recebidas entre obras com DOI).
A Crossref não fornece dados de uso (acessos ou downloads).
"""
from __future__ import annotations

import math
import re
import statistics
import unicodedata
from collections import Counter
from itertools import combinations
from typing import Any, Dict, Iterable, List, Optional, Tuple

import pandas as pd

STOPWORDS = set("""
a à ao aos as às através até cada com como contra da das de dela dele deles demais depois do dos e é ela elas ele eles
em entre era essa essas esse esses esta está estas este estes eu foi foram há isso isto já la las lhe mais mas me
mesmo meu muito na nas nem no nos nós nossa nosso num numa o os ou para pela pelas pelo pelos por qual quando que
quem se sem ser seu seus sob sobre sua suas também te tem têm um uma umas uns vez vos estudo análise uso partir
caso brasil brasileira brasileiro através acerca diante frente perspectiva perspectivas proposta relato
the of and in to for on with by from at as an is are was were be been this that these those its it into using use
based study analysis case new between among via towards toward approach review their our we which or not can
el los las del y en para por con una uno sobre desde entre su sus como más al lo
abstract resumo resumen background objective objetivo method methods método metodologia results resultados conclusion
conclusions conclusão conclusões introduction introdução paper artigo article research pesquisa purpose
palavras chave palavra keywords keyword palabras clave index php http https www doi org html pdf ojs revista
have has had having one two three four five six first second third different high higher low lower large small
more most less other others such also both each than then there here these those may might can could would should
well within without however only very many much several including include includes show shows showed shown found
used obtained present presented proposed using given due thus therefore while where when what how all any some
same further number type types level levels part general different various important significant
ser são foi pode podem dois duas três primeiro primeira segundo segunda outros outras outro outra maior menor ainda
bem forma sendo onde muitos muitas diferentes diversos diversas assim apenas sido sua seus nesse nessa neste nesta
deste desta desse dessa num numa quanto quais tanto todos todas todo toda pois porque visto parte
link meio apresenta apresentam conclui concluiu objetiva objetivou busca buscou trata aborda discute
""".split())


def _num(valor: Any) -> Optional[int]:
    try:
        return int(valor)
    except (TypeError, ValueError):
        return None


def _lista(valor: Optional[str]) -> List[str]:
    return [v.strip() for v in str(valor or "").split(";") if v.strip()]


def _sem_acento(texto: str) -> str:
    return unicodedata.normalize("NFKD", texto).encode("ascii", "ignore").decode()


def obras(registros: Iterable[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Só registros encontrados, sem repetir DOI."""
    vistos, saida = set(), []
    for r in registros:
        if not r.get("titulo") or (r.get("status") and r["status"] != "Encontrado"):
            continue
        chave = r.get("doi") or (r.get("fonte"), r.get("titulo"), r.get("ano"))
        if chave in vistos:
            continue
        vistos.add(chave)
        saida.append(r)
    return saida


# ------------------------------------------------------------ Indicadores ---
def indice_h(citacoes: Iterable[int]) -> int:
    ordenadas = sorted((c for c in citacoes if c), reverse=True)
    return sum(1 for i, c in enumerate(ordenadas, start=1) if c >= i)


def indicadores(registros: List[Dict[str, Any]]) -> Dict[str, Any]:
    regs = obras(registros)
    anos = [a for a in (_num(str(r.get("ano") or "")[:4]) for r in regs) if a]
    cit = [c for c in (_num(r.get("citacoes")) for r in regs) if c is not None]
    autores_por_obra = [len(_lista(r.get("autores"))) for r in regs if r.get("autores")]
    autores = Counter(a for r in regs for a in _lista(r.get("autores")))
    n = len(regs) or 1
    return {
        "obras": len(regs),
        "com_doi": sum(1 for r in regs if r.get("doi")),
        "ano_min": min(anos) if anos else None,
        "ano_max": max(anos) if anos else None,
        "autores_unicos": len(autores),
        "autores_por_obra": round(statistics.mean(autores_por_obra), 1) if autores_por_obra else None,
        "obras_em_coautoria": sum(1 for x in autores_por_obra if x > 1),
        "citacoes_total": sum(cit) if cit else None,
        "citacoes_media": round(statistics.mean(cit), 1) if cit else None,
        "citacoes_mediana": statistics.median(cit) if cit else None,
        "citacoes_max": max(cit) if cit else None,
        "obras_sem_citacao": sum(1 for c in cit if c == 0) if cit else None,
        "obras_com_dado_citacao": len(cit),
        "indice_h": indice_h(cit) if cit else None,
        "pct_resumo": round(100 * sum(1 for r in regs if r.get("resumo")) / n),
        "pct_licenca_aberta": round(100 * sum(1 for r in regs if "creativecommons" in str(r.get("licenca") or "")) / n),
        "referencias_media": (round(statistics.mean(x), 1)
                              if (x := [v for v in (_num(r.get("referencias")) for r in regs) if v]) else None),
    }


def por_ano(registros: List[Dict[str, Any]]) -> pd.DataFrame:
    linhas = []
    for r in obras(registros):
        ano = _num(str(r.get("ano") or "")[:4])
        if ano:
            linhas.append({"ano": ano, "obras": 1, "citacoes": _num(r.get("citacoes")) or 0})
    if not linhas:
        return pd.DataFrame(columns=["ano", "obras", "citacoes"])
    return pd.DataFrame(linhas).groupby("ano", as_index=False).sum().sort_values("ano")


def contagem(registros: List[Dict[str, Any]], campo: str, n: int = 15, rotulo: str = "item") -> pd.DataFrame:
    cont = Counter(v for r in obras(registros) for v in _lista(r.get(campo)))
    return pd.DataFrame(cont.most_common(n), columns=[rotulo, "obras"])


def mais_citadas(registros: List[Dict[str, Any]], n: int = 10) -> pd.DataFrame:
    regs = [r for r in obras(registros) if _num(r.get("citacoes"))]
    regs.sort(key=lambda r: _num(r.get("citacoes")) or 0, reverse=True)
    return pd.DataFrame([{
        "citações": _num(r.get("citacoes")), "título": r.get("titulo"), "ano": r.get("ano"),
        "autores": (lambda a: a[0] + (" et al." if len(a) > 1 else ""))(_lista(r.get("autores")) or ["-"]),
        "periódico ou livro": r.get("periodico_ou_livro"), "DOI": r.get("doi"),
    } for r in regs[:n]])


def citacoes_por_autor(registros: List[Dict[str, Any]], n: int = 15) -> pd.DataFrame:
    obras_aut, cit_aut = Counter(), Counter()
    for r in obras(registros):
        c = _num(r.get("citacoes")) or 0
        for a in _lista(r.get("autores")):
            obras_aut[a] += 1
            cit_aut[a] += c
    linhas = [{"autor": a, "obras": obras_aut[a], "citações": cit_aut[a]} for a in obras_aut]
    df = pd.DataFrame(linhas, columns=["autor", "obras", "citações"])
    return df.sort_values(["citações", "obras"], ascending=False).head(n)


# ------------------------------------------------------- Lotka e Bradford ---
def lotka(registros: List[Dict[str, Any]]) -> pd.DataFrame:
    """Quantos autores publicaram 1, 2, 3... obras, comparado ao esperado por Lotka (1/n²)."""
    produtividade = Counter(Counter(a for r in obras(registros) for a in _lista(r.get("autores"))).values())
    if not produtividade:
        return pd.DataFrame(columns=["obras por autor", "autores", "% observado", "% esperado (Lotka)"])
    total = sum(produtividade.values())
    com_um = produtividade.get(1, 0)
    return pd.DataFrame([{
        "obras por autor": k,
        "autores": v,
        "% observado": round(100 * v / total, 1),
        "% esperado (Lotka)": round(100 * com_um / (k ** 2) / total, 1) if com_um else None,
    } for k, v in sorted(produtividade.items())])


def bradford(registros: List[Dict[str, Any]]) -> pd.DataFrame:
    """Divide os periódicos em 3 zonas com cerca de 1/3 dos artigos cada; a zona 1 é o núcleo."""
    cont = Counter(_lista(r.get("periodico_ou_livro"))[0] for r in obras(registros)
                   if r.get("periodico_ou_livro") and r.get("tipo") == "journal-article")
    if not cont:
        return pd.DataFrame(columns=["zona", "periódicos", "artigos", "principais periódicos"])
    total = sum(cont.values())
    zonas: Dict[int, List[Tuple[str, int]]] = {1: [], 2: [], 3: []}
    acumulado = 0
    for nome, qtd in cont.most_common():
        zona = min(3, 1 + int(3 * acumulado / total))
        zonas[zona].append((nome, qtd))
        acumulado += qtd
    return pd.DataFrame([{
        "zona": f"Zona {z}" + (" (núcleo)" if z == 1 else ""),
        "periódicos": len(itens),
        "artigos": sum(q for _, q in itens),
        "principais periódicos": "; ".join(n for n, _ in itens[:5]),
    } for z, itens in zonas.items() if itens])


# ----------------------------------------------------------------- Texto ---
def tokens(texto: str, excluir: Iterable[str] = ()) -> List[str]:
    texto = re.sub(r"(https?://|www\.)\S+", " ", (texto or "").lower())  # links dentro de resumos
    excluir = {_sem_acento(e) for e in excluir}
    palavras = re.findall(r"[^\W\d_]{3,}", texto)
    return [p for p in palavras
            if p not in STOPWORDS and (q := _sem_acento(p)) not in STOPWORDS and q not in excluir]


def termos_da_busca(texto: Optional[str]) -> List[str]:
    """Palavras digitadas na busca: aparecem em quase todas as obras e escondem o resto."""
    return re.findall(r"[^\W\d_]{3,}", (texto or "").lower())


def palavras_frequentes(registros: List[Dict[str, Any]], campos: Tuple[str, ...] = ("titulo", "resumo"),
                        n: int = 20, excluir: Iterable[str] = ()) -> Tuple[pd.DataFrame, pd.DataFrame]:
    """(palavras, expressões de 2 palavras), contando em quantas obras aparecem."""
    uni, bi = Counter(), Counter()
    excluir = list(excluir)
    for r in obras(registros):
        texto = " ".join(str(r.get(c) or "") for c in campos)
        toks = tokens(texto, excluir)
        uni.update(set(toks))
        bi.update(set(f"{a} {b}" for a, b in zip(toks, toks[1:])))
    bi = Counter({k: v for k, v in bi.items() if v > 1})
    return (pd.DataFrame(uni.most_common(n), columns=["palavra", "obras"]),
            pd.DataFrame(bi.most_common(n), columns=["expressão", "obras"]))


# ----------------------------------------------------------------- Redes ---
def _rede(conjuntos: List[List[str]], max_nos: int) -> Tuple[Dict[str, int], Dict[Tuple[str, str], int]]:
    freq = Counter(x for c in conjuntos for x in set(c))
    nos = dict(freq.most_common(max_nos))
    contagem_arestas: Counter = Counter()
    for c in conjuntos:
        presentes = sorted(set(x for x in c if x in nos))
        contagem_arestas.update(combinations(presentes, 2))
    # Só as ligações mais fortes (cerca de 2 por nó), para o grafo continuar legível.
    arestas = dict(contagem_arestas.most_common(max_nos * 2))
    # Só nós ligados a alguém (nós soltos poluem o desenho).
    ligados = {x for par in arestas for x in par}
    return {k: v for k, v in nos.items() if k in ligados}, dict(arestas)


def rede_coautoria(registros: List[Dict[str, Any]], max_nos: int = 30):
    return _rede([_lista(r.get("autores")) for r in obras(registros) if len(_lista(r.get("autores"))) < 50], max_nos)


def rede_coocorrencia(registros: List[Dict[str, Any]], origem: str = "assuntos", max_nos: int = 30,
                      excluir: Iterable[str] = ()):
    """origem = "assuntos" (campo assuntos) ou "palavras" (palavras de títulos e resumos)."""
    excluir = list(excluir)
    if origem == "assuntos":
        conjuntos = [_lista(r.get("assuntos")) for r in obras(registros)]
    else:
        top = set(palavras_frequentes(registros, n=max_nos * 2, excluir=excluir)[0]["palavra"])
        conjuntos = [[t for t in set(tokens(f"{r.get('titulo') or ''} {r.get('resumo') or ''}", excluir)) if t in top]
                     for r in obras(registros)]
    return _rede(conjuntos, max_nos)


def rede_para_dot(nos: Dict[str, int], arestas: Dict[Tuple[str, str], int], cor: str = "#2e7d5b") -> str:
    """Rede em DOT (layout neato), com tamanho do nó pela frequência e espessura pela força da ligação."""
    if not nos:
        return ""
    maior_no = max(nos.values())
    maior_aresta = max(arestas.values()) if arestas else 1
    esc = lambda s: s.replace("\\", "\\\\").replace('"', '\\"')  # noqa: E731
    linhas = ['graph G {', '  graph [layout=neato, overlap=false, splines=true, sep="+12", bgcolor="transparent", '
              'size="9,6", ratio=compress];',
              f'  node [shape=circle, style=filled, fillcolor="{cor}", color="{cor}", fontname="Helvetica", '
              'fontsize=10, label="", fixedsize=true];',
              '  edge [color="#9bb8aa"];']
    for nome, freq in nos.items():
        tamanho = 0.12 + 0.33 * math.sqrt(freq / maior_no)
        linhas.append(f'  "{esc(nome)}" [width={tamanho:.2f}, xlabel="{esc(nome[:40])}", '
                      f'tooltip="{esc(nome)}: {freq} obra(s)"];')
    for (a, b), peso in arestas.items():
        if a in nos and b in nos:
            linhas.append(f'  "{esc(a)}" -- "{esc(b)}" [penwidth={0.6 + 3.4 * peso / maior_aresta:.1f}, '
                          f'tooltip="{esc(a)} e {esc(b)}: {peso}"];')
    linhas.append("}")
    return "\n".join(linhas)


def tabela_arestas(arestas: Dict[Tuple[str, str], int], nos: Dict[str, int], n: int = 15) -> pd.DataFrame:
    pares = sorted(((a, b, w) for (a, b), w in arestas.items() if a in nos and b in nos),
                   key=lambda x: x[2], reverse=True)[:n]
    return pd.DataFrame(pares, columns=["de", "para", "obras em comum"])
