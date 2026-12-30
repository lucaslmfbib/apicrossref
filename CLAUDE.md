# apicrossref

Ferramentas para consultar a API pública da Crossref (`/works`): biblioteca Python, CLI, app Streamlit e notebooks. Baseado no tutorial oficial da Crossref (commit `24d9391`).

## Estrutura
- `crossref_client.py`: toda a lógica de acesso à API (busca, paginação por cursor/offset, filtros, DOI). Mudanças de comportamento começam aqui.
- `streamlit_app.py`: interface web (busca, gráficos, rankings, cache, downloads JSON/CSV/Parquet). A aba "Metadados" (`render_metadata_tab`) tem três modos (DOI/ISBN, título, revista) e usa `metadata_lookup.py`. Downloads incluem "todos os campos" (`todos_os_campos_df`, achata o `_bruto`).
- `metadata_lookup.py`: metadados por DOI ou ISBN. Normaliza e valida identificadores (`identificar`), busca na Crossref (`/works/{doi}`, `filter=isbn:` só com dígitos, sem hífens) e, para ISBN sem DOI, na Open Library. Devolve registros planos (`flatten_crossref`, `flatten_openlibrary`) com os mesmos campos e o original em `_bruto`. Busca por título: `crossref_por_titulo` (`query.title`, tipos em `TIPOS_OBRA`, remove `TIPOS_RUIDO`) e `openlibrary_por_titulo`. Revistas: `crossref_revistas` (`/journals`, precisa de acentos). BibTeX vem de `/works/{doi}/transform/application/x-bibtex`. Novas tentativas em 429.
- `bibliometric.py`: indicadores e redes (funções puras, sem Streamlit) sobre registros planos: `indicadores` (citações, índice h), `por_ano`, `mais_citadas`, `citacoes_por_autor`, `lotka`, `bradford`, `palavras_frequentes` (STOPWORDS pt/en/es, exclui os termos da busca), `rede_coautoria`, `rede_coocorrencia` e `rede_para_dot` (Graphviz, layout neato). O painel é `render_analise_bibliometrica` em `streamlit_app.py`, usado na aba de consulta (itens via `flatten_crossref`) e na de metadados.
- `catalog_export.py`: converte os registros planos em MARC 21 (`para_marc`, com `pymarc`; .mrc, MARCXML e texto .mrk) e Dublin Core (`para_dublin_core`; XML oai_dc e texto). Nível mínimo, sem pontuação ISBD; fonte e data da consulta no 588. Mudanças de mapeamento devem continuar importáveis no Koha (Leader/09 = a, UTF-8).
- `Untitled-1.py`: CLI, um wrapper fino sobre `crossref_client.py`. O nome é herdado; renomear exige atualizar README e `.vscode/launch.json`.
- `notebooks/`: tutoriais e um notebook pronto para o Colab (`Crossref_Insight_Colab.ipynb`).
- `.vscode/`: configurações de execução/debug (Streamlit e CLI).

## Como rodar
```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
streamlit run streamlit_app.py
python Untitled-1.py --query "deep learning" --rows 20 --mailto seu-email@exemplo.com --format both --out outputs/teste
```

## Convenções
- Resultados de busca ficam em `st.session_state` (`resultado_query`, `res_ids`, `res_titulo`, `res_revistas`): widgets dentro dos resultados recarregam a página.
- Requisições à Crossref passam por `get_com_retry` (`crossref_client.py`), que tenta de novo em 429.
- Sempre enviar `mailto` nas requisições (pool "polite" da Crossref).
- Para volumes grandes, preferir paginação por `cursor`.
- Não há testes automatizados; validar manualmente rodando o app ou a CLI.
- Idioma da interface e da documentação: português.
