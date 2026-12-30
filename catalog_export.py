"""Exporta os registros de metadata_lookup para MARC 21 e Dublin Core.

MARC 21 (bibliográfico), para importar no Koha ou abrir no MarcEdit:
  * .mrc (ISO 2709, UTF-8): Koha → Ferramentas → Preparar registros MARC para importação.
  * MARCXML (.xml): também aceito pelo Koha.
  * Texto no formato do MarcEdit (.mrk), para ler, conferir ou copiar.
Dublin Core:
  * XML oai_dc (um <oai_dc:dc> por obra, dentro de uma coleção).
  * Texto "elemento: valor", para copiar.

Os registros saem em nível mínimo (Leader/17 = 7) e sem pontuação ISBD
(Leader/18 = c): devem ser revisados pelo catalogador antes de entrar no acervo.
"""
from __future__ import annotations

import io
import re
from datetime import date
from typing import Any, Dict, Iterable, List, Optional, Tuple
from xml.sax.saxutils import escape

from pymarc import Field, Indicators, MARCWriter, Record, Subfield, XMLWriter

# Idiomas: ISO 639-1 (Crossref) → códigos MARC.
IDIOMAS_MARC = {
    "pt": "por", "en": "eng", "es": "spa", "fr": "fre", "de": "ger", "it": "ita",
    "nl": "dut", "ru": "rus", "zh": "chi", "ja": "jpn", "ar": "ara", "ko": "kor",
    "la": "lat", "pl": "pol", "tr": "tur", "ca": "cat", "gl": "glg",
}
TIPOS_LIVRO = {"book", "monograph", "edited-book", "reference-book", "book-set", "book-series"}
TIPOS_PARTE = {"book-chapter", "book-section", "book-part", "reference-entry"}
# Tipos Crossref → dc:type (DCMI) e descrição legível.
TIPOS_DC = {
    "journal-article": "Artigo de periódico", "book": "Livro", "monograph": "Livro",
    "edited-book": "Livro", "reference-book": "Obra de referência", "book-chapter": "Capítulo de livro",
    "dissertation": "Tese ou dissertação", "proceedings-article": "Trabalho em evento",
    "posted-content": "Preprint", "report": "Relatório", "dataset": "Conjunto de dados",
}


# ---------------------------------------------------------------- Pessoas ---
def pessoas(registro: Dict[str, Any], papel: str = "author") -> List[Tuple[str, Optional[str]]]:
    """Lista de (sobrenome, prenome). Usa os nomes estruturados da Crossref quando
    existem; para a Open Library, que só tem o nome inteiro, devolve (nome, None)."""
    bruto = registro.get("_bruto") or {}
    if registro.get("fonte") == "Crossref":
        saida = []
        for p in bruto.get(papel) or []:
            if p.get("family"):
                saida.append((p["family"].strip(), (p.get("given") or "").strip() or None))
            elif p.get("name"):
                saida.append((p["name"].strip(), None))
        return saida
    if papel != "author":
        return []
    return [_inverter_nome(n) for n in _lista(registro.get("autores"))]


SUFIXOS = {"junior", "júnior", "jr", "jr.", "filho", "neto", "sobrinho", "segundo"}


def _inverter_nome(nome: str) -> Tuple[str, Optional[str]]:
    """Nome em ordem direta ("George Orwell") → ("Orwell", "George"). Sobrenome = última
    palavra, ou as duas últimas com Filho, Neto, Júnior etc. Pede revisão do catalogador."""
    partes = nome.split()
    if len(partes) < 2 or "," in nome:
        return (nome, None)
    n = 2 if partes[-1].lower() in SUFIXOS and len(partes) > 2 else 1
    return (" ".join(partes[-n:]), " ".join(partes[:-n]))


def nome_invertido(p: Tuple[str, Optional[str]]) -> str:
    sobrenome, prenome = p
    return f"{sobrenome}, {prenome}" if prenome else sobrenome


def nome_direto(p: Tuple[str, Optional[str]]) -> str:
    sobrenome, prenome = p
    return f"{prenome} {sobrenome}" if prenome else sobrenome


def _lista(valor: Optional[str]) -> List[str]:
    return [v.strip() for v in (valor or "").split(";") if v.strip()]


def _idioma_marc(registro: Dict[str, Any]) -> str:
    idioma = (registro.get("idioma") or "").split(";")[0].strip().lower()
    if len(idioma) == 3:
        return idioma
    return IDIOMAS_MARC.get(idioma[:2], "und")


def _titulo_completo(registro: Dict[str, Any]) -> str:
    titulo = registro.get("titulo") or "[Sem título]"
    return f"{titulo}: {registro['subtitulo']}" if registro.get("subtitulo") else titulo


# --------------------------------------------------------------- MARC 21 ---
def _sf(*pares: Tuple[str, Optional[str]]) -> List[Subfield]:
    return [Subfield(c, str(v)) for c, v in pares if v not in (None, "")]


def _campo(tag: str, ind: str, *pares: Tuple[str, Optional[str]]) -> Optional[Field]:
    subcampos = _sf(*pares)
    if not subcampos:
        return None
    return Field(tag=tag, indicators=Indicators(ind[0], ind[1]), subfields=subcampos)


def para_marc(registro: Dict[str, Any]) -> Record:
    tipo = registro.get("tipo") or ""
    ano = (registro.get("ano") or "")[:4]
    registro_marc = Record(force_utf8=True)

    # Leader: texto (a); parte de periódico (b), parte de monografia (a) ou monografia (m);
    # UTF-8 (a); nível mínimo (7); sem pontuação ISBD (c).
    nivel = "b" if tipo in ("journal-article", "proceedings-article") else "a" if tipo in TIPOS_PARTE else "m"
    leader = list(registro_marc.leader)
    leader[5], leader[6], leader[7], leader[9], leader[17], leader[18] = "n", "a", nivel, "a", "7", "c"
    registro_marc.leader = "".join(leader)

    # 008 (livros): data de entrada, ano, idioma, fonte da catalogação "d" (outra).
    f008 = "".join([
        f"{date.today():%y%m%d}",                    # 00-05 data de entrada
        "s",                                          # 06 tipo de data
        ano if len(ano) == 4 else "uuuu",             # 07-10 data 1
        "    ",                                       # 11-14 data 2
        "xx ",                                        # 15-17 local de publicação (desconhecido)
        "    ",                                       # 18-21 ilustrações
        " ",                                          # 22 público-alvo
        "o" if registro.get("doi") else " ",          # 23 forma do item (o = online)
        "m   " if tipo == "dissertation" else "    ", # 24-27 natureza do conteúdo
        " ",                                          # 28 publicação governamental
        "1" if tipo == "proceedings-article" else "0",  # 29 publicação de evento
        "0", "0", " ", "0", " ",                      # 30-34
        _idioma_marc(registro),                       # 35-37 idioma
        " ", "d",                                     # 38-39 (d = outra fonte)
    ])
    registro_marc.add_field(Field(tag="008", data=f008))

    campos: List[Optional[Field]] = []
    for isbn in _lista(registro.get("isbn")):
        campos.append(_campo("020", "  ", ("a", re.sub(r"[^0-9Xx]", "", isbn))))
    if registro.get("doi"):
        campos.append(_campo("024", "7 ", ("a", registro["doi"]), ("2", "doi")))

    autores = pessoas(registro, "author")
    editores = pessoas(registro, "editor")
    if autores:
        campos.append(_campo("100", "1 ", ("a", nome_invertido(autores[0])), ("e", "autor")))
    if len(autores) > 3:
        responsabilidade = f"{nome_direto(autores[0])} [et al.]"
    else:
        responsabilidade = "; ".join(nome_direto(p) for p in autores) or None
    campos.append(_campo("245", ("1" if autores else "0") + "0",
                         ("a", registro.get("titulo") or "[Sem título]"), ("b", registro.get("subtitulo")),
                         ("c", responsabilidade)))
    if registro.get("edicao") and not str(registro["edicao"]).endswith("edições"):
        campos.append(_campo("250", "  ", ("a", f"{registro['edicao']}. ed.")))

    editora = registro.get("instituicao") if tipo == "dissertation" else registro.get("editora")
    campos.append(_campo("264", " 1", ("a", _lista(registro.get("local"))[0] if registro.get("local") else None),
                         ("b", _lista(editora)[0] if editora else None), ("c", ano or None)))

    if tipo in TIPOS_LIVRO or (registro.get("fonte") == "Open Library"):
        paginas = registro.get("paginas")
        if paginas and str(paginas).isdigit():
            campos.append(_campo("300", "  ", ("a", f"{paginas} p.")))
    campos.append(_campo("336", "  ", ("a", "texto"), ("b", "txt"), ("2", "rdacontent")))
    if registro.get("doi"):
        campos.append(_campo("337", "  ", ("a", "computador"), ("b", "c"), ("2", "rdamedia")))
        campos.append(_campo("338", "  ", ("a", "recurso online"), ("b", "cr"), ("2", "rdacarrier")))

    if tipo == "dissertation":
        grau = (registro.get("_bruto") or {}).get("degree")
        campos.append(_campo("502", "  ", ("b", "; ".join(grau) if isinstance(grau, list) else grau),
                             ("c", registro.get("instituicao")), ("d", ano or None)))
    if registro.get("resumo"):
        campos.append(_campo("520", "3 ", ("a", registro["resumo"])))
    for financiador in _lista(registro.get("financiadores")):
        campos.append(_campo("536", "  ", ("a", financiador)))
    for licenca in _lista(registro.get("licenca"))[:1]:
        campos.append(_campo("540", "  ", ("u", licenca)))
    if registro.get("fonte"):
        campos.append(_campo("588", "0 ", ("a", f"Descrição baseada em metadados da {registro['fonte']}, "
                                                f"consultados em {date.today():%d/%m/%Y}.")))
    idioma = _idioma_marc(registro)
    if idioma != "und":
        campos.append(_campo("546", "  ", ("a", {"por": "Texto em português", "eng": "Texto em inglês",
                                                 "spa": "Texto em espanhol"}.get(idioma, f"Idioma: {idioma}"))))
    for assunto in _lista(registro.get("assuntos")):
        campos.append(_campo("653", " 0", ("a", assunto)))
    for p in autores[1:]:
        campos.append(_campo("700", "1 ", ("a", nome_invertido(p)), ("e", "autor")))
    for p in editores:
        campos.append(_campo("700", "1 ", ("a", nome_invertido(p)), ("e", "organizador")))

    # 773: obra de origem (periódico do artigo, livro do capítulo, anais do trabalho).
    if registro.get("periodico_ou_livro") and tipo not in TIPOS_LIVRO:
        partes = [f"v. {registro['volume']}" if registro.get("volume") else None,
                  f"n. {registro['fasciculo']}" if registro.get("fasciculo") else None,
                  f"p. {registro['paginas']}" if registro.get("paginas") else None,
                  ano or None]
        campos.append(_campo("773", "0 ", ("t", _lista(registro["periodico_ou_livro"])[0]),
                             ("g", ", ".join(p for p in partes if p) or None),
                             ("x", _lista(registro.get("issn"))[0] if registro.get("issn") else None),
                             ("z", _lista(registro.get("isbn"))[0] if registro.get("isbn") and tipo in TIPOS_PARTE else None)))
    url = f"https://doi.org/{registro['doi']}" if registro.get("doi") else registro.get("url")
    if url:
        campos.append(_campo("856", "40", ("u", url), ("y", "Acesso ao documento" if registro.get("doi") else "Registro na fonte")))

    for campo in campos:
        if campo is not None:
            registro_marc.add_field(campo)
    return registro_marc


def _validos(registros: Iterable[Dict[str, Any]]) -> List[Dict[str, Any]]:
    return [r for r in registros if r.get("_bruto") and r.get("titulo")]


def marc_iso2709(registros: Iterable[Dict[str, Any]]) -> bytes:
    buffer = io.BytesIO()
    writer = MARCWriter(buffer)
    for r in _validos(registros):
        writer.write(para_marc(r))
    return buffer.getvalue()


def marcxml(registros: Iterable[Dict[str, Any]]) -> bytes:
    buffer = io.BytesIO()
    writer = XMLWriter(buffer)
    for r in _validos(registros):
        writer.write(para_marc(r))
    writer.close(close_fh=False)
    return buffer.getvalue()


def marc_texto(registros: Iterable[Dict[str, Any]]) -> str:
    """Formato de texto do MarcEdit (.mrk): =245  10$aTítulo$bSubtítulo."""
    blocos = []
    for r in _validos(registros):
        rec = para_marc(r)
        leader = str(rec.leader)
        leader = "00000" + leader[5:12] + "00000" + leader[17:]  # tamanho e base calculados na conversão
        linhas = [f"=LDR  {leader.replace(' ', chr(92))}"]
        for f in rec.get_fields():
            if f.is_control_field():
                linhas.append(f"={f.tag}  {f.data.replace(' ', chr(92))}")
            else:
                ind = "".join(i if i != " " else "\\" for i in f.indicators)
                linhas.append(f"={f.tag}  {ind}" + "".join(f"${s.code}{s.value}" for s in f.subfields))
        blocos.append("\n".join(linhas))
    return "\n\n".join(blocos) + ("\n" if blocos else "")


# ----------------------------------------------------------- Dublin Core ---
def para_dublin_core(registro: Dict[str, Any]) -> List[Tuple[str, str]]:
    """Pares (elemento, valor) do Dublin Core simples (15 elementos)."""
    dc: List[Tuple[str, str]] = [("title", _titulo_completo(registro))]
    dc += [("creator", nome_invertido(p)) for p in pessoas(registro, "author")]
    dc += [("contributor", nome_invertido(p)) for p in pessoas(registro, "editor")]
    dc += [("subject", s) for s in _lista(registro.get("assuntos"))]
    if registro.get("resumo"):
        dc.append(("description", registro["resumo"]))
    editora = registro.get("instituicao") if registro.get("tipo") == "dissertation" else registro.get("editora")
    dc += [("publisher", e) for e in _lista(editora)[:1]]
    if registro.get("data_publicacao") or registro.get("ano"):
        dc.append(("date", str(registro.get("data_publicacao") or registro.get("ano"))))
    dc.append(("type", "Text"))
    if registro.get("tipo"):
        dc.append(("type", TIPOS_DC.get(registro["tipo"], registro["tipo"])))
    if registro.get("doi"):
        dc.append(("identifier", f"https://doi.org/{registro['doi']}"))
    elif registro.get("url"):
        dc.append(("identifier", registro["url"]))
    dc += [("identifier", f"ISBN {i}") for i in _lista(registro.get("isbn"))]
    if registro.get("periodico_ou_livro") and registro.get("tipo") not in TIPOS_LIVRO:
        partes = [_lista(registro["periodico_ou_livro"])[0],
                  f"v. {registro['volume']}" if registro.get("volume") else None,
                  f"n. {registro['fasciculo']}" if registro.get("fasciculo") else None,
                  f"p. {registro['paginas']}" if registro.get("paginas") else None,
                  str(registro["ano"]) if registro.get("ano") else None]
        dc.append(("source", ", ".join(p for p in partes if p)))
        dc += [("source", f"ISSN {i}") for i in _lista(registro.get("issn"))]
    idioma = _idioma_marc(registro)
    if idioma != "und":
        dc.append(("language", idioma))
    dc += [("rights", l) for l in _lista(registro.get("licenca"))]
    return dc


def dublin_core_xml(registros: Iterable[Dict[str, Any]]) -> str:
    """Coleção de registros oai_dc."""
    partes = ['<?xml version="1.0" encoding="UTF-8"?>',
              '<collection xmlns:oai_dc="http://www.openarchives.org/OAI/2.0/oai_dc/"'
              ' xmlns:dc="http://purl.org/dc/elements/1.1/"'
              ' xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">']
    for r in _validos(registros):
        partes.append('  <oai_dc:dc xsi:schemaLocation="http://www.openarchives.org/OAI/2.0/oai_dc/ '
                      'http://www.openarchives.org/OAI/2.0/oai_dc.xsd">')
        partes += [f"    <dc:{el}>{escape(v)}</dc:{el}>" for el, v in para_dublin_core(r)]
        partes.append("  </oai_dc:dc>")
    partes.append("</collection>")
    return "\n".join(partes) + "\n"


def dublin_core_texto(registros: Iterable[Dict[str, Any]]) -> str:
    blocos = ["\n".join(f"dc.{el}: {v}" for el, v in para_dublin_core(r)) for r in _validos(registros)]
    return "\n\n".join(blocos) + ("\n" if blocos else "")
