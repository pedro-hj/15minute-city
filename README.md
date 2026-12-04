# 15minute-city

Aplicação Python para medir a acessibilidade a serviços essenciais pela rede
caminhável, comparando uma análise ponderada pela população com a abordagem
tradicional que atribui o mesmo peso a todos os nós do grafo.

## Requisitos

- Python 3.12 ou superior;
- [uv](https://docs.astral.sh/uv/);
- `osmium-tool` disponível no terminal;
- um arquivo OpenStreetMap no formato `.osm.pbf`;
- uma grade populacional geográfica, incluindo ZIPs de shapefile do IBGE.

## Instalação

```bash
git clone https://github.com/pedro-hj/15minute-city.git
cd 15minute-city
uv sync
```

## Normalização de grades populacionais

O normalizador converte grades geográficas, como Shapefile ou GeoPackage,
para um único formato com **ID**, **LOCATION** (geometria) e **POPULATION**
(habitantes). Basta informar as colunas de ID e população; o sistema encontra
automaticamente a geometria e preserva o CRS original. Quando não houver
coluna identificadora, use `--id-column "SEM-ID"` para criar IDs sequenciais.
Para descobrir os nomes das colunas, execute o comando com
`--input ARQUIVO --list-columns`, sem informar os demais argumentos.

```bash
uv run fifteen-minute-city-normalize-population \
  --input data/input/france/france_metro/carreaux_200m_met.shp \
  --id-column idcar_200m \
  --population-column ind \
  --output data/normalized/france.gpkg
```

Para utilizar o arquivo na CLI principal, informe
`--population-grid data/normalized/france.gpkg --population-column POPULATION --population-id-column ID`.
O recorte municipal e as reprojeções necessárias ao roteamento são feitos na
CLI principal, não no normalizador.

Consulte o **[manual de normalização](docs/POPULATION_NORMALIZATION.md)**
para os formatos aceitos e exemplos adicionais.

## Execução

```bash
uv run fifteen-minute-city \
  --city "Praia Grande" \
  --state "São Paulo" \
  --pbf data/input/brazil.osm.pbf \
  --population-grid data/input/grade_id25.zip \
  --population-column TOTAL \
  --population-id-column ID_UNICO
```

O limite municipal é obtido por geocodificação. Para evitar essa consulta,
forneça um arquivo geográfico local:

```bash
--boundary data/input/praia-grande.geojson
```

As categorias podem ser restringidas com:

```bash
--services health education food culture
```

Use `uv run fifteen-minute-city --help` para consultar todas as opções.

### Experimento: saúde pelo CNES

O piloto de Praia Grande/SP permite consultar as unidades de saúde com o fluxo
do `api-cnpj.py`, gerar GeoJSON e mapa HTML e usar esses pontos como destinos
na rede OSM. Consulte os [comandos para Linux e PowerShell](docs/CNES_HEALTH_EXPERIMENT.md).

```bash
uv run fifteen-minute-city-cnes-health --municipio 3541000 \
  --output-dir data/input/cnes/praia-grande-piloto
```

O JSON completo do script original pode ser importado com `--input`.
Na análise, use `--services health --cnes-health CAMINHO/health.geojson`.

O [piloto de alimentação por CNPJ](docs/CNPJ_FOOD_EXPERIMENT.md) consulta
gratuitamente a busca municipal do Minha Receita, inclui restaurantes e bares
e separa candidatos pendentes, excluídos e pontos fixos com referência informada.
Use `fifteen-minute-city-cnpj-food` para a coleta e `--cnpj-food` para a análise.

### Formato da saída

O modo padrão é o `simple`. Ele mostra somente a localização solicitada e os
resultados ponderados pela população:

```json
{
  "location": {
    "city": "Praia Grande",
    "state": "São Paulo",
    "country": "Brazil"
  },
  "category_results": {
    "health": 82.5,
    "education": 71.0,
    "food": 88.25,
    "culture": 54.75
  },
  "overall_result": 49.5
}
```

Cada resultado é uma porcentagem de `0` a `100`: nas categorias, representa a
parcela da população que alcança aquele tipo de serviço dentro do limite de
tempo; no resultado geral, representa a parcela que alcança todas as categorias.

Para obter os indicadores completos e a comparação com a análise que atribui o
mesmo peso a cada nó do grafo, acrescente:

```bash
--output-mode detailed
```

Dentro de `comparison`, todas as diferenças seguem a operação indicada no próprio
JSON: `population_report - node_report`. Um valor positivo significa que o
indicador ponderado pela população foi maior; um valor negativo significa que o
indicador por nós foi maior. A unidade é ponto percentual.

## Fluxo da análise

```text
PBF + limite municipal
        ↓
grafo caminhável com tempos de percurso
        ↓
serviços agrupados em health, education, food e culture
        ↓
grade populacional recortada e associada aos nós
        ↓
Dijkstra com múltiplas fontes por categoria
        ↓
cobertura populacional em até 15 minutos
        ↓
comparação com a abordagem não ponderada por nós
        ↓
JSON separado por município e execução
```

## Saída

Por padrão, cada execução gera um arquivo em:

```text
data/output/<municipio-estado>/<data-e-hora>.json
```

No modo `simple`, o JSON contém somente os resultados ponderados pela população.
No modo `detailed`, contém também o relatório por nós e as diferenças em pontos
percentuais entre as duas estratégias.

## Testes

```bash
uv run pytest
uv run ruff check src tests
uv run ruff format --check src tests
```

## API de leitura

A API FastAPI disponibiliza consultas aos indicadores já calculados e
persistidos, sem executar novas análises geográficas. Para consultar
`/api/v1/`, informe a credencial `X-API-Key` fornecida pelo administrador.

```bash
uv run fifteen-minute-city-api
```

O manual de referência reúne exclusivamente os capítulos **1 a 4**:
catálogo de endpoints, estratégias e indicadores, exemplos de respostas
e códigos de erro. O PDF usa a família tipográfica **Montserrat**.

- **[Manual de referência da API (PDF)](docs/API-manual.pdf)** - versão para consulta e impressão.
- **[Manual de referência da API (Markdown)](docs/API.md)** - fonte para manutenção manual da documentação.

A documentação interativa do FastAPI também está disponível em
`http://127.0.0.1:8000/docs` na VPS. O acesso externo a esta rota
depende da configuração do Nginx.

### Política de manutenção da documentação

A documentação em `docs/API.md` é mantida manualmente e pode ser atualizada
em um pull request separado das alterações funcionais da API. A atualização
do manual e a geração do PDF não são pré-requisitos para o deploy.

O CI/CD mantém as verificações de qualidade e os testes funcionais, mas não
verifica a presença de endpoints e métricas no manual nem a estrutura dos
capítulos. O PDF não é regenerado ou publicado automaticamente; sua versão
disponível no repositório corresponde à última geração manual ou automática
já realizada.

Para gerar a versão PDF manualmente em um ambiente Linux com o pacote
`fonts-montserrat` instalado:

```bash
uv run --no-project --with reportlab==4.4.9 \
  python scripts/generate_api_manual.py
```

## Simulações no servidor

A API de homologação aceita `POST /api/v1/executions/{execution_id}/simulate`
com um ou mais serviços hipotéticos (`category`, `latitude`, `longitude`
e `name` opcional). A VPS executa Dijkstra incremental e devolve em JSON
**somente as categorias afetadas**, cada uma com `population` e `nodes`,
`before`, `after` e `coverage_delta_percentage_points`.

O PostgreSQL mantém os resultados da análise real, enquanto o arquivo
interno `FMC1` permite carregar tempos, população e grafo em cache na API.
Nenhuma alteração é feita nos dados originais durante uma simulação;
o cliente **não precisa baixar FMC1** nem executar JavaScript ou Node.js.

Em novas análises com `--enable-db` e migração `c15fbc26e001`, a CLI
**gera o FMC1 automaticamente**, depois de concluir a persistência no banco.
Para execuções anteriores, o exportador manual continua disponível.
Consulte [geração automática, localização do código e exemplos da
API](docs/SIMULATIONS.md).
