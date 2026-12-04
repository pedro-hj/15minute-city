# Alimentação por CNPJ: piloto de Praia Grande

O piloto inclui mercados, padarias, açougues, hortifrutis e outros comércios
de alimentos, além de restaurantes, lanchonetes, cafeterias e bares.

A coleta usa gratuitamente a **busca paginada do Minha Receita**, que publica
os dados abertos da Receita Federal. A busca permite município IBGE, UF e CNAEs
principais ou secundários. A enumeração só é marcada como completa após consumir
todos os cursores. Isso significa completude da consulta nessa fonte, não uma
garantia de que todos os estabelecimentos da cidade estão representados nela.

Documentação: <https://docs.minhareceita.org/como-usar/#busca-paginada>.
Essa funcionalidade está em testes no provedor e pode responder HTTP 429.
O cliente faz chamadas sequenciais com intervalo, até 1.024 registros por página
e no máximo três tentativas para HTTP 429/502/503/504. Respeita `Retry-After`:
se a espera solicitada ultrapassar 30 segundos ou vier como data HTTP, encerra
informando o intervalo para o operador tentar mais tarde.
Falhas interrompem a coleta com erro; resultados parciais não são publicados.

## Regras do piloto

| Regra | Comportamento |
| --- | --- |
| Município e UF | Correspondência exata com os dados retornados pela API. |
| Situação cadastral | Somente CNPJs ativos podem ser aprovados. |
| Atividade | Subclasses explícitas, consultadas no CNAE principal e nos secundários. |
| Ambulantes | A presença de `5612100` exclui o registro, mesmo como atividade secundária. É uma regra conservadora, que também pode excluir negócios de atuação mista. |
| MEI | Preservado por padrão. `--exclude-mei` usa o indicador de opção pelo MEI; natureza jurídica `2135` não é usada como substituto. Sem indicador, essa opção deixa o registro pendente. |
| Box, quiosque e mercado municipal | Geram alertas no endereço; não excluem por padrão. `--exclude-address-terms` habilita a exclusão por esses termos. |
| Ponto fixo | Exige uma referência explícita, com fonte, confirmação de ponto fixo e coordenadas válidas. Geocodificação sozinha não confirma atendimento presencial. |

Não se selecionam indiscriminadamente todos os CNAEs dos grupos 47.1, 47.2
ou da divisão 56. Isso incluiria lojas de departamentos, tabacarias ou serviços
de alimentação destinados a empresas, eventos e entregas em domicílio.

São selecionados:

- Varejo e padarias: `1091102`, `4711301`, `4711302`, `4712100`, `4721102`,
  `4721103`, `4721104`, `4722901`, `4722902`, `4723700`, `4724500`, `4729602`,
  `4729699`.
- Restaurantes e similares: `5611201`.
- Lanchonetes, casas de chá e de sucos: `5611203`.
- Bares com e sem entretenimento: `5611205` e `5611204`.

`--retail-only` restringe o coletor ao primeiro conjunto.
`4789099` não é um identificador geral de feirantes: não faz parte da lista
positiva de alimentação e não é usado como veto se o mesmo CNPJ também tiver
um CNAE de alimentação selecionado.

## 1. Preparar a branch na VPS

Execute no shell Linux da VPS, inclusive quando conectado por SSH pelo Windows:

```bash
cd /opt/15minute-city-staging
git fetch origin
git switch experiment/cnpj-health-services
git pull --ff-only origin experiment/cnpj-health-services
uv sync --locked --all-groups
```

## 2. Consultar Praia Grande/SP

Linux:

```bash
uv run fifteen-minute-city-cnpj-food \
  --municipio 3541000 --uf SP \
  --output-dir data/input/cnpj/praia-grande-coleta
```

PowerShell (execução local):

```powershell
uv run fifteen-minute-city-cnpj-food `
  --municipio 3541000 --uf SP `
  --output-dir data/input/cnpj/praia-grande-coleta
```

Escolha uma pasta nova a cada processamento. São gerados:

| Arquivo | Finalidade |
| --- | --- |
| `snapshot.json` | Registros relevantes e metadados da consulta completa, para repetir a triagem sem consultar a API novamente. Não inclui QSA ou contatos. |
| `report.json` | Cada CNPJ, classificação, motivos e alertas. |
| `candidatos.csv` | Lista para inspeção e preenchimento das referências de localização. |
| `food.geojson` | Somente pontos aprovados para o cálculo. |
| `mapa.html` | Mapa de inspeção dos pontos aprovados, com atribuição ao OSM e à fonte cadastral. |

Na primeira coleta, sem referências de locais, é esperado que os candidatos
fiquem **pendentes**, sem aparecer como destinos no GeoJSON/mapa. O coletor
não gera automaticamente coordenadas nem comprovação de ponto fixo que não
existam na fonte. Isso evita colocar no mapa a residência de um feirante
como se fosse uma loja.

### Alternativa sem depender da API: arquivos oficiais CSV/ZIP

Também é possível processar diretamente os arquivos abertos da Receita Federal.
Use as tabelas **Estabelecimentos**, **Municipios** e, para identificar MEIs,
**Simples**, todas da mesma competência. Não é preciso importar um banco nacional:
o script percorre os arquivos em fluxo, retendo somente os candidatos municipais.
O processamento dos arquivos nacionais pode levar tempo, mas não depende de uma API.

Coloque todas as partes de Estabelecimentos em uma pasta exclusiva. Para buscar
todos os registros da cidade, forneça todas as partes da competência; uma parte
isolada não garante cobertura municipal. O código da tabela Municipios é o da
RFB, diferente do IBGE: o script resolve o nome informado e filtra também pela UF.
Confira que `--rfb-city` e `--municipio` identificam a mesma cidade.

Linux:

```bash
uv run fifteen-minute-city-cnpj-food \
  --municipio 3541000 --uf SP --rfb-city "Praia Grande" \
  --rfb-establishments data/input/rfb/estabelecimentos \
  --rfb-municipalities data/input/rfb/Municipios.zip \
  --rfb-simples data/input/rfb/Simples.zip \
  --output-dir data/input/cnpj/praia-grande-rfb
```

PowerShell:

```powershell
uv run fifteen-minute-city-cnpj-food `
  --municipio 3541000 --uf SP --rfb-city "Praia Grande" `
  --rfb-establishments data/input/rfb/estabelecimentos `
  --rfb-municipalities data/input/rfb/Municipios.zip `
  --rfb-simples data/input/rfb/Simples.zip `
  --output-dir data/input/cnpj/praia-grande-rfb
```

Os arquivos também podem ser informados individualmente após
`--rfb-establishments`. O leitor aceita CSV sem cabeçalho, separado por ponto
e vírgula, codificado em Latin-1, ou esses arquivos dentro dos ZIPs oficiais.
`--rfb-simples` é opcional; sem ele, a situação MEI fica desconhecida, não é
inferida pelo nome ou pela natureza jurídica. O escopo dos arquivos fornecidos
é registrado nos metadados, e duplicações entre partes são rejeitadas.

Fonte: <https://www.gov.br/receitafederal/pt-br/acesso-a-informacao/dados-abertos/cadastros>.

## 3. Informar as referências de pontos fixos

Use um CSV em UTF-8, separado por vírgulas, com as colunas:

```csv
cnpj,latitude,longitude,ponto_fixo,fonte
```

Você pode copiar `candidatos.csv`, preencher `latitude`, `longitude`,
`ponto_fixo` (`sim` ou `não`) e `fonte` e utilizá-lo diretamente.
O CNPJ precisa permanecer completo, como texto, preservando zeros iniciais.
As coordenadas devem estar em WGS84, com ponto decimal.

As referências podem vir de conferência de campo, cadastro municipal de
licenciamento ou outra base que identifique a unidade e seu endereço. Registre
em `fonte` o documento, URL ou procedimento e a data da verificação. Confira
se o endereço e as coordenadas se referem ao mesmo estabelecimento.

O **Cadastur pode complementar a verificação**, mas a ausência nele não é
motivo de exclusão: o cadastro é facultativo para restaurantes, cafeterias e
bares e não constitui uma lista completa de supermercados, mercearias etc.
O piloto não consulta a API restrita do Conecta nem importa automaticamente
as planilhas de formatos variados do Cadastur.

Referência: <https://dados.turismo.gov.br/pt_BR/dataset/restaurantes-cafeterias-e-bares>.

Linux:

```bash
uv run fifteen-minute-city-cnpj-food \
  --municipio 3541000 --uf SP \
  --input data/input/cnpj/praia-grande-coleta/snapshot.json \
  --locations data/input/cnpj/locais-conferidos.csv \
  --output-dir data/input/cnpj/praia-grande-conferido
```

PowerShell:

```powershell
uv run fifteen-minute-city-cnpj-food `
  --municipio 3541000 --uf SP `
  --input data/input/cnpj/praia-grande-coleta/snapshot.json `
  --locations data/input/cnpj/locais-conferidos.csv `
  --output-dir data/input/cnpj/praia-grande-conferido
```

Os filtros `--exclude-mei` e `--exclude-address-terms` são opcionais e podem
ser usados nessa repetição, permitindo medir quantos registros eliminariam.
Eles não transformam registros sem confirmação em pontos fixos comprovados.

## 4. Calcular somente alimentação

Linux, com os caminhos informados para a VPS:

```bash
uv run fifteen-minute-city \
  --city "Praia Grande" --state "São Paulo" --country Brazil \
  --pbf ../15minute-city/data/input/brazil/brazil-mapa.osm.pbf \
  --population-grid ../15minute-city/data/input/brazil/brasil-censo-2022.gpkg \
  --population-column POPULATION --population-id-column ID \
  --services food \
  --cnpj-food data/input/cnpj/praia-grande-conferido/food.geojson \
  --output-mode detailed \
  --output data/output/praia-grande-cnpj-food.json
```

PowerShell, adaptando os caminhos à máquina local:

```powershell
uv run fifteen-minute-city `
  --city "Praia Grande" --state "São Paulo" --country Brazil `
  --pbf ../15minute-city/data/input/brazil/brazil-mapa.osm.pbf `
  --population-grid ../15minute-city/data/input/brazil/brasil-censo-2022.gpkg `
  --population-column POPULATION --population-id-column ID `
  --services food `
  --cnpj-food data/input/cnpj/praia-grande-conferido/food.geojson `
  --output-mode detailed `
  --output data/output/praia-grande-cnpj-food.json
```

O limite municipal e a distância máxima até o nó são verificados pelo mesmo
carregador do piloto CNES. A opção `--service-max-snap-distance-m`, cujo
padrão é 250 metros, controla essa distância. O nome anterior
`--cnes-max-snap-distance-m` continua aceito como alias.
Os metadados detalhados incluem `food_service_registry`, com CNPJ, nó associado,
distância e exclusões. O comando falha se nenhum ponto passar pelas validações.

É possível combinar as duas fontes externas informando `--services health food`,
`--cnes-health CAMINHO/health.geojson` e `--cnpj-food CAMINHO/food.geojson`.
Esses modos usam somente os destinos dos arquivos; não somam os POIs OSM.

## Mudança no escopo da categoria food

Conforme solicitado, a referência OSM dessa branch também passou a incluir
`restaurant`, `fast_food`, `cafe`, `bar` e `pub`. Resultados anteriores que
consideravam somente compra de alimentos não são uma referência equivalente.
As listas CNAE e OSM não são correspondências perfeitas; os metadados registram
os critérios usados em cada execução.

## Testes

```bash
uv run pytest tests/unit/test_cnpj_food.py tests/unit/test_cnes_health.py
uv run ruff check .
uv run ruff format --check .
```

Os testes verificam cursores opacos, falha de paginação, município, CNAEs
secundários, exclusão de ambulantes, filtros opcionais e preservação de MEIs
com ponto fixo, relatórios, GeoJSON e cálculo pelo Dijkstra com dados artificiais.
