# Trabalho com API da Crossref (baseado no tutorial oficial)

Este diretório foi estruturado com base no commit `24d9391109b9055c6efe9e43dd3cf809a2a0f4d0` do repositório:

- [crossref/tutorials/intro-to-crossref-api-using-python](https://gitlab.com/crossref/tutorials/intro-to-crossref-api-using-python)

## Conteúdo

- `notebooks/Intro_to_Jupyter_notebooks.ipynb`: introdução ao uso de notebooks.
- `notebooks/Crossref_API_query_template.ipynb`: template oficial de consulta da API `/works`.
- `notebooks/Crossref_Insight_Colab.ipynb`: notebook pronto para Google Colab com resumo, autores/termos frequentes e gráficos.
- `crossref_client.py`: módulo com funções de integração com a API Crossref.
- `Untitled-1.py`: CLI do projeto (wrapper para `crossref_client.py`).
- `streamlit_app.py`: interface web com Streamlit.

## Instalação

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

## Usar no VS Code (Python)

Este projeto já inclui configuração em `.vscode/` para Python:
- `launch.json`: executar Streamlit e CLI com um clique.
- `settings.json`: usar automaticamente `.venv/bin/python`.
- `extensions.json`: recomenda extensões Python.

No VS Code:
1. Abra a pasta do projeto.
2. Crie/ative a venv e instale dependências.
3. Vá em `Run and Debug` e execute `Streamlit: app`.

## Rodar no terminal (CLI)

Consulta por texto livre:

```bash
python Untitled-1.py \
  --query "deep learning" \
  --rows 20 \
  --filter type=journal-article \
  --filter has-references=true \
  --select DOI title issued \
  --mailto seu-email@exemplo.com \
  --format both \
  --out outputs/deep_learning
```

Consulta por DOI:

```bash
python Untitled-1.py \
  --doi 10.1038/s41586-020-2649-2 \
  --mailto seu-email@exemplo.com \
  --format both \
  --out outputs/paper
```

## Rodar no Streamlit

```bash
streamlit run streamlit_app.py
```

A interface permite:
- busca por query;
- metadados completos por DOI, ISBN, título da obra ou nome da revista (Crossref + Open Library), com exportação de todos os campos, MARC 21 (Koha) e Dublin Core;
- análise bibliométrica em todas as buscas: citações, índice h, Lotka, Bradford, palavras frequentes, assuntos e redes de coautoria e coocorrência;
- coleta multipágina para retornar mais resultados;
- escolha da estratégia de paginação (`cursor` recomendado para volume alto, ou `offset`);
- filtros no formato `key=value`;
- resumo automático da consulta (volume, anos e editora mais frequente);
- ranking de autores mais frequentes;
- ranking de termos mais frequentes nos títulos;
- informações técnicas da API (status, message-type, items-per-page e parâmetros enviados);
- gráficos de distribuição (anos, tipos, autores, termos, editoras e periódicos);
- cache de consultas (com botão para limpar cache);
- tabela otimizada com preview para evitar lentidão em datasets grandes;
- download dos resultados em JSON, CSV e Parquet.

### Metadados (DOI, ISBN, título ou revista)

A aba **Metadados** tem três modos de busca.

**DOI ou ISBN**: cole um identificador por linha (até 100). Aceita `10.xxxx/...`,
links `https://doi.org/...`, ISBN-10 ou ISBN-13, com ou sem hífens (o dígito verificador é conferido).

- **DOI**: consulta `/works/{doi}` na Crossref.
- **ISBN**: consulta `/works?filter=isbn:...` na Crossref, que só tem livros e capítulos com DOI registrado.
  Se não achar, consulta a [Open Library](https://openlibrary.org/developers/api) (opção ligada por padrão),
  onde estão muitos livros sem DOI, inclusive de editoras brasileiras.
- Campos: título, subtítulo, tipo, autores, editores, ano e data, periódico ou livro, volume, fascículo,
  páginas, edição, editora, local, ISSN, ISBN, idioma, assuntos, resumo, licença, financiadores,
  citações, referências e URL. A coluna **Fonte** diz de onde veio cada registro.
- Downloads: CSV, Excel, JSON bruto e referências em BibTeX (geradas pela Crossref, só para obras com DOI).

**Título da obra**: busca pelo título (`query.title` da Crossref), com tipo de obra (artigo, livro ou capítulo,
tese ou dissertação, trabalho em evento), autor e intervalo de anos opcionais. Pareceres e conjuntos de dados
são retirados dos resultados. Opcionalmente inclui livros da Open Library. Teses brasileiras raramente têm DOI;
para elas, a BDTD e o Oasisbr têm cobertura maior.

**Nome da revista**: busca no endpoint `/journals` da Crossref e mostra editora, ISSN impresso e eletrônico,
número de DOIs, anos com DOI e cobertura de resumos e referências. Use os acentos como no nome da revista.

**Todos os metadados**: além da tabela com os campos principais, os downloads trazem tudo o que a fonte devolveu:
o Excel tem as abas "Principais" e "Todos os campos" (inclusive a lista de referências), e há um CSV com todos
os campos e o JSON bruto.

**Exportar para catálogo (MARC 21 e Dublin Core)**: nos resultados e na ficha de cada obra.

| Formato | Para quê |
|---|---|
| MARC 21 (`.mrc`, ISO 2709, UTF-8) | Importar no **Koha**: Ferramentas → Preparar registros MARC para importação → Gerenciar registros preparados |
| MARCXML (`.xml`) | Também aceito pelo Koha e por outros sistemas |
| MARC texto (`.mrk`) | Formato do MarcEdit: ler, conferir, copiar ou converter |
| Dublin Core XML (`oai_dc`) | Repositórios (DSpace, OAI-PMH) |
| Dublin Core texto | Copiar e colar (`dc.title: ...`) |

Mapeamento MARC: 020 (ISBN), 024 7_ (DOI), 100/700 (autores invertidos, organizadores com `$e organizador`),
245 (título, subtítulo e responsabilidade, com `[et al.]` acima de 3 autores), 250, 264 _1, 300 (livros),
336/337/338, 502 (teses), 520 (resumo), 536 (financiadores), 540 (licença), 546 (idioma),
588 (fonte e data da consulta), 653 (assuntos não controlados), 773 (periódico ou livro de origem, com
volume, fascículo, páginas e ISSN) e 856 (link). Os registros saem em nível mínimo (Leader/17 = 7) e sem
pontuação ISBD (Leader/18 = c): **revise antes de incorporar ao acervo**, principalmente pontos de acesso,
assuntos controlados e os nomes da Open Library, que são invertidos automaticamente.

### Análise bibliométrica (em todas as buscas)

A aba **Busca por Query** e as buscas por DOI/ISBN e por título mostram um painel de análise
(a partir de 2 obras), calculado em `bibliometric.py`:

- **Indicadores**: obras, período, autores únicos, autores por obra, coautoria, citações (total, média, mediana,
  máxima, obras sem citação), índice h do conjunto, % com resumo, % com licença Creative Commons e média de referências.
- **Produção e citações**: obras por ano, citações por ano de publicação, obras mais citadas, tipos e idiomas.
- **Autores**: mais produtivos, mais citados e a distribuição de produtividade comparada à **Lei de Lotka**.
- **Periódicos e editoras**: mais frequentes e as zonas da **Lei de Bradford** (núcleo de periódicos).
- **Palavras e assuntos**: palavras e expressões de duas palavras mais frequentes em títulos e resumos
  (sem palavras vazias em português, inglês e espanhol e sem os termos da própria busca) e assuntos.
- **Redes**: coautoria, coocorrência de palavras e de assuntos (Graphviz, sem dependências extras).
- **Download**: Excel com uma aba por indicador, para usar em artigos e relatórios.

Citações = `is-referenced-by-count` da Crossref (citações entre obras com DOI). A Crossref não fornece dados de uso
(acessos ou downloads). A busca de revistas mostra um gráfico comparando os DOIs registrados.
Os resultados ficam guardados na sessão, então mexer nos controles do painel não apaga a busca.

A lógica fica em `metadata_lookup.py`; a conversão, em `catalog_export.py` (usa a biblioteca `pymarc`). A Crossref às vezes responde 429 (limite de consultas);
o app tenta de novo algumas vezes, e preencher o `mailto` na barra lateral ajuda.

Para análise maior, use por exemplo:
- `Rows por página = 200`
- `Páginas = 10`
- `Paginação = cursor`

## Abrir no Google Colab

[![Open In Colab](https://colab.research.google.com/assets/colab-badge.svg)](https://colab.research.google.com/github/lucaslmfbib/apicrossref/blob/main/notebooks/Crossref_Insight_Colab.ipynb)

Notebook direto:
- `notebooks/Crossref_Insight_Colab.ipynb`

## Se a busca não funcionar

Se a API retornar `400`, normalmente é por `select` ou `filter` inválido.

Exemplo de `select` válido:

```text
DOI,title,issued,type,publisher,container-title,author,references-count,is-referenced-by-count,subject
```

O app agora mostra os detalhes técnicos do erro para facilitar correção.

## Deploy no Streamlit Community Cloud

Repositório: [lucaslmfbib/apicrossref](https://github.com/lucaslmfbib/apicrossref)

1. Acesse [share.streamlit.io](https://share.streamlit.io/) e faça login com GitHub.
2. Clique em `New app`.
3. Configure:
   - Repository: `lucaslmfbib/apicrossref`
   - Branch: `main`
   - Main file path: `streamlit_app.py`
4. Clique em `Deploy`.

Depois do deploy, a plataforma gera uma URL pública do app.

## Observações

- `--filter` aceita `key=value` e pode ser repetido.
- `--select` reduz campos retornados pela API.
- `--mailto` é recomendado pela Crossref para identificação do cliente.
- Em `--format both`, o script salva `<out>.json` e `<out>.csv`.

## FAQ rápido

**Por que existe a opção de e-mail (`mailto`)?**  
A Crossref recomenda identificar quem está fazendo as requisições. Se houver uso indevido, erro recorrente ou necessidade de contato técnico, eles conseguem falar com o responsável.

**Por que usar filtros?**  
Filtros reduzem ruído e deixam a pesquisa precisa (ex.: só `journal-article`, por data, por idioma, por presença de referências). Isso melhora análise e desempenho.
