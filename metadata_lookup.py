"""Busca de metadados de uma obra por DOI ou ISBN.

Fontes:
  * Crossref (/works/{doi} e /works?filter=isbn:...): artigos, livros e capítulos
    que têm DOI registrado na Crossref.
  * Open Library (openlibrary.org): alternativa para ISBN de livros sem DOI na
    Crossref (caso comum em editoras brasileiras).

Todas as funções devolvem dicionários "planos" (um valor por campo), prontos
para tabela/CSV, além do registro bruto da fonte em "_bruto".
"""
from __future__ import annotations

import html
import re
import time
from typing import Any, Dict, List, Optional, Tuple

import requests

from crossref_client import WORKS_API_URL, build_headers

OPENLIBRARY_URL = "https://openlibrary.org/api/books"
MAX_TENTATIVAS = 4

_DOI_RE = re.compile(r"10\.\d{4,9}/\S+", re.IGNORECASE)


# ----------------------------------------------------------- Identificadores --
def normalizar_doi(texto: str) -> Optional[str]:
    """Extrai o DOI de 'https://doi.org/10.x/y', 'doi:10.x/y' ou '10.x/y'."""
    m = _DOI_RE.search(texto.strip())
    if not m:
        return None
    return m.group(0).rstrip(".,;)]}>\"'").lower()


def _isbn10_valido(d: str) -> bool:
    if not re.fullmatch(r"\d{9}[\dX]", d):
        return False
    total = sum((10 - i) * (10 if c == "X" else int(c)) for i, c in enumerate(d))
    return total % 11 == 0


def _isbn13_valido(d: str) -> bool:
    if not re.fullmatch(r"\d{13}", d):
        return False
    total = sum(int(c) * (1 if i % 2 == 0 else 3) for i, c in enumerate(d))
    return total % 10 == 0


def isbn10_para_13(isbn10: str) -> str:
    base = "978" + isbn10[:9]
    soma = sum(int(c) * (1 if i % 2 == 0 else 3) for i, c in enumerate(base))
    return base + str((10 - soma % 10) % 10)


def isbn13_para_10(isbn13: str) -> Optional[str]:
    if not isbn13.startswith("978"):
        return None  # ISBN 979 não tem equivalente de 10 dígitos
    base = isbn13[3:12]
    soma = sum((10 - i) * int(c) for i, c in enumerate(base))
    dv = (11 - soma % 11) % 11
    return base + ("X" if dv == 10 else str(dv))


def normalizar_isbn(texto: str) -> Optional[str]:
    """Devolve o ISBN-13 (só dígitos) se o texto for um ISBN-10 ou 13 válido."""
    d = re.sub(r"[^0-9Xx]", "", texto.replace("ISBN", "").replace("isbn", "")).upper()
    if _isbn13_valido(d):
        return d
    if _isbn10_valido(d):
        return isbn10_para_13(d)
    return None


def identificar(texto: str) -> Tuple[str, Optional[str]]:
    """Classifica uma linha digitada: ('doi', doi), ('isbn', isbn13) ou ('invalido', None)."""
    doi = normalizar_doi(texto)
    if doi:
        return "doi", doi
    isbn = normalizar_isbn(texto)
    if isbn:
        return "isbn", isbn
    return "invalido", None


# ------------------------------------------------------------------- HTTP ---
def _get(url: str, *, params: Optional[Dict[str, Any]] = None, headers: Optional[Dict[str, str]] = None,
         timeout: float = 20.0) -> requests.Response:
    """GET com nova tentativa quando a API responde 429 (limite de requisições)."""
    for tentativa in range(MAX_TENTATIVAS):
        resp = requests.get(url, params=params, headers=headers, timeout=timeout)
        if resp.status_code != 429 or tentativa == MAX_TENTATIVAS - 1:
            return resp
        espera = resp.headers.get("Retry-After", "")
        time.sleep(min(float(espera) if espera.replace(".", "", 1).isdigit() else 2 ** tentativa, 10))
    return resp


# ------------------------------------------------------------- Crossref ---
def _data_crossref(item: Dict[str, Any], *chaves: str) -> Optional[str]:
    for chave in chaves:
        partes = (item.get(chave) or {}).get("date-parts") or [[]]
        partes = [p for p in partes[0] if p is not None]
        if partes:
            return "-".join(f"{p:02d}" if i else str(p) for i, p in enumerate(partes))
    return None


def _pessoas(lista: Optional[List[Dict[str, Any]]]) -> str:
    nomes = []
    for p in lista or []:
        nome = " ".join(filter(None, [p.get("given"), p.get("family")])) or p.get("name")
        if nome:
            nomes.append(nome)
    return "; ".join(nomes)


def _limpar_resumo(texto: Optional[str]) -> Optional[str]:
    """Remove as marcações JATS (<jats:p> etc.) que a Crossref usa nos resumos."""
    if not texto:
        return None
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", texto)).split()) or None


def flatten_crossref(item: Dict[str, Any]) -> Dict[str, Any]:
    """Metadados completos de um registro Crossref, um valor por campo."""
    isbns = item.get("ISBN") or [
        i.get("value") for i in item.get("isbn-type") or [] if i.get("value")
    ]
    return {
        "fonte": "Crossref",
        "doi": item.get("DOI"),
        "titulo": "; ".join(item.get("title") or []) or None,
        "subtitulo": "; ".join(item.get("subtitle") or []) or None,
        "tipo": item.get("type"),
        "autores": _pessoas(item.get("author")) or None,
        "editores": _pessoas(item.get("editor")) or None,
        "ano": (_data_crossref(item, "issued", "published") or "")[:4] or None,
        "data_publicacao": _data_crossref(item, "published-print", "published-online", "issued"),
        "periodico_ou_livro": "; ".join(item.get("container-title") or []) or None,
        "volume": item.get("volume"),
        "fasciculo": item.get("issue"),
        "paginas": item.get("page"),
        "edicao": item.get("edition-number"),
        "editora": item.get("publisher"),
        "local": item.get("publisher-location"),
        "issn": "; ".join(item.get("ISSN") or []) or None,
        "isbn": "; ".join(isbns) or None,
        "idioma": item.get("language"),
        "assuntos": "; ".join(item.get("subject") or []) or None,
        "resumo": _limpar_resumo(item.get("abstract")),
        "licenca": "; ".join(lic.get("URL", "") for lic in item.get("license") or []) or None,
        "financiadores": "; ".join(f.get("name", "") for f in item.get("funder") or []) or None,
        "citacoes": item.get("is-referenced-by-count"),
        "referencias": item.get("references-count", item.get("reference-count")),
        "url": item.get("URL") or (f"https://doi.org/{item['DOI']}" if item.get("DOI") else None),
        "_bruto": item,
    }


def crossref_por_doi(doi: str, *, mailto: Optional[str] = None, timeout: float = 20.0) -> Optional[Dict[str, Any]]:
    resp = _get(f"{WORKS_API_URL}/{doi}", headers=build_headers(mailto), timeout=timeout)
    if resp.status_code == 404:
        return None
    resp.raise_for_status()
    return resp.json().get("message")


def crossref_por_isbn(isbn13: str, *, mailto: Optional[str] = None, timeout: float = 20.0) -> List[Dict[str, Any]]:
    """Livros/capítulos com esse ISBN. A Crossref só aceita o ISBN sem hífens;
    por isso tenta o ISBN-13 e, se não achar, o ISBN-10 equivalente."""
    candidatos = [isbn13] + [i for i in [isbn13_para_10(isbn13)] if i]
    for isbn in candidatos:
        resp = _get(WORKS_API_URL, params={"filter": f"isbn:{isbn}", "rows": 20},
                    headers=build_headers(mailto), timeout=timeout)
        resp.raise_for_status()
        itens = resp.json().get("message", {}).get("items", [])
        if itens:
            # O livro inteiro vem antes dos capítulos.
            ordem = {"book": 0, "monograph": 0, "edited-book": 0, "reference-book": 0}
            return sorted(itens, key=lambda i: ordem.get(i.get("type"), 1))
    return []


def crossref_bibtex(doi: str, *, mailto: Optional[str] = None, timeout: float = 20.0) -> Optional[str]:
    """Referência em BibTeX gerada pela própria Crossref."""
    resp = _get(f"{WORKS_API_URL}/{doi}/transform/application/x-bibtex",
                headers=build_headers(mailto), timeout=timeout)
    if resp.status_code != 200:
        return None
    resp.encoding = "utf-8"
    return resp.text.strip() or None


# ---------------------------------------------------------- Open Library ---
def flatten_openlibrary(dados: Dict[str, Any], isbn13: str) -> Dict[str, Any]:
    ident = dados.get("identifiers") or {}
    isbns = sorted(set((ident.get("isbn_13") or []) + (ident.get("isbn_10") or []))) or [isbn13]
    return {
        "fonte": "Open Library",
        "doi": None,
        "titulo": dados.get("title"),
        "subtitulo": dados.get("subtitle"),
        "tipo": "book",
        "autores": "; ".join(a.get("name", "") for a in dados.get("authors") or []) or None,
        "editores": None,
        "ano": (re.search(r"\d{4}", dados.get("publish_date") or "") or [None])[0],
        "data_publicacao": dados.get("publish_date"),
        "periodico_ou_livro": None,
        "volume": None,
        "fasciculo": None,
        "paginas": str(dados.get("number_of_pages") or dados.get("pagination") or "") or None,
        "edicao": None,
        "editora": "; ".join(p.get("name", "") for p in dados.get("publishers") or []) or None,
        "local": "; ".join(p.get("name", "") for p in dados.get("publish_places") or []) or None,
        "issn": None,
        "isbn": "; ".join(isbns),
        "idioma": None,
        "assuntos": "; ".join(s.get("name", "") for s in (dados.get("subjects") or [])[:15]) or None,
        "resumo": None,
        "licenca": None,
        "financiadores": None,
        "citacoes": None,
        "referencias": None,
        "url": dados.get("url"),
        "_bruto": dados,
    }


def openlibrary_por_isbn(isbn13: str, *, timeout: float = 20.0) -> Optional[Dict[str, Any]]:
    candidatos = [isbn13] + [i for i in [isbn13_para_10(isbn13)] if i]
    chaves = ",".join(f"ISBN:{i}" for i in candidatos)
    resp = _get(OPENLIBRARY_URL, params={"bibkeys": chaves, "format": "json", "jscmd": "data"},
                timeout=timeout)
    resp.raise_for_status()
    dados = resp.json()
    for i in candidatos:
        if dados.get(f"ISBN:{i}"):
            return dados[f"ISBN:{i}"]
    return None


# ------------------------------------------------------------- Entrada única --
def buscar_metadados(texto: str, *, mailto: Optional[str] = None, timeout: float = 20.0,
                     usar_openlibrary: bool = True) -> List[Dict[str, Any]]:
    """Busca uma linha digitada (DOI ou ISBN) e devolve uma lista de registros
    planos. Sempre há ao menos um registro; o campo "status" diz o que houve."""
    tipo, ident = identificar(texto)
    base = {"entrada": texto.strip(), "tipo_entrada": tipo.upper() if ident else "-"}

    if tipo == "invalido":
        return [{**base, "status": "Não é um DOI nem um ISBN válido"}]

    try:
        if tipo == "doi":
            item = crossref_por_doi(ident, mailto=mailto, timeout=timeout)
            if item is None:
                return [{**base, "status": "DOI não encontrado na Crossref"}]
            return [{**base, "status": "Encontrado", **flatten_crossref(item)}]

        itens = crossref_por_isbn(ident, mailto=mailto, timeout=timeout)
        if itens:
            return [{**base, "status": "Encontrado", **flatten_crossref(i)} for i in itens]
        if usar_openlibrary:
            dados = openlibrary_por_isbn(ident, timeout=timeout)
            if dados:
                return [{**base, "status": "Encontrado", **flatten_openlibrary(dados, ident)}]
        return [{**base, "status": "ISBN não encontrado"}]
    except requests.HTTPError as erro:
        codigo = erro.response.status_code if erro.response is not None else "?"
        motivo = " (limite de consultas; tente de novo em alguns segundos)" if codigo == 429 else ""
        return [{**base, "status": f"A API respondeu com erro {codigo}{motivo}"}]
    except requests.RequestException as erro:
        return [{**base, "status": f"Erro de rede: {erro.__class__.__name__}"}]
