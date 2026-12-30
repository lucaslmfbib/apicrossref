#!/usr/bin/env python3
"""Interface Streamlit para consultas e análise da API Crossref."""

from __future__ import annotations

from collections import Counter
import csv
import html
import io
import json
import re
from typing import Any, Dict, List, Optional

import altair as alt
import pandas as pd
import requests
import streamlit as st

import bibliometric as bib

from catalog_export import dublin_core_texto, dublin_core_xml, marc_iso2709, marc_texto, marcxml
from crossref_client import get_works, normalize_item
from metadata_lookup import (
    TIPOS_OBRA,
    flatten_crossref,
    buscar_metadados,
    crossref_bibtex,
    crossref_por_titulo,
    crossref_revistas,
    openlibrary_por_titulo,
)

WORKS_ENDPOINT = "https://api.crossref.org/works"
DOCS_URL = "https://api.crossref.org"
DEFAULT_SELECT = (
    "DOI,title,issued,type,publisher,container-title,author,"
    "references-count,is-referenced-by-count,subject,abstract,license"
)
DEFAULT_FILTERS = "type=journal-article\nhas-references=true"

STOPWORDS = {
    "a",
    "an",
    "and",
    "as",
    "at",
    "by",
    "com",
    "da",
    "das",
    "de",
    "del",
    "do",
    "dos",
    "e",
    "em",
    "et",
    "for",
    "from",
    "in",
    "is",
    "na",
    "nas",
    "no",
    "nos",
    "of",
    "on",
    "or",
    "para",
    "por",
    "the",
    "to",
    "um",
    "uma",
    "with",
}


def inject_styles() -> None:
    """Aplica identidade visual da página."""
    st.markdown(
        """
        <style>
        :root {
            --brand: #0b6e4f;
            --accent: #dcefe7;
            --ink: #0f2a21;
            --panel: #f7fbf9;
        }

        .main .block-container {
            padding-top: 1.2rem;
            padding-bottom: 2.5rem;
        }

        .hero {
            background: radial-gradient(circle at top right, #d7efe4 0%, #eaf5f0 38%, #f6fbf8 100%);
            border: 1px solid #d9ebe3;
            border-radius: 18px;
            padding: 1.05rem 1.2rem;
            margin-bottom: 1.1rem;
        }

        .hero h1 {
            color: var(--ink);
            font-size: 1.65rem;
            margin: 0 0 0.3rem 0;
            line-height: 1.2;
        }

        .hero p {
            color: #335348;
            margin: 0;
        }

        .hero-links {
            display: flex;
            flex-wrap: wrap;
            gap: 0.55rem;
            margin-bottom: 0.75rem;
        }

        .hero-links a {
            text-decoration: none;
            background: #ffffff;
            border: 1px solid #cfe4da;
            color: #1f4c3d;
            border-radius: 999px;
            padding: 0.22rem 0.72rem;
            font-size: 0.83rem;
        }

        .hero-links a:hover {
            background: #edf7f2;
        }

        .pill {
            display: inline-block;
            background: #eef7f2;
            border: 1px solid #d2e8dc;
            color: #285041;
            border-radius: 999px;
            padding: 0.2rem 0.6rem;
            font-size: 0.8rem;
            margin-right: 0.35rem;
            margin-top: 0.35rem;
        }

        .author-signature {
            margin-bottom: 0.72rem;
            color: #21483a;
            font-weight: 600;
        }

        div[data-testid="stMetric"] {
            background: var(--panel);
            border: 1px solid #d9ebe3;
            border-radius: 14px;
            padding: 0.5rem 0.7rem;
        }

        /* Abas como botões: com borda, fundo e destaque na selecionada. */
        div[data-testid="stTabs"] [role="tablist"] {
            gap: 0.5rem;
            flex-wrap: wrap;
            padding: 0.2rem 0 0.6rem 0;
        }

        div[data-testid="stTab"] {
            background: #ffffff;
            border: 1px solid #c9e0d5;
            border-radius: 999px;
            padding: 0.42rem 1rem;
            height: auto;
            box-shadow: 0 1px 2px rgba(15, 42, 33, 0.06);
            transition: background 0.15s ease, border-color 0.15s ease, box-shadow 0.15s ease;
        }

        div[data-testid="stTab"] p {
            color: #1f4c3d;
            font-weight: 600;
            font-size: 0.92rem;
        }

        div[data-testid="stTab"]:hover {
            background: #edf7f2;
            border-color: var(--brand);
            box-shadow: 0 2px 6px rgba(11, 110, 79, 0.15);
        }

        div[data-testid="stTab"][aria-selected="true"] {
            background: var(--brand);
            border-color: var(--brand);
            box-shadow: 0 2px 8px rgba(11, 110, 79, 0.28);
        }

        div[data-testid="stTab"][aria-selected="true"] p {
            color: #ffffff;
        }

        div[data-testid="stTab"]:focus-visible {
            outline: 2px solid var(--brand);
            outline-offset: 2px;
        }

        div[data-testid="stTabs"] .react-aria-SelectionIndicator {
            display: none;
        }
        </style>
        """,
        unsafe_allow_html=True,
    )


def parse_filters(raw_filters: str) -> Dict[str, str]:
    """Converte texto com filtros (um key=value por linha) em dicionário."""
    parsed: Dict[str, str] = {}
    for line in raw_filters.splitlines():
        cleaned = line.strip()
        if not cleaned:
            continue
        if "=" not in cleaned:
            raise ValueError(f"Filtro inválido '{cleaned}'. Use key=value.")
        key, value = cleaned.split("=", 1)
        key = key.strip()
        value = value.strip()
        if not key or not value:
            raise ValueError(f"Filtro inválido '{cleaned}'. Use key=value.")
        parsed[key] = value
    return parsed


def parse_select(raw_select: str) -> List[str]:
    """Converte campos select separados por vírgula em lista."""
    if not raw_select.strip():
        return []
    return [field.strip() for field in raw_select.split(",") if field.strip()]


def extract_api_error_message(js: Dict[str, Any], fallback: str) -> str:
    """Extrai mensagem amigável de erro retornada pela API."""
    message = js.get("message")
    if isinstance(message, list):
        parts: List[str] = []
        for entry in message:
            if isinstance(entry, dict):
                value = entry.get("value")
                text = entry.get("message")
                if value and text:
                    parts.append(f"{value}: {text}")
                elif text:
                    parts.append(str(text))
        if parts:
            return " | ".join(parts)
    if isinstance(message, str):
        return message
    return fallback


def get_reference_count(item: Dict[str, Any]) -> Optional[int]:
    """Compatibiliza nomes de campo de referências no retorno da API."""
    value = item.get("reference-count")
    if isinstance(value, int):
        return value
    value = item.get("references-count")
    if isinstance(value, int):
        return value
    return None


def rows_to_csv(rows: List[Dict[str, Any]]) -> str:
    """Converte lista de dicts para CSV em memória."""
    if not rows:
        return ""

    output = io.StringIO()
    writer = csv.DictWriter(output, fieldnames=list(rows[0].keys()))
    writer.writeheader()
    writer.writerows(rows)
    return output.getvalue()


def dataframe_to_parquet_bytes(df: pd.DataFrame) -> bytes:
    """Converte DataFrame para Parquet em memória."""
    buffer = io.BytesIO()
    df.to_parquet(buffer, index=False)
    return buffer.getvalue()


def get_year(item: Dict[str, Any]) -> Optional[int]:
    """Extrai ano de publicação."""
    year = item.get("issued", {}).get("date-parts", [[None]])[0][0]
    if isinstance(year, int):
        return year
    return None


def get_authors(item: Dict[str, Any]) -> List[str]:
    """Extrai nomes completos dos autores."""
    authors: List[str] = []
    for author in item.get("author", []) or []:
        full_name = " ".join(filter(None, [author.get("given"), author.get("family")])).strip()
        if full_name:
            authors.append(full_name)
    return authors


def get_title(item: Dict[str, Any]) -> str:
    """Extrai o primeiro título do registro."""
    titles = item.get("title", []) or []
    return html.unescape(titles[0]) if titles else ""


def tokenize_title(title: str) -> List[str]:
    """Tokeniza títulos para análise de frequência de termos."""
    tokens = re.findall(r"[a-zA-ZÀ-ÖØ-öø-ÿ0-9]+", title.lower())
    cleaned: List[str] = []
    for token in tokens:
        if token in STOPWORDS:
            continue
        if len(token) < 3:
            continue
        if token.isdigit():
            continue
        cleaned.append(token)
    return cleaned


def counter_to_df(counter: Counter[str], label_col: str, value_col: str, top_n: int) -> pd.DataFrame:
    """Transforma Counter em DataFrame ordenado para tabela/gráfico."""
    if not counter:
        return pd.DataFrame(columns=[label_col, value_col])

    rows = [{label_col: key, value_col: value} for key, value in counter.most_common(top_n)]
    return pd.DataFrame(rows)


def get_top_authors(items: List[Dict[str, Any]], top_n: int) -> pd.DataFrame:
    """Retorna autores mais frequentes."""
    counter: Counter[str] = Counter()
    for item in items:
        counter.update(get_authors(item))
    return counter_to_df(counter, "autor", "frequencia", top_n)


def get_top_title_terms(items: List[Dict[str, Any]], top_n: int) -> pd.DataFrame:
    """Retorna termos mais frequentes nos títulos."""
    counter: Counter[str] = Counter()
    for item in items:
        counter.update(tokenize_title(get_title(item)))
    return counter_to_df(counter, "termo", "frequencia", top_n)


def get_year_distribution(items: List[Dict[str, Any]]) -> pd.DataFrame:
    """Retorna distribuição por ano."""
    counter: Counter[int] = Counter()
    for item in items:
        year = get_year(item)
        if year is not None:
            counter[year] += 1

    if not counter:
        return pd.DataFrame(columns=["ano", "publicacoes"])

    rows = [{"ano": year, "publicacoes": count} for year, count in sorted(counter.items())]
    return pd.DataFrame(rows)


def get_type_distribution(items: List[Dict[str, Any]], top_n: int) -> pd.DataFrame:
    """Retorna distribuição por tipo de documento."""
    counter: Counter[str] = Counter()
    for item in items:
        item_type = item.get("type")
        if isinstance(item_type, str) and item_type.strip():
            counter[item_type.strip()] += 1
    return counter_to_df(counter, "tipo", "quantidade", top_n)


def get_publisher_distribution(items: List[Dict[str, Any]], top_n: int) -> pd.DataFrame:
    """Retorna distribuição por editora."""
    counter: Counter[str] = Counter()
    for item in items:
        publisher = item.get("publisher")
        if isinstance(publisher, str) and publisher.strip():
            counter[html.unescape(publisher.strip())] += 1
    return counter_to_df(counter, "editora", "quantidade", top_n)


def get_journal_distribution(items: List[Dict[str, Any]], top_n: int) -> pd.DataFrame:
    """Retorna distribuição por periódico (container-title)."""
    counter: Counter[str] = Counter()
    for item in items:
        container_titles = item.get("container-title", []) or []
        if container_titles:
            journal = html.unescape(container_titles[0].strip())
            if journal:
                counter[journal] += 1
    return counter_to_df(counter, "periodico", "quantidade", top_n)


def build_work_summary(
    query: str,
    filters: Dict[str, str],
    items: List[Dict[str, Any]],
    total_results: Any,
) -> Dict[str, Any]:
    """Monta resumo consolidado da consulta."""
    years = [year for year in (get_year(item) for item in items) if year is not None]
    doi_count = len({item.get("DOI") for item in items if item.get("DOI")})
    unique_authors = {author for item in items for author in get_authors(item)}

    languages = Counter(
        item.get("language", "").strip().lower()
        for item in items
        if isinstance(item.get("language"), str) and item.get("language", "").strip()
    )

    publishers = Counter(
        item.get("publisher", "").strip()
        for item in items
        if isinstance(item.get("publisher"), str) and item.get("publisher", "").strip()
    )

    reference_counts = [
        count for item in items for count in [get_reference_count(item)] if count is not None
    ]

    cited_counts = [
        int(item.get("is-referenced-by-count"))
        for item in items
        if isinstance(item.get("is-referenced-by-count"), int)
    ]

    avg_references = round(sum(reference_counts) / len(reference_counts), 2) if reference_counts else None
    avg_citations = round(sum(cited_counts) / len(cited_counts), 2) if cited_counts else None

    top_publisher = publishers.most_common(1)[0] if publishers else None
    top_language = languages.most_common(1)[0] if languages else None

    return {
        "query": query,
        "filters": filters,
        "filters_count": len(filters),
        "returned": len(items),
        "total_results": total_results,
        "doi_count": doi_count,
        "unique_authors_count": len(unique_authors),
        "year_min": min(years) if years else None,
        "year_max": max(years) if years else None,
        "top_publisher": {
            "name": top_publisher[0],
            "count": top_publisher[1],
        }
        if top_publisher
        else None,
        "top_language": {
            "name": top_language[0],
            "count": top_language[1],
        }
        if top_language
        else None,
        "avg_references": avg_references,
        "avg_citations": avg_citations,
    }


def render_api_details(
    *,
    js: Dict[str, Any],
    status: int,
    query_params: Dict[str, Any],
    filters: Dict[str, str],
    timeout: float,
) -> None:
    """Renderiza detalhes técnicos da resposta da API."""
    message = js.get("message", {})
    query_meta = message.get("query", {})

    st.subheader("Informações da API")
    col1, col2 = st.columns(2)

    with col1:
        st.markdown("**Resposta**")
        st.write(f"Endpoint: `{WORKS_ENDPOINT}`")
        st.write(f"Status HTTP: `{status}`")
        st.write(f"Message type: `{js.get('message-type', '-')}`")
        st.write(f"Message version: `{js.get('message-version', '-')}`")
        st.write(f"Items por página: `{message.get('items-per-page', '-')}`")

    with col2:
        st.markdown("**Parâmetros enviados**")
        st.write(f"Timeout: `{timeout}` segundos")
        st.write(f"Estratégia de paginação: `{query_params.get('_strategy', 'offset')}`")
        if query_params.get("_pages_requested") is not None:
            st.write(
                "Páginas (solicitadas/obtidas): "
                f"`{query_params.get('_pages_requested')}/{query_params.get('_pages_retrieved', '-')}`"
            )
        st.write(f"Início da query (start-index): `{query_meta.get('start-index', '-')}`")
        st.write(f"Tamanho da busca (search-terms): `{query_meta.get('search-terms', '-')}`")
        st.write(f"Filtros: `{filters if filters else '-'}`")

    with st.expander("Ver parâmetros em JSON"):
        st.json(query_params)

    with st.expander("Ver resposta bruta da API"):
        st.json(js)


def get_works_paginated(
    *,
    base_params: Dict[str, Any],
    filters: Dict[str, str],
    pages: int,
    timeout: float,
    mailto: Optional[str],
) -> tuple[Dict[str, Any], int, Dict[str, Any]]:
    """Consulta múltiplas páginas via offset e agrega os itens em um único payload."""
    rows = int(base_params.get("rows", 25))
    base_offset = int(base_params.get("offset", 0))
    requested_pages = max(1, int(pages))

    offsets: List[int] = []
    items_all: List[Dict[str, Any]] = []
    first_payload: Optional[Dict[str, Any]] = None
    retrieved_pages = 0

    for idx in range(requested_pages):
        current_offset = base_offset + (idx * rows)
        page_params = dict(base_params)
        page_params["offset"] = current_offset
        offsets.append(current_offset)

        js, status = get_works(
            page_params,
            filters,
            timeout=timeout,
            mailto=mailto,
        )
        if status != 200:
            return (
                js,
                status,
                {
                    "pages_requested": requested_pages,
                    "pages_retrieved": retrieved_pages,
                    "offsets": offsets,
                },
            )

        if first_payload is None:
            first_payload = js

        page_items = js.get("message", {}).get("items", []) or []
        items_all.extend(page_items)
        retrieved_pages += 1

        if len(page_items) < rows:
            break

    if first_payload is None:
        return (
            {},
            500,
            {
                "pages_requested": requested_pages,
                "pages_retrieved": 0,
                "offsets": offsets,
            },
        )

    merged = dict(first_payload)
    merged_message = dict(first_payload.get("message", {}))
    merged_message["items"] = items_all
    merged_message["retrieved-pages"] = retrieved_pages
    merged_message["retrieved-items"] = len(items_all)
    merged["message"] = merged_message

    return (
        merged,
        200,
        {
            "pages_requested": requested_pages,
            "pages_retrieved": retrieved_pages,
            "offsets": offsets,
        },
    )


def get_works_cursor_paginated(
    *,
    base_params: Dict[str, Any],
    filters: Dict[str, str],
    pages: int,
    timeout: float,
    mailto: Optional[str],
) -> tuple[Dict[str, Any], int, Dict[str, Any]]:
    """Consulta múltiplas páginas via cursor e agrega os itens em um único payload."""
    requested_pages = max(1, int(pages))
    current_cursor = "*"
    items_all: List[Dict[str, Any]] = []
    first_payload: Optional[Dict[str, Any]] = None
    retrieved_pages = 0

    for _ in range(requested_pages):
        page_params = dict(base_params)
        page_params.pop("offset", None)
        page_params["cursor"] = current_cursor

        js, status = get_works(
            page_params,
            filters,
            timeout=timeout,
            mailto=mailto,
        )
        if status != 200:
            return (
                js,
                status,
                {
                    "pages_requested": requested_pages,
                    "pages_retrieved": retrieved_pages,
                    "cursor_mode": True,
                },
            )

        if first_payload is None:
            first_payload = js

        message = js.get("message", {})
        page_items = message.get("items", []) or []
        items_all.extend(page_items)
        retrieved_pages += 1

        next_cursor = message.get("next-cursor")
        if not page_items or not next_cursor or next_cursor == current_cursor:
            break
        current_cursor = next_cursor

    if first_payload is None:
        return (
            {},
            500,
            {
                "pages_requested": requested_pages,
                "pages_retrieved": 0,
                "cursor_mode": True,
            },
        )

    merged = dict(first_payload)
    merged_message = dict(first_payload.get("message", {}))
    merged_message["items"] = items_all
    merged_message["retrieved-pages"] = retrieved_pages
    merged_message["retrieved-items"] = len(items_all)
    merged["message"] = merged_message

    return (
        merged,
        200,
        {
            "pages_requested": requested_pages,
            "pages_retrieved": retrieved_pages,
            "cursor_mode": True,
        },
    )


@st.cache_data(ttl=1800, max_entries=25, show_spinner=False)
def _fetch_works_cached(
    *,
    strategy: str,
    base_params_json: str,
    filters_json: str,
    pages: int,
    timeout: float,
    mailto: str,
) -> tuple[Dict[str, Any], int, Dict[str, Any]]:
    """Executa consulta com cache para acelerar buscas repetidas."""
    base_params = json.loads(base_params_json)
    filters = json.loads(filters_json)
    mailto_value = mailto or None

    if strategy == "cursor":
        return get_works_cursor_paginated(
            base_params=base_params,
            filters=filters,
            pages=pages,
            timeout=timeout,
            mailto=mailto_value,
        )

    return get_works_paginated(
        base_params=base_params,
        filters=filters,
        pages=pages,
        timeout=timeout,
        mailto=mailto_value,
    )


def fetch_works(
    *,
    strategy: str,
    base_params: Dict[str, Any],
    filters: Dict[str, str],
    pages: int,
    timeout: float,
    mailto: Optional[str],
) -> tuple[Dict[str, Any], int, Dict[str, Any]]:
    """Wrapper de busca com serialização para cache estável."""
    return _fetch_works_cached(
        strategy=strategy,
        base_params_json=json.dumps(base_params, sort_keys=True, ensure_ascii=False),
        filters_json=json.dumps(filters, sort_keys=True, ensure_ascii=False),
        pages=pages,
        timeout=timeout,
        mailto=mailto or "",
    )


def render_query_results(
    *,
    query: str,
    filters: Dict[str, str],
    params: Dict[str, Any],
    js: Dict[str, Any],
    status: int,
    timeout: float,
    top_authors_n: int,
    top_terms_n: int,
    table_preview_rows: int,
) -> None:
    """Renderiza painel completo da consulta por query."""
    message = js.get("message", {})
    items = message.get("items", [])
    normalized = [normalize_item(item) for item in items]
    normalized_df = pd.DataFrame(normalized)

    total_results = message.get("total-results", "?")
    summary = build_work_summary(query, filters, items, total_results)

    year_df = get_year_distribution(items)
    type_df = get_type_distribution(items, top_n=10)
    publisher_df = get_publisher_distribution(items, top_n=10)
    journal_df = get_journal_distribution(items, top_n=10)
    top_authors_df = get_top_authors(items, top_n=top_authors_n)
    top_terms_df = get_top_title_terms(items, top_n=top_terms_n)

    st.success(f"Consulta executada com sucesso. {len(items)} item(ns) retornado(s).")
    retrieved_pages = message.get("retrieved-pages")
    if retrieved_pages is not None:
        st.caption(f"Coleta agregada em {retrieved_pages} página(s).")
    st.subheader("Resumo do trabalho")

    col1, col2, col3, col4, col5 = st.columns(5)
    col1.metric("Itens retornados", summary["returned"])
    col2.metric("Total na API", summary["total_results"])
    col3.metric("DOIs únicos", summary["doi_count"])
    col4.metric("Autores únicos", summary["unique_authors_count"])
    col5.metric("Qtd. filtros", summary["filters_count"])

    if summary["year_min"] is not None and summary["year_max"] is not None:
        st.write(f"Faixa de anos da amostra atual: **{summary['year_min']} - {summary['year_max']}**")

    notes = []
    if summary["top_publisher"]:
        notes.append(
            f"Editora mais frequente: **{summary['top_publisher']['name']}** "
            f"({summary['top_publisher']['count']} registro(s))"
        )
    if summary["top_language"]:
        notes.append(
            f"Idioma mais frequente: **{summary['top_language']['name']}** "
            f"({summary['top_language']['count']} registro(s))"
        )
    if summary["avg_references"] is not None:
        notes.append(f"Média de referências por item: **{summary['avg_references']}**")
    if summary["avg_citations"] is not None:
        notes.append(f"Média de citações recebidas (`is-referenced-by-count`): **{summary['avg_citations']}**")

    if notes:
        for note in notes:
            st.write(f"- {note}")

    st.subheader("Gráficos")

    chart_col1, chart_col2 = st.columns(2)
    with chart_col1:
        st.markdown("**Publicações por ano**")
        if not year_df.empty:
            st.line_chart(year_df.set_index("ano")["publicacoes"], height=260)
        else:
            st.info("Sem dados de ano para construir o gráfico.")

    with chart_col2:
        st.markdown("**Distribuição por tipo de documento**")
        if not type_df.empty:
            st.bar_chart(type_df.set_index("tipo")["quantidade"], height=260)
        else:
            st.info("Sem dados de tipo para construir o gráfico.")

    chart_col3, chart_col4 = st.columns(2)
    with chart_col3:
        st.markdown("**Autores mais frequentes**")
        if not top_authors_df.empty:
            st.bar_chart(top_authors_df.set_index("autor")["frequencia"], height=260)
            st.dataframe(top_authors_df, use_container_width=True, hide_index=True)
        else:
            st.info("Sem autores suficientes para análise.")

    with chart_col4:
        st.markdown("**Termos mais frequentes nos títulos**")
        if not top_terms_df.empty:
            st.bar_chart(top_terms_df.set_index("termo")["frequencia"], height=260)
            st.dataframe(top_terms_df, use_container_width=True, hide_index=True)
        else:
            st.info("Sem termos suficientes para análise.")

    dist_col1, dist_col2 = st.columns(2)
    with dist_col1:
        st.markdown("**Editoras mais frequentes**")
        if not publisher_df.empty:
            st.bar_chart(publisher_df.set_index("editora")["quantidade"], height=260)
            st.dataframe(publisher_df, use_container_width=True, hide_index=True)
        else:
            st.info("Sem dados de editora para análise.")

    with dist_col2:
        st.markdown("**Periódicos mais frequentes**")
        if not journal_df.empty:
            st.bar_chart(journal_df.set_index("periodico")["quantidade"], height=260)
            st.dataframe(journal_df, use_container_width=True, hide_index=True)
        else:
            st.info("Sem dados de periódico para análise.")

    st.subheader("Análise bibliométrica")
    render_analise_bibliometrica([flatten_crossref(item) for item in items], chave="query", busca=query)

    st.subheader("Resultados detalhados")
    if not normalized_df.empty:
        if len(normalized_df) > table_preview_rows:
            st.caption(
                f"Mostrando prévia com {table_preview_rows} de {len(normalized_df)} linhas "
                "(visualização completa pode ficar lenta)."
            )
            st.dataframe(normalized_df.head(table_preview_rows), use_container_width=True)
            if st.checkbox(
                "Exibir tabela completa (pode ficar lento)",
                value=False,
                key="show_full_results_table",
            ):
                st.dataframe(normalized_df, use_container_width=True)
        else:
            st.dataframe(normalized_df, use_container_width=True)
    else:
        st.info("Sem itens para exibir na tabela normalizada.")

    summary_payload = {
        "summary": summary,
        "top_authors": top_authors_df.to_dict(orient="records"),
        "top_terms": top_terms_df.to_dict(orient="records"),
        "types": type_df.to_dict(orient="records"),
        "publishers": publisher_df.to_dict(orient="records"),
        "journals": journal_df.to_dict(orient="records"),
        "years": year_df.to_dict(orient="records"),
    }

    csv_content = normalized_df.to_csv(index=False) if not normalized_df.empty else ""
    parquet_content = b""
    parquet_error = None
    if not normalized_df.empty:
        try:
            parquet_content = dataframe_to_parquet_bytes(normalized_df)
        except Exception as error:  # noqa: BLE001
            parquet_error = str(error)

    down_col1, down_col2, down_col3, down_col4 = st.columns(4)
    with down_col1:
        st.download_button(
            label="Baixar resposta JSON",
            data=json.dumps(js, ensure_ascii=False, indent=2),
            file_name="crossref_query.json",
            mime="application/json",
            use_container_width=True,
        )
    with down_col2:
        st.download_button(
            label="Baixar tabela CSV",
            data=csv_content,
            file_name="crossref_query.csv",
            mime="text/csv",
            disabled=not bool(csv_content),
            use_container_width=True,
        )
    with down_col3:
        st.download_button(
            label="Baixar resumo JSON",
            data=json.dumps(summary_payload, ensure_ascii=False, indent=2),
            file_name="crossref_summary.json",
            mime="application/json",
            use_container_width=True,
        )
    with down_col4:
        st.download_button(
            label="Baixar tabela Parquet",
            data=parquet_content,
            file_name="crossref_query.parquet",
            mime="application/octet-stream",
            disabled=not bool(parquet_content),
            use_container_width=True,
        )
        if parquet_error:
            st.caption(f"Parquet indisponível: {parquet_error}")

    render_api_details(js=js, status=status, query_params=params, filters=filters, timeout=timeout)


# ------------------------------------------------------ Análise bibliométrica --
COR_GRAFICO = "#2e7d5b"


def _barras(df: pd.DataFrame, categoria: str, valor: str, altura_linha: int = 22) -> None:
    if df.empty:
        st.caption("Sem dados suficientes.")
        return
    grafico = (
        alt.Chart(df)
        .mark_bar(color=COR_GRAFICO, cornerRadiusEnd=3)
        .encode(
            x=alt.X(f"{valor}:Q", title=valor),
            y=alt.Y(f"{categoria}:N", sort="-x", title=None, axis=alt.Axis(labelLimit=260)),
            tooltip=list(df.columns),
        )
        .properties(height=max(120, altura_linha * len(df) + 20))
    )
    st.altair_chart(grafico, use_container_width=True)


def _metrica(col, rotulo: str, valor: Any, ajuda: Optional[str] = None) -> None:
    col.metric(rotulo, "-" if valor is None else valor, help=ajuda)


def _excel_analise(abas: Dict[str, pd.DataFrame]) -> Optional[bytes]:
    try:
        buffer = io.BytesIO()
        with pd.ExcelWriter(buffer, engine="openpyxl") as writer:
            for nome, df in abas.items():
                if df is not None and not df.empty:
                    df.to_excel(writer, index=False, sheet_name=nome[:31])
        return buffer.getvalue()
    except ImportError:
        return None


def render_analise_bibliometrica(registros: List[Dict[str, Any]], chave: str, busca: Optional[str] = None) -> None:
    """Painel bibliométrico comum a todas as buscas: indicadores, citações, autores, periódicos,
    palavras, assuntos e redes. Recebe registros planos (flatten_crossref / Open Library)."""
    obras = bib.obras(registros)
    if len(obras) < 2:
        st.caption("A análise bibliométrica aparece quando a busca encontra 2 obras ou mais.")
        return

    ind = bib.indicadores(obras)
    anos_df = bib.por_ano(obras)
    citadas_df = bib.mais_citadas(obras)
    autores_df = bib.citacoes_por_autor(obras)
    lotka_df = bib.lotka(obras)
    bradford_df = bib.bradford(obras)
    excluir = bib.termos_da_busca(busca)
    palavras_df, expressoes_df = bib.palavras_frequentes(obras, excluir=excluir)
    assuntos_df = bib.contagem(obras, "assuntos", rotulo="assunto")
    tipos_df = bib.contagem(obras, "tipo", rotulo="tipo")
    periodicos_df = bib.contagem(obras, "periodico_ou_livro", rotulo="periódico ou livro")
    editoras_df = bib.contagem(obras, "editora", rotulo="editora")
    idiomas_df = bib.contagem(obras, "idioma", rotulo="idioma")

    if ind["ano_min"]:
        st.markdown(f"Período das obras: **{ind['ano_min']} a {ind['ano_max']}** · "
                    f"{ind['com_doi']} de {ind['obras']} com DOI · "
                    f"{ind['obras_em_coautoria']} em coautoria"
                    + (f" · média de {ind['referencias_media']} referências por obra" if ind["referencias_media"] else ""))
    c = st.columns(6)
    _metrica(c[0], "Obras", ind["obras"])
    _metrica(c[1], "Autores únicos", ind["autores_unicos"])
    _metrica(c[2], "Citações", ind["citacoes_total"], "Soma de is-referenced-by-count (Crossref).")
    _metrica(c[3], "Índice h", ind["indice_h"], "Índice h do conjunto: h obras têm pelo menos h citações cada.")
    _metrica(c[4], "Média de citações", ind["citacoes_media"])
    _metrica(c[5], "Mediana", ind["citacoes_mediana"], "Mediana de citações por obra.")
    c = st.columns(6)
    _metrica(c[0], "Mais citada", ind["citacoes_max"], "Citações da obra mais citada.")
    _metrica(c[1], "Sem citação", ind["obras_sem_citacao"], "Obras com 0 citações na Crossref.")
    _metrica(c[2], "Autores por obra", ind["autores_por_obra"])
    _metrica(c[3], "Com resumo", f"{ind['pct_resumo']}%")
    _metrica(c[4], "Licença CC", f"{ind['pct_licenca_aberta']}%", "Obras com licença Creative Commons.")
    st.caption(
        "Citações = citações recebidas registradas na Crossref (entre obras com DOI); costumam ser menores que no "
        "Google Acadêmico ou na Scopus. A Crossref não fornece dados de uso (acessos ou downloads). "
        "Registros da Open Library não têm citações."
    )

    st.markdown("**Escolha a análise:**")
    abas = st.tabs(["📈 Produção e citações", "👥 Autores", "📚 Periódicos e editoras",
                    "🔤 Palavras e assuntos", "🕸️ Redes"])

    with abas[0]:
        col1, col2 = st.columns(2)
        with col1:
            st.markdown("**Obras por ano**")
            if not anos_df.empty:
                st.altair_chart(alt.Chart(anos_df).mark_bar(color=COR_GRAFICO).encode(
                    x=alt.X("ano:O", title=None), y=alt.Y("obras:Q"), tooltip=["ano", "obras", "citacoes"]
                ).properties(height=260), use_container_width=True)
        with col2:
            st.markdown("**Citações recebidas, por ano de publicação**")
            if not anos_df.empty and anos_df["citacoes"].sum() > 0:
                st.altair_chart(alt.Chart(anos_df).mark_line(point=True, color=COR_GRAFICO).encode(
                    x=alt.X("ano:O", title=None), y=alt.Y("citacoes:Q", title="citações"),
                    tooltip=["ano", "obras", "citacoes"]
                ).properties(height=260), use_container_width=True)
            else:
                st.caption("Sem dados de citação.")
        st.markdown("**Obras mais citadas**")
        if not citadas_df.empty:
            st.dataframe(citadas_df, use_container_width=True, hide_index=True)
        else:
            st.caption("Nenhuma obra com citações registradas.")
        col1, col2 = st.columns(2)
        with col1:
            st.markdown("**Tipos de documento**")
            _barras(tipos_df, "tipo", "obras")
        with col2:
            st.markdown("**Idiomas**")
            _barras(idiomas_df, "idioma", "obras")

    with abas[1]:
        col1, col2 = st.columns(2)
        with col1:
            st.markdown("**Autores mais produtivos**")
            _barras(autores_df.sort_values("obras", ascending=False).head(15)[["autor", "obras"]], "autor", "obras")
        with col2:
            st.markdown("**Autores mais citados (soma das citações das obras)**")
            _barras(autores_df.head(15)[["autor", "citações"]], "autor", "citações")
        st.markdown("**Produtividade dos autores (Lei de Lotka)**")
        st.caption("Pela Lei de Lotka, o número de autores com n obras cai em proporção a 1/n²: "
                   "muitos autores com 1 obra e poucos muito produtivos.")
        st.dataframe(lotka_df, use_container_width=True, hide_index=True)

    with abas[2]:
        col1, col2 = st.columns(2)
        with col1:
            st.markdown("**Periódicos ou livros mais frequentes**")
            _barras(periodicos_df, "periódico ou livro", "obras")
        with col2:
            st.markdown("**Editoras mais frequentes**")
            _barras(editoras_df, "editora", "obras")
        st.markdown("**Núcleo de periódicos (Lei de Bradford)**")
        st.caption("Os periódicos são ordenados pelo número de artigos e divididos em 3 zonas com cerca de 1/3 "
                   "dos artigos cada. A zona 1 reúne o núcleo: poucos periódicos que concentram muitos artigos.")
        if not bradford_df.empty:
            st.dataframe(bradford_df, use_container_width=True, hide_index=True)
        else:
            st.caption("Sem artigos de periódico na busca.")

    with abas[3]:
        st.caption("Contagem de obras em que cada termo aparece no título ou no resumo, sem palavras vazias "
                   "(artigos, preposições e termos genéricos como 'estudo' e 'análise')"
                   + (f" e sem os termos da busca ({', '.join(excluir)}), que aparecem em quase todas." if excluir else "."))
        col1, col2 = st.columns(2)
        with col1:
            st.markdown("**Palavras mais frequentes**")
            _barras(palavras_df, "palavra", "obras")
        with col2:
            st.markdown("**Expressões de duas palavras**")
            _barras(expressoes_df, "expressão", "obras")
        st.markdown("**Assuntos**")
        if not assuntos_df.empty:
            _barras(assuntos_df, "assunto", "obras")
        else:
            st.caption("As obras não trazem assuntos (a Crossref raramente informa; a Open Library informa para livros). "
                       "Use as palavras frequentes acima.")

    with abas[4]:
        st.caption("Cada círculo é um autor ou termo (maior = mais obras); cada linha liga quem aparece junto "
                   "na mesma obra (mais grossa = mais vezes). Passe o mouse para ver os números.")
        tipo_rede = st.radio("Rede", ["Coautoria", "Coocorrência de palavras", "Coocorrência de assuntos"],
                             horizontal=True, key=f"rede_{chave}")
        max_nos = st.slider("Nós no grafo", 10, 60, 30, 5, key=f"nos_{chave}")
        if tipo_rede == "Coautoria":
            nos, arestas = bib.rede_coautoria(obras, max_nos)
        elif tipo_rede == "Coocorrência de palavras":
            nos, arestas = bib.rede_coocorrencia(obras, "palavras", max_nos, excluir=excluir)
        else:
            nos, arestas = bib.rede_coocorrencia(obras, "assuntos", max_nos)
        if nos:
            st.graphviz_chart(bib.rede_para_dot(nos, arestas), use_container_width=True)
            st.markdown("**Ligações mais fortes**")
            st.dataframe(bib.tabela_arestas(arestas, nos), use_container_width=True, hide_index=True)
        else:
            st.caption("Não há ligações suficientes para desenhar esta rede (por exemplo, obras de um só autor "
                       "ou sem assuntos). Tente outra rede ou uma busca com mais resultados.")

    planilha = _excel_analise({
        "Indicadores": pd.DataFrame([{"indicador": k, "valor": v} for k, v in ind.items()]),
        "Por ano": anos_df, "Mais citadas": citadas_df, "Autores": autores_df, "Lotka": lotka_df,
        "Bradford": bradford_df, "Periódicos": periodicos_df, "Editoras": editoras_df, "Tipos": tipos_df,
        "Palavras": palavras_df, "Expressões": expressoes_df, "Assuntos": assuntos_df,
        "Coautoria": bib.tabela_arestas(*reversed(bib.rede_coautoria(obras, 60)), n=200),
    })
    if planilha:
        st.download_button("Baixar a análise completa (Excel, uma aba por indicador)", data=planilha,
                           file_name=f"analise_bibliometrica_{chave}.xlsx",
                           mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                           use_container_width=True, key=f"xlsx_analise_{chave}")


MAX_IDENTIFICADORES = 100

# Rótulos em português para os campos de metadata_lookup, na ordem de exibição.
ROTULOS_METADADOS = {
    "entrada": "Entrada",
    "tipo_entrada": "DOI/ISBN",
    "status": "Status",
    "fonte": "Fonte",
    "doi": "DOI",
    "titulo": "Título",
    "subtitulo": "Subtítulo",
    "tipo": "Tipo",
    "autores": "Autores",
    "editores": "Editores/organizadores",
    "ano": "Ano",
    "data_publicacao": "Data de publicação",
    "periodico_ou_livro": "Periódico ou livro",
    "volume": "Volume",
    "fasciculo": "Fascículo",
    "paginas": "Páginas",
    "edicao": "Edição",
    "editora": "Editora",
    "local": "Local",
    "instituicao": "Instituição",
    "issn": "ISSN",
    "isbn": "ISBN",
    "idioma": "Idioma",
    "assuntos": "Assuntos",
    "resumo": "Resumo",
    "licenca": "Licença",
    "financiadores": "Financiadores",
    "relevancia": "Relevância",
    "citacoes": "Citações",
    "referencias": "Referências",
    "url": "URL",
}


@st.cache_data(show_spinner=False, ttl=3600)
def _buscar_metadados_cached(texto: str, mailto: Optional[str], timeout: float, usar_openlibrary: bool):
    return buscar_metadados(texto, mailto=mailto, timeout=timeout, usar_openlibrary=usar_openlibrary)


@st.cache_data(show_spinner=False, ttl=3600)
def _bibtex_cached(doi: str, mailto: Optional[str], timeout: float) -> Optional[str]:
    return crossref_bibtex(doi, mailto=mailto, timeout=timeout)


@st.cache_data(show_spinner=False, ttl=3600)
def _titulo_cached(titulo: str, tipo: str, autor: Optional[str], ano_de: Optional[int], ano_ate: Optional[int],
                   linhas: int, incluir_openlibrary: bool, mailto: Optional[str], timeout: float):
    registros = crossref_por_titulo(titulo, tipo=tipo, autor=autor, ano_de=ano_de, ano_ate=ano_ate,
                                    linhas=linhas, mailto=mailto, timeout=timeout)
    if incluir_openlibrary:
        registros += openlibrary_por_titulo(titulo, autor=autor, linhas=linhas, timeout=timeout)
    return registros


@st.cache_data(show_spinner=False, ttl=3600)
def _revistas_cached(nome: str, linhas: int, mailto: Optional[str], timeout: float):
    return crossref_revistas(nome, linhas=linhas, mailto=mailto, timeout=timeout)


def registros_para_df(registros: List[Dict[str, Any]], rotulos: Dict[str, str]) -> pd.DataFrame:
    usados = {c: r for c, r in rotulos.items() if any(reg.get(c) not in (None, "") for reg in registros)
              or c in ("titulo", "revista", "status")}
    return pd.DataFrame([{r: reg.get(c) for c, r in usados.items()} for reg in registros],
                        columns=list(usados.values()))


def _valor_plano(valor: Any) -> Any:
    if isinstance(valor, list) and all(not isinstance(v, (dict, list)) for v in valor):
        return "; ".join(str(v) for v in valor)
    if isinstance(valor, (dict, list)):
        return json.dumps(valor, ensure_ascii=False)
    return valor


def todos_os_campos_df(registros: List[Dict[str, Any]]) -> pd.DataFrame:
    """Todos os campos que a fonte devolveu (não só os principais), um por coluna."""
    linhas = []
    for reg in registros:
        bruto = reg.get("_bruto")
        if not bruto:
            continue
        plano = pd.json_normalize(bruto, sep=".").iloc[0].to_dict()
        linhas.append({"fonte": reg.get("fonte", "Crossref"), **{k: _valor_plano(v) for k, v in plano.items()}})
    return pd.DataFrame(linhas)


def _para_excel(df: pd.DataFrame) -> pd.DataFrame:
    # Uma célula do Excel aceita no máximo 32.767 caracteres.
    return df.apply(lambda col: col.map(lambda v: v[:32000] + "…" if isinstance(v, str) and len(v) > 32000 else v))


def render_exportacao_catalogo(registros: List[Dict[str, Any]], prefixo: str) -> None:
    """MARC 21 (Koha, MarcEdit) e Dublin Core das obras encontradas."""
    obras = [r for r in registros if r.get("_bruto") and r.get("titulo")]
    if not obras:
        return
    st.markdown("**Exportar para catálogo** (MARC 21 e Dublin Core)")
    col1, col2, col3, col4, col5 = st.columns(5)
    col1.download_button("MARC 21 (.mrc)", data=marc_iso2709(obras), file_name=f"{prefixo}.mrc",
                         mime="application/marc", use_container_width=True,
                         help="Para o Koha: Ferramentas → Preparar registros MARC para importação.")
    col2.download_button("MARCXML (.xml)", data=marcxml(obras), file_name=f"{prefixo}_marcxml.xml",
                         mime="application/xml", use_container_width=True,
                         help="Também aceito pelo Koha (formato MARCXML).")
    col3.download_button("MARC texto (.mrk)", data=marc_texto(obras).encode("utf-8"),
                         file_name=f"{prefixo}.mrk", mime="text/plain", use_container_width=True,
                         help="Formato do MarcEdit, legível; dá para conferir ou converter.")
    col4.download_button("Dublin Core (XML)", data=dublin_core_xml(obras).encode("utf-8"),
                         file_name=f"{prefixo}_dublin_core.xml", mime="application/xml", use_container_width=True,
                         help="Registros oai_dc (repositórios, DSpace, OAI-PMH).")
    col5.download_button("Dublin Core (texto)", data=dublin_core_texto(obras).encode("utf-8"),
                         file_name=f"{prefixo}_dublin_core.txt", mime="text/plain", use_container_width=True)
    st.caption(
        "Registros em nível mínimo e sem pontuação ISBD: revise antes de incorporar ao acervo "
        "(pontos de acesso, assuntos controlados, nomes invertidos automaticamente). "
        "A ficha de cada obra, abaixo, mostra o MARC e o Dublin Core prontos para copiar."
    )


def render_downloads(df: pd.DataFrame, registros: List[Dict[str, Any]], prefixo: str,
                     mailto: Optional[str], timeout: float, catalogo: bool = True) -> None:
    completo = todos_os_campos_df(registros)
    col1, col2, col3, col4 = st.columns(4)
    col1.download_button("Baixar CSV", data=df.to_csv(index=False).encode("utf-8-sig"),
                         file_name=f"{prefixo}.csv", mime="text/csv", use_container_width=True)
    try:
        buffer = io.BytesIO()
        with pd.ExcelWriter(buffer, engine="openpyxl") as writer:
            _para_excel(df).to_excel(writer, index=False, sheet_name="Principais")
            if not completo.empty:
                _para_excel(completo).to_excel(writer, index=False, sheet_name="Todos os campos")
        col2.download_button("Baixar Excel", data=buffer.getvalue(), file_name=f"{prefixo}.xlsx",
                             mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                             use_container_width=True,
                             help="Duas abas: os campos principais e todos os campos que a fonte devolveu.")
    except ImportError:
        col2.caption("Instale openpyxl para exportar em Excel.")
    col3.download_button("CSV com todos os campos", data=completo.to_csv(index=False).encode("utf-8-sig"),
                         file_name=f"{prefixo}_todos_os_campos.csv", mime="text/csv",
                         use_container_width=True, disabled=completo.empty)
    col4.download_button("JSON bruto",
                         data=json.dumps([r.get("_bruto") for r in registros if r.get("_bruto")],
                                         ensure_ascii=False, indent=2),
                         file_name=f"{prefixo}.json", mime="application/json", use_container_width=True)

    if catalogo:
        render_exportacao_catalogo(registros, prefixo)

    dois = list(dict.fromkeys(r["doi"] for r in registros if r.get("doi")))
    if dois and st.toggle("Gerar referências em BibTeX (.bib)", key=f"bib_{prefixo}",
                          help="Uma consulta à Crossref por DOI; pode demorar com muitos resultados."):
        with st.spinner("Gerando BibTeX..."):
            bib = "\n\n".join(filter(None, (_bibtex_cached(d, mailto, timeout) for d in dois)))
        if bib:
            st.download_button("Baixar referências em BibTeX (.bib)", data=bib.encode("utf-8"),
                               file_name=f"{prefixo}.bib", mime="application/x-bibtex", use_container_width=True)
        else:
            st.caption("A Crossref não devolveu BibTeX agora. Tente de novo em alguns segundos.")


def render_ficha(registro: Dict[str, Any], rotulos: Dict[str, str], mailto: Optional[str], timeout: float,
                 catalogo: bool = True) -> None:
    """Mostra os metadados de uma obra: campos principais, MARC 21, Dublin Core, BibTeX e JSON."""
    campos = {
        rotulo: registro.get(campo)
        for campo, rotulo in rotulos.items()
        if campo not in ("entrada", "tipo_entrada", "status") and registro.get(campo) not in (None, "")
    }
    nomes = ["Campos"] + (["MARC 21", "Dublin Core"] if catalogo else []) + (["BibTeX"] if registro.get("doi") else []) + ["JSON completo"]
    abas = dict(zip(nomes, st.tabs(nomes)))
    with abas["Campos"]:
        st.dataframe(
            pd.DataFrame({"Campo": list(campos), "Valor": [str(v) for v in campos.values()]}),
            use_container_width=True,
            hide_index=True,
        )
    if catalogo:
        with abas["MARC 21"]:
            st.caption("Formato do MarcEdit. Use o botão de copiar no canto do quadro.")
            st.code(marc_texto([registro]), language=None)
        with abas["Dublin Core"]:
            st.code(dublin_core_texto([registro]), language=None)
            with st.expander("Ver em XML (oai_dc)"):
                st.code(dublin_core_xml([registro]), language="xml")
    if "BibTeX" in abas:
        with abas["BibTeX"]:
            bibtex = _bibtex_cached(registro["doi"], mailto, timeout)
            if bibtex:
                st.code(bibtex, language="bibtex")
            else:
                st.caption("A Crossref não devolveu BibTeX agora. Tente de novo em alguns segundos.")
    with abas["JSON completo"]:
        st.json(registro.get("_bruto") or {}, expanded=False)


def render_obras(registros: List[Dict[str, Any]], prefixo: str, mailto: Optional[str] = None, timeout: float = 20.0,
                 metricas: Optional[List[tuple]] = None, busca: Optional[str] = None) -> None:
    if metricas:
        for col, (rotulo, valor) in zip(st.columns(len(metricas)), metricas):
            col.metric(rotulo, valor)
    if not registros:
        return
    df = registros_para_df(registros, ROTULOS_METADADOS)
    st.dataframe(df, use_container_width=True, hide_index=True)
    render_downloads(df, registros, prefixo, mailto, timeout)

    if len(bib.obras(registros)) >= 2:
        st.subheader("Análise bibliométrica")
        render_analise_bibliometrica(registros, chave=prefixo, busca=busca)

    encontrados = [r for r in registros if r.get("_bruto")]
    if encontrados:
        st.subheader("Ficha de cada obra")
        for r in encontrados[:50]:
            partes = [r.get("titulo") or "Sem título", r.get("ano"), r.get("fonte"), r.get("entrada")]
            with st.expander(" · ".join(str(p) for p in partes if p), expanded=len(encontrados) == 1):
                render_ficha(r, ROTULOS_METADADOS, mailto, timeout)


def _modo_identificadores(mailto: Optional[str], timeout: float) -> None:
    st.markdown(
        "Cole **um DOI ou ISBN por linha** (até 100). Aceita `10.xxxx/...`, links `https://doi.org/...`, "
        "ISBN-10 ou ISBN-13, com ou sem hífens."
    )
    with st.form("metadata_form"):
        entradas_raw = st.text_area("DOIs e ISBNs", value="10.1038/s41586-020-2649-2\n978-85-359-1484-9", height=140)
        usar_openlibrary = st.checkbox(
            "Se o ISBN não estiver na Crossref, buscar na Open Library",
            value=True,
            help="A Crossref só tem livros com DOI registrado. Muitos livros brasileiros estão só na Open Library.",
        )
        submit = st.form_submit_button("Buscar metadados", type="primary")
    if not submit:
        if "res_ids" in st.session_state:
            render_obras(**st.session_state["res_ids"], mailto=mailto, timeout=timeout)
        return
    st.session_state.pop("res_ids", None)

    entradas = list(dict.fromkeys(l.strip() for l in entradas_raw.splitlines() if l.strip()))
    if not entradas:
        st.warning("Informe ao menos um DOI ou ISBN.")
        return
    if len(entradas) > MAX_IDENTIFICADORES:
        st.warning(f"Serão consultados só os primeiros {MAX_IDENTIFICADORES} identificadores.")
        entradas = entradas[:MAX_IDENTIFICADORES]

    registros: List[Dict[str, Any]] = []
    progresso = st.progress(0.0, text="Consultando...")
    for n, entrada in enumerate(entradas, start=1):
        registros.extend(_buscar_metadados_cached(entrada, mailto, timeout, usar_openlibrary))
        progresso.progress(n / len(entradas), text=f"Consultando {n} de {len(entradas)}...")
    progresso.empty()

    ok = [r for r in registros if r.get("status") == "Encontrado"]
    st.session_state["res_ids"] = dict(registros=registros, prefixo="metadados_doi_isbn", metricas=[
        ("Identificadores", len(entradas)), ("Obras encontradas", len(ok)),
        ("Não encontrados / erros", len(registros) - len(ok))])
    render_obras(**st.session_state["res_ids"], mailto=mailto, timeout=timeout)


def _modo_titulo(mailto: Optional[str], timeout: float) -> None:
    st.markdown(
        "Busque pelo **título** de artigo, livro, capítulo, tese, dissertação ou trabalho em evento. "
        "Os resultados vêm do mais ao menos parecido com o título digitado."
    )
    with st.form("titulo_form"):
        titulo = st.text_input("Título", placeholder="Ex.: Competência em informação")
        col1, col2 = st.columns(2)
        tipo = col1.selectbox("Tipo de obra", list(TIPOS_OBRA))
        autor = col2.text_input("Autor (opcional)", placeholder="Sobrenome ajuda a achar")
        col3, col4, col5 = st.columns(3)
        ano_de = col3.number_input("Ano inicial (opcional)", min_value=0, max_value=2100, value=0, step=1,
                                   help="0 = sem limite")
        ano_ate = col4.number_input("Ano final (opcional)", min_value=0, max_value=2100, value=0, step=1,
                                    help="0 = sem limite")
        linhas = col5.slider("Resultados", min_value=5, max_value=50, value=10, step=5)
        incluir_ol = st.checkbox(
            "Incluir livros da Open Library",
            value=False,
            help="Para livros sem DOI. A Open Library não filtra por tipo nem por ano.",
        )
        submit = st.form_submit_button("Buscar por título", type="primary")
    st.caption(
        "Teses e dissertações: a Crossref só tem as que receberam DOI (poucas no Brasil). "
        "Para teses brasileiras, a BDTD e o Oasisbr têm cobertura maior."
    )
    if not submit:
        if "res_titulo" in st.session_state:
            render_obras(**st.session_state["res_titulo"], mailto=mailto, timeout=timeout)
        return
    st.session_state.pop("res_titulo", None)
    if len(titulo.strip()) < 3:
        st.warning("Digite pelo menos 3 letras do título.")
        return
    try:
        with st.spinner("Buscando..."):
            registros = _titulo_cached(titulo.strip(), tipo, autor.strip() or None, int(ano_de) or None,
                                       int(ano_ate) or None, int(linhas), incluir_ol, mailto, timeout)
    except requests.RequestException as erro:
        st.error(f"Não foi possível consultar agora ({erro.__class__.__name__}). Tente de novo em alguns segundos.")
        return
    if not registros:
        st.info("Nada encontrado. Tente menos palavras, outro tipo de obra ou sem o filtro de ano.")
        return
    st.session_state["res_titulo"] = dict(registros=registros, prefixo="metadados_titulo", busca=titulo, metricas=[
        ("Crossref", sum(r["fonte"] == "Crossref" for r in registros)),
        ("Open Library", sum(r["fonte"] == "Open Library" for r in registros))])
    render_obras(**st.session_state["res_titulo"], mailto=mailto, timeout=timeout)


ROTULOS_REVISTA = {
    "revista": "Revista",
    "editora": "Editora",
    "issn_impresso": "ISSN impresso",
    "issn_eletronico": "ISSN eletrônico",
    "assuntos": "Assuntos",
    "total_dois": "DOIs registrados",
    "anos": "Anos com DOI",
    "com_resumo": "Artigos recentes com resumo",
    "com_referencias": "Artigos recentes com referências",
    "url_issn": "Portal ISSN",
}


def _modo_revista(mailto: Optional[str], timeout: float) -> None:
    st.markdown(
        "Busque o **nome do periódico**. Mostra editora, ISSN, quantos DOIs a revista tem na Crossref e a "
        "cobertura de resumos e referências. Use os acentos como no nome da revista."
    )
    with st.form("revista_form"):
        nome = st.text_input("Nome da revista", placeholder="Ex.: Perspectivas em Ciência da Informação")
        linhas = st.slider("Resultados", min_value=5, max_value=50, value=10, step=5)
        submit = st.form_submit_button("Buscar revista", type="primary")
    if submit:
        st.session_state.pop("res_revistas", None)
        if len(nome.strip()) < 3:
            st.warning("Digite pelo menos 3 letras do nome.")
            return
        try:
            with st.spinner("Buscando..."):
                st.session_state["res_revistas"] = _revistas_cached(nome.strip(), int(linhas), mailto, timeout)
        except requests.RequestException as erro:
            st.error(f"Não foi possível consultar agora ({erro.__class__.__name__}). Tente de novo em alguns segundos.")
            return
    if "res_revistas" not in st.session_state:
        return
    revistas = st.session_state["res_revistas"]
    if not revistas:
        st.info("Nenhuma revista encontrada. Confira os acentos ou tente parte do nome.")
        return
    df = registros_para_df(revistas, ROTULOS_REVISTA)
    st.dataframe(df, use_container_width=True, hide_index=True,
                 column_config={"Portal ISSN": st.column_config.LinkColumn("Portal ISSN")})
    if len(revistas) >= 2:
        st.markdown("**DOIs registrados por revista**")
        _barras(pd.DataFrame([{"revista": r["revista"], "DOIs": r.get("total_dois") or 0} for r in revistas]),
                "revista", "DOIs")
    render_downloads(df, revistas, "metadados_revistas", mailto, timeout, catalogo=False)
    st.caption("Para analisar os artigos de uma revista, use a aba Busca por Query com o filtro `issn=XXXX-XXXX`.")
    for r in revistas[:50]:
        with st.expander(f"{r['revista']} · {r.get('editora') or ''}"):
            render_ficha(r, ROTULOS_REVISTA, mailto, timeout, catalogo=False)


def render_metadata_tab(mailto: Optional[str], timeout: float) -> None:
    """Aba de metadados: por DOI/ISBN, por título ou por nome da revista."""
    modo = st.radio("Buscar por", ["DOI ou ISBN", "Título da obra", "Nome da revista"], horizontal=True)
    if modo == "DOI ou ISBN":
        _modo_identificadores(mailto, timeout)
    elif modo == "Título da obra":
        _modo_titulo(mailto, timeout)
    else:
        _modo_revista(mailto, timeout)


def main() -> None:
    """Ponto de entrada da aplicação Streamlit."""
    st.set_page_config(page_title="Crossref Insight Studio", page_icon="📚", layout="wide")
    inject_styles()

    st.markdown(
        """
        <div class="hero">
            <div class="author-signature">Elaborado pelo Bibliotecário Lucas Martins</div>
            <div class="hero-links">
                <a href="https://www.linkedin.com/in/lucaslmf/" target="_blank">LinkedIn</a>
                <a href="https://github.com/lucaslmfbib" target="_blank">GitHub</a>
                <a href="https://www.instagram.com/lucaslmf_/" target="_blank">Instagram</a>
            </div>
            <h1>Crossref Insight Studio</h1>
            <p>
                Explore metadados da API Crossref com foco em resumo do trabalho,
                frequência de autores/termos e gráficos de distribuição.
            </p>
            <span class="pill">Endpoint /works</span>
            <span class="pill">Análise bibliométrica rápida</span>
            <span class="pill">Export JSON/CSV</span>
        </div>
        """,
        unsafe_allow_html=True,
    )

    with st.sidebar:
        st.subheader("Configuração")
        mailto = st.text_input("Email (mailto)", placeholder="seu-email@exemplo.com")
        pagination_mode = st.selectbox(
            "Paginação",
            options=[
                "cursor (recomendado para volume alto)",
                "offset (simples e direto)",
            ],
            index=0,
        )
        timeout = st.number_input(
            "Timeout (segundos)",
            min_value=5.0,
            max_value=120.0,
            value=20.0,
            step=1.0,
        )
        table_preview_rows = st.slider(
            "Linhas na tabela (preview)",
            min_value=100,
            max_value=5000,
            value=1000,
            step=100,
        )
        top_authors_n = st.slider("Top autores", min_value=5, max_value=20, value=10, step=1)
        top_terms_n = st.slider("Top termos nos títulos", min_value=5, max_value=25, value=15, step=1)

        st.markdown("---")
        st.markdown("**API Crossref**")
        st.write(f"Endpoint: `{WORKS_ENDPOINT}`")
        st.markdown(f"[Documentação oficial]({DOCS_URL})")
        st.caption("Dica: inclua `mailto` para identificação do cliente na API.")
        if st.button("Limpar cache de consultas", use_container_width=True):
            st.cache_data.clear()
            st.success("Cache limpo.")

    query_tab, doi_tab = st.tabs(["🔎 Busca por Query", "🏷️ Metadados (DOI, ISBN, título ou revista)"])

    with query_tab:
        with st.form("query_form"):
            query = st.text_input("Consulta", placeholder="deep learning")
            strategy = "cursor" if pagination_mode.startswith("cursor") else "offset"

            col1, col2, col3 = st.columns(3)
            with col1:
                rows = st.number_input("Rows por página", min_value=1, max_value=1000, value=100, step=1)
            with col2:
                offset = st.number_input(
                    "Offset",
                    min_value=0,
                    max_value=100000,
                    value=0,
                    step=1,
                    disabled=(strategy == "cursor"),
                    help="Usado apenas no modo offset.",
                )
            with col3:
                pages = st.number_input("Páginas", min_value=1, max_value=50, value=5, step=1)

            select_raw = st.text_input(
                "Campos select (separados por vírgula; vazio = campos completos)",
                value=DEFAULT_SELECT,
            )
            filters_raw = st.text_area(
                "Filtros (um key=value por linha)",
                value=DEFAULT_FILTERS,
                height=115,
            )

            query_submit = st.form_submit_button("Buscar e Analisar", type="primary")

        if query_submit:
            st.session_state.pop("resultado_query", None)
            if not query.strip():
                st.warning("Informe uma consulta em 'Consulta'.")
            else:
                try:
                    filters = parse_filters(filters_raw)
                    select_fields = parse_select(select_raw)
                    target_total = int(rows) * int(pages)
                    if target_total > 10000:
                        st.warning(
                            "Você solicitou muitos registros de uma vez. "
                            "Pode ficar lento ou sofrer limite de API."
                        )

                    params: Dict[str, Any] = {
                        "query": query.strip(),
                        "rows": int(rows),
                    }
                    if strategy == "offset":
                        params["offset"] = int(offset)
                    if select_fields:
                        params["select"] = ",".join(select_fields)
                    if mailto.strip():
                        params["mailto"] = mailto.strip()

                    with st.spinner("Consultando a API e gerando análise..."):
                        js, status, paging_meta = fetch_works(
                            strategy=strategy,
                            base_params=params,
                            filters=filters,
                            pages=int(pages),
                            timeout=float(timeout),
                            mailto=mailto.strip() or None,
                        )
                except ValueError as error:
                    st.error(str(error))
                except requests.RequestException as error:
                    st.error(f"Erro de rede: {error}")
                else:
                    if status != 200:
                        details = extract_api_error_message(js, "Verifique parâmetros de select/filtros.")
                        st.error(f"A API retornou status {status}. {details}")
                        with st.expander("Detalhes técnicos do erro"):
                            st.json(js)
                    else:
                        params["_strategy"] = strategy
                        params["_pages_requested"] = int(pages)
                        params["_pages_retrieved"] = paging_meta["pages_retrieved"]
                        if "offsets" in paging_meta:
                            params["_offsets"] = paging_meta["offsets"]
                        # Guardado na sessão: os controles da análise recarregam a página.
                        st.session_state["resultado_query"] = dict(
                            query=query.strip(),
                            filters=filters,
                            params=params,
                            js=js,
                            status=status,
                            timeout=float(timeout),
                        )

        if "resultado_query" in st.session_state:
            render_query_results(
                **st.session_state["resultado_query"],
                top_authors_n=top_authors_n,
                top_terms_n=top_terms_n,
                table_preview_rows=table_preview_rows,
            )

    with doi_tab:
        render_metadata_tab(mailto=mailto.strip() or None, timeout=float(timeout))


if __name__ == "__main__":
    main()
