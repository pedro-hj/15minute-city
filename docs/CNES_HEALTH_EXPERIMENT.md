# Piloto de saúde em Praia Grande/SP

Branch: `experiment/cnpj-health-services`.

O piloto adapta a listagem municipal do `api-cnpj.py` fornecido pelo usuário.
A fonte dessa listagem é o **CNES/Ministério da Saúde**; CNPJ e CNPJ da
mantenedora são atributos opcionais das unidades. A consulta individual à
BrasilAPI não é necessária. As coordenadas vêm do próprio CNES.

O experimento usa todas as unidades ativas retornadas pela consulta municipal,
inclusive as sem CNPJ próprio. O identificador é o código CNES: nomes ou CNPJs
iguais não eliminam unidades diferentes. Não há, nesta primeira versão, uma
equivalência entre tipos CNES e tags OSM. Assim, a comparação mede a mudança
de conjunto de destinos e pode também refletir diferenças de classificação.

## 1. Preparar o ambiente

```bash
git fetch origin
git switch experiment/cnpj-health-services
uv sync --locked --all-groups
```

Os comandos deste documento não habilitam persistência no banco. O uso
normal do projeto, sem `--cnes-health`, continua buscando os serviços no PBF.

## 2. Buscar as unidades e gerar o mapa

Praia Grande/SP: IBGE `3541000`, código municipal CNES `354100`.

Linux:

```bash
uv run fifteen-minute-city-cnes-health \
  --municipio 3541000 \
  --output-dir data/input/cnes/praia-grande-piloto
```

PowerShell:

```powershell
uv run fifteen-minute-city-cnes-health `
  --municipio 3541000 `
  --output-dir data/input/cnes/praia-grande-piloto
```

É criada uma pasta nova contendo:

| Arquivo | Conteúdo |
| --- | --- |
| `snapshot.json` | Listagem normalizada, filtros, data da coleta e informação de paginação completa. |
| `health.geojson` | Pontos com nome, CNES, CNPJ, tipo de unidade, localização e metadados de origem. |
| `mapa.html` | Mapa de inspeção: abrir no navegador e clicar nos marcadores. |

O mapa embute os pontos; a biblioteca Leaflet e o fundo cartográfico requerem
internet. A atribuição ao CNES e ao OpenStreetMap aparece no mapa.
As coordenadas inválidas ou ausentes são relacionadas em
`health.geojson → metadata.excluded`; não são inventadas coordenadas para elas.
O mapa de inspeção exibe os pontos válidos antes do recorte pelo limite municipal
e da verificação de distância até o grafo, feitas na etapa de análise.

Se a API falhar, o comando termina com erro e não publica uma listagem parcial.
A consulta não é apresentada como completa quando a API repete a mesma página.
Não existe atualização implícita durante a análise: ela usa o arquivo preparado.
Escolha outra pasta para uma nova coleta; a anterior não é sobrescrita.

### Aproveitar o JSON do script original

O JSON produzido pelo script fornecido também é aceito. Gere-o com
`--municipio 3541000 --todos --json`, sem `--offset`, e salve em UTF-8.
No Windows PowerShell 5, use `Out-File -Encoding utf8` para evitar UTF-16.
O script original pode continuar no local em que você já o utiliza.

Linux:

```bash
uv run fifteen-minute-city-cnes-health \
  --municipio 3541000 \
  --input data/input/cnes-original-praia-grande.json \
  --output-dir data/input/cnes/praia-grande-importado
```

PowerShell:

```powershell
uv run fifteen-minute-city-cnes-health `
  --municipio 3541000 `
  --input data/input/cnes-original-praia-grande.json `
  --output-dir data/input/cnes/praia-grande-importado
```

`--tipo-unidade CODIGO` permite restringir uma **nova consulta à API**.
O código escolhido é registrado nos filtros. Essa opção não é combinada com
`--input`, que já contém os filtros da coleta original.

## 3. Calcular a acessibilidade usando CNES

Ajuste os caminhos do PBF e da grade para os arquivos disponíveis na máquina.
O PBF continua fornecendo a rede caminhável; neste modo os destinos de saúde
vêm exclusivamente do `health.geojson`, sem somar os serviços OSM.
As demais categorias ficam fora deste experimento.

O [piloto de alimentação por CNPJ](CNPJ_FOOD_EXPERIMENT.md) também permite
combinar as duas fontes usando `--services health food`, `--cnes-health` e
`--cnpj-food`. Os comandos abaixo continuam testando somente saúde.

Linux:

```bash
uv run fifteen-minute-city \
  --city "Praia Grande" --state "São Paulo" --country Brazil \
  --pbf data/input/brazil.osm.pbf \
  --population-grid data/input/grade_id25.zip \
  --population-column TOTAL --population-id-column ID_UNICO \
  --services health \
  --cnes-health data/input/cnes/praia-grande-piloto/health.geojson \
  --cnes-max-snap-distance-m 250 \
  --output-mode detailed \
  --output data/output/praia-grande-cnes-health.json
```

PowerShell:

```powershell
uv run fifteen-minute-city `
  --city "Praia Grande" --state "São Paulo" --country Brazil `
  --pbf data/input/brazil.osm.pbf `
  --population-grid data/input/grade_id25.zip `
  --population-column TOTAL --population-id-column ID_UNICO `
  --services health `
  --cnes-health data/input/cnes/praia-grande-piloto/health.geojson `
  --cnes-max-snap-distance-m 250 `
  --output-mode detailed `
  --output data/output/praia-grande-cnes-health.json
```

Somente pontos cobertos pelo polígono municipal são usados. A distância entre
o ponto e seu nó mais próximo é medida em metros em um CRS projetado; pontos
além do limite configurado são excluídos. A análise falha se nenhum serviço
passar por essas verificações, em vez de produzir cobertura com dados inválidos.
Os 250 metros são um parâmetro inicial do piloto, não uma precisão garantida.

Nos relatórios detalhados, `metadata.health_service_registry` contém:

- Fonte, filtros, resumo da preparação e checksum do arquivo utilizado.
- Unidades incluídas, com CNES, CNPJ, tipo, nó OSM e distância até a rede.
- Unidades excluídas, com motivo: sem coordenadas, fora do município ou distantes
  da rede.

O tempo entre a coordenada do estabelecimento e o nó associado não é acrescentado
ao Dijkstra, seguindo o comportamento atual do projeto. O limite de distância
serve para controlar a associação neste piloto.

Para comparar com a referência OSM, repita a análise sem `--cnes-health`, mantendo
`--services health`, os mesmos arquivos, limite municipal, velocidade e tempo
máximo; escolha outro `--output`, por exemplo
`data/output/praia-grande-osm-health.json`.

Com `--enable-db`, o fluxo existente salva uma nova execução e seus serviços.
CNES/CNPJ e a origem ficam nos metadados dessa execução; este piloto não altera
o esquema da tabela `service`. Não é criado um cadastro global permanente.

## Validação

```bash
uv run pytest tests/unit/test_cnes_health.py tests/unit/test_service_categories.py tests/unit/test_main.py
uv run ruff check .
uv run ruff format --check .
```

Os testes automatizados usam respostas artificiais, sem depender da API CNES
nem gravar no banco. A consulta real depende da disponibilidade da API e a
análise real também depende dos arquivos PBF e de população da máquina.

Referência da fonte: <https://apidadosabertos.saude.gov.br/v1/#/CNES>.
