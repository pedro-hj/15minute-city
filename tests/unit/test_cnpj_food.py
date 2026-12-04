import csv
import io
import json
from types import SimpleNamespace
from urllib.error import HTTPError

import geopandas as gpd
import networkx as nx
import pytest
from shapely.geometry import box

from fifteen_minute_city.core.modules.locales import Region
from fifteen_minute_city.infrastructure import cnpj_food as food
from fifteen_minute_city.infrastructure.cnes_services import load_registry_services


def record(identifier="57243846000170", cnae=5611201, **extra):
    return {
        "cnpj": identifier,
        "codigo_municipio_ibge": 3541000,
        "uf": "SP",
        "municipio": "PRAIA GRANDE",
        "situacao_cadastral": 2,
        "nome_fantasia": "Comércio",
        "razao_social": "Comércio de alimentos",
        "cnae_fiscal": cnae,
        "cnaes_secundarios": [],
        "opcao_pelo_mei": False,
        "descricao_tipo_de_logradouro": "RUA",
        "logradouro": "Rua de teste",
        "numero": "10",
        "complemento": "",
        **extra,
    }


def snapshot(*records):
    return {
        "complete": True,
        "source": "minha_receita",
        "source_url": food.API_URL,
        "municipality_code": "3541000",
        "uf": "SP",
        "queried_cnaes": sorted(food.RETAIL_CNAES | food.DINING_CNAES),
        "records": list(records),
    }


def reference(**changes):
    return {
        "latitude": "-24.01",
        "longitude": "-46.42",
        "ponto_fixo": "sim",
        "fonte": "Conferência do ponto comercial e do endereço",
        **changes,
    }


def test_api_retries_rate_limit_respecting_short_retry_after(monkeypatch):
    attempts, delays = [], []
    monkeypatch.setattr(food.time, "sleep", delays.append)

    def request(_request, **_kwargs):
        attempts.append(True)
        if len(attempts) == 1:
            raise HTTPError(
                food.API_URL, 429, "Too Many Requests", {"Retry-After": "2"}, None
            )
        return io.BytesIO(b'{"data": []}')

    monkeypatch.setattr(food, "urlopen", request)
    assert food.fetch_page({"municipio": "3541000"}) == {"data": []}
    assert len(attempts) == 2
    assert delays == [1.1, 2, 1.1]


def test_long_retry_after_stops_instead_of_retrying_early(monkeypatch):
    attempts = []
    monkeypatch.setattr(food.time, "sleep", lambda _: None)

    def request(_request, **_kwargs):
        attempts.append(True)
        raise HTTPError(
            food.API_URL, 429, "Too Many Requests", {"Retry-After": "120"}, None
        )

    monkeypatch.setattr(food, "urlopen", request)
    with pytest.raises(ValueError, match="Retry-After: 120"):
        food.fetch_page({"municipio": "3541000"})
    assert len(attempts) == 1


def test_mei_is_retained_by_default_and_not_inferred_from_nature():
    row = record(opcao_pelo_mei=True, codigo_natureza_juridica=2135)
    collection, rows = food.screen_snapshot(
        snapshot(row), locations={row["cnpj"]: reference()}
    )
    assert rows[0]["status"] == "aprovado"
    assert collection["features"][0]["properties"]["opcao_pelo_mei"] is True
    _, rows = food.screen_snapshot(
        snapshot(row), locations={row["cnpj"]: reference()}, exclude_mei=True
    )
    assert rows[0]["motivos"] == ["mei_excluido_por_opcao"]
    row["opcao_pelo_mei"] = False
    _, rows = food.screen_snapshot(
        snapshot(row), locations={row["cnpj"]: reference()}, exclude_mei=True
    )
    assert rows[0]["status"] == "aprovado"


def test_unknown_mei_does_not_pass_explicit_mei_exclusion():
    row = record(opcao_pelo_mei=None)
    collection, rows = food.screen_snapshot(
        snapshot(row), locations={row["cnpj"]: reference()}, exclude_mei=True
    )
    assert collection["features"] == []
    assert "situacao_mei_desconhecida" in rows[0]["motivos"]


def test_geocoded_address_alone_does_not_prove_a_fixed_shop():
    row = record()
    collection, rows = food.screen_snapshot(
        snapshot(row), locations={row["cnpj"]: reference(ponto_fixo="")}
    )
    assert collection["features"] == []
    assert rows[0]["motivos"] == ["ponto_fixo_nao_confirmado"]
    assert rows[0]["status"] == "pendente"


def test_box_kiosk_and_market_are_alerts_not_automatic_exclusions():
    row = record(complemento="BOX 12 - MERCADO MUNICIPAL")
    collection, rows = food.screen_snapshot(
        snapshot(row), locations={row["cnpj"]: reference()}
    )
    assert len(collection["features"]) == 1
    assert rows[0]["alertas_endereco"] == ["BOX", "MERCADO MUNICIPAL"]
    collection, rows = food.screen_snapshot(
        snapshot(row), locations={row["cnpj"]: reference()}, exclude_address_terms=True
    )
    assert not collection["features"]
    assert rows[0]["status"] == "excluido"


def test_ambulant_cnae_excluded_even_when_it_is_secondary():
    row = record(cnaes_secundarios=[{"codigo": 5612100}])
    collection, rows = food.screen_snapshot(
        snapshot(row), locations={row["cnpj"]: reference()}
    )
    assert collection["features"] == []
    assert rows[0]["motivos"] == ["cnae_ambulante"]


@pytest.mark.parametrize("code", [4713002, 4729601, 4789099, 5620101, 5620104])
def test_unrelated_retail_tobacco_or_home_delivery_not_implicitly_included(code):
    collection, rows = food.screen_snapshot(snapshot(record(cnae=code)))
    assert collection["features"] == []
    assert rows[0]["status"] == "excluido"


def test_bakery_production_and_secondary_food_activities_are_selected():
    rows = [
        record(cnae=1091102),
        record("60872504000123", cnae=9999999, cnaes_secundarios=[{"codigo": 4724500}]),
    ]
    _, result = food.screen_snapshot(snapshot(*rows))
    assert [row["cnaes_alimentacao"] for row in result] == [["1091102"], ["4724500"]]
    assert all(row["status"] == "pendente" for row in result)


def test_retail_only_is_explicit_and_replay_cannot_expand_an_incomplete_scope():
    _, rows = food.screen_snapshot(snapshot(record()), retail_only=True)
    assert rows[0]["status"] == "excluido"
    narrow = snapshot(record(cnae=4711302))
    narrow["queried_cnaes"] = sorted(food.RETAIL_CNAES)
    with pytest.raises(ValueError, match="não cobre"):
        food.screen_snapshot(narrow)


def test_cursor_is_replayed_verbatim_and_private_shareholder_data_not_retained(
    monkeypatch,
):
    calls = []
    cursor = "opaque+not/an/offset=0"

    def page(parameters):
        calls.append(dict(parameters))
        if "cursor" not in parameters:
            return {
                "data": [record(qsa=[{"nome_socio": "Not retained"}])],
                "cursor": cursor,
            }
        return {"data": [record("60872504000123", cnae=4724500)]}

    monkeypatch.setattr(food, "fetch_page", page)
    result = food.municipal_search("3541000", "SP")
    assert calls[1]["cursor"] == cursor
    assert calls[0]["municipio"] == "3541000"
    assert result["complete"] is True
    assert result["pages"] == 2
    assert len(result["records"]) == 2
    assert "qsa" not in result["records"][0]


def test_repeated_cursor_and_wrong_municipality_fail(monkeypatch):
    monkeypatch.setattr(
        food, "fetch_page", lambda _: {"data": [record()], "cursor": "same"}
    )
    with pytest.raises(ValueError, match="Paginação"):
        food.municipal_search("3541000", "SP")
    monkeypatch.setattr(
        food, "fetch_page", lambda _: {"data": [record(codigo_municipio_ibge=3548500)]}
    )
    with pytest.raises(ValueError, match="outro município"):
        food.municipal_search("3541000", "SP")


def test_partial_snapshot_and_conflicting_location_references_are_rejected(tmp_path):
    partial = snapshot(record())
    partial["complete"] = False
    with pytest.raises(ValueError, match="coleta completa"):
        food.screen_snapshot(partial)
    path = tmp_path / "locations.csv"
    with path.open("w", newline="") as stream:
        writer = csv.DictWriter(
            stream, fieldnames=["cnpj", "latitude", "longitude", "ponto_fixo", "fonte"]
        )
        writer.writeheader()
        for _ in range(2):
            writer.writerow({"cnpj": "57243846000170", **reference()})
    with pytest.raises(ValueError, match="repetido"):
        food.read_locations(path)


def test_food_destinations_run_dijkstra_and_require_physical_confirmation(tmp_path):
    row = record()
    collection, _ = food.screen_snapshot(
        snapshot(row), locations={row["cnpj"]: reference()}
    )
    path = tmp_path / "food.geojson"
    path.write_text(json.dumps(collection))
    graph = nx.MultiDiGraph(crs="EPSG:4326")
    graph.add_node(101, x=-46.42, y=-24.01)
    graph.add_node(202, x=-46.419, y=-24.01)
    graph.add_edge(101, 202, length=100.0, travel_time=600.0)
    graph.add_edge(202, 101, length=100.0, travel_time=600.0)
    boundary = gpd.GeoDataFrame(
        geometry=[box(-46.43, -24.02, -46.40, -24)], crs="EPSG:4326"
    )
    region = Region({"city": "Praia Grande", "country": "Brazil"})
    region._Region__graph = graph
    region._boundary = boundary
    region._graph_artifact = SimpleNamespace(
        region_pbf_path="unused.pbf", cache_key="test", pbf_checksum="test"
    )
    assert region.locate_services(cnpj_food_path=path) == {"food": [101]}
    outcome = region.calculate_accessibility()
    assert outcome.node_report.categories["food"].coverage_percentage == 100
    assert (
        outcome.node_report.metadata["food_service_registry"]["included"][0]["cnpj"]
        == row["cnpj"]
    )
    from fifteen_minute_city.infrastructure.cnes import prepare_geojson

    health = prepare_geojson(
        {
            "conjunto_completo": True,
            "filtros": {"status": 1, "codigo_municipio": 354100},
            "estabelecimentos": [
                {
                    "codigo_cnes": "1234567",
                    "nome_fantasia": "Clínica",
                    "localizacao": {
                        "codigo_municipio_cnes": 354100,
                        "latitude": -24.01,
                        "longitude": -46.42,
                    },
                }
            ],
        },
        "3541000",
    )
    health_path = tmp_path / "health.geojson"
    health_path.write_text(json.dumps(health))
    region.locate_services(cnes_health_path=health_path, cnpj_food_path=path)
    combined = region.calculate_accessibility()
    assert set(combined.node_report.categories) == {"health", "food"}
    assert combined.node_report.metadata["services"] == ["cnes", "cnpj_food"]
    assert "health_service_registry" in combined.node_report.metadata
    assert "food_service_registry" in combined.node_report.metadata
    collection["features"][0]["properties"]["physical_location_confirmed"] = False
    path.write_text(json.dumps(collection))
    with pytest.raises(ValueError, match="sem confirmação"):
        load_registry_services(
            graph, path, boundary, category="food", source="cnpj_food"
        )


def test_collector_writes_report_and_keeps_unconfirmed_records_out_of_map(tmp_path):
    path = tmp_path / "input.json"
    path.write_text(json.dumps(snapshot(record())), encoding="utf-8")
    output = tmp_path / "pilot"
    assert (
        food.main(
            [
                "--municipio",
                "3541000",
                "--uf",
                "SP",
                "--input",
                str(path),
                "--output-dir",
                str(output),
            ]
        )
        == 0
    )
    report = json.loads((output / "report.json").read_text())
    assert report["metadata"]["counts"] == {"aprovado": 0, "pendente": 1, "excluido": 0}
    assert json.loads((output / "food.geojson").read_text())["features"] == []
    assert (output / "candidatos.csv").exists()
    html = (output / "mapa.html").read_text()
    assert "Alimentação · CNPJ" in html
    assert "p.codigo_cnes" not in html
