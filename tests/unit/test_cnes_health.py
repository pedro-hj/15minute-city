import json
from copy import deepcopy
from types import SimpleNamespace

import geopandas as gpd
import networkx as nx
import pytest
from shapely.geometry import box

from fifteen_minute_city.core.modules.locales import Region
from fifteen_minute_city.infrastructure import cnes
from fifteen_minute_city.infrastructure.cnes_services import load_cnes_health_services


def establishment(code="1234567", *, lat=-24.01, lon=-46.42, cnpj=None):
    return {
        "codigo_cnes": code,
        "nome_fantasia": "Unidade de saúde",
        "cnpj": cnpj,
        "codigo_tipo_unidade": 2,
        "localizacao": {
            "codigo_municipio_cnes": 354100,
            "latitude": lat,
            "longitude": lon,
        },
    }


def snapshot(*rows):
    return {
        "fonte": cnes.URL_CNES,
        "filtros": {"status": 1, "codigo_municipio": 354100},
        "conjunto_completo": True,
        "estabelecimentos": list(rows),
    }


def write_collection(path, *rows):
    path.write_text(
        json.dumps(cnes.prepare_geojson(snapshot(*rows), "3541000")),
        encoding="utf-8",
    )
    return path


@pytest.fixture
def network():
    graph = nx.MultiDiGraph(crs="EPSG:4326")
    graph.add_node(101, x=-46.42, y=-24.01)
    graph.add_node(202, x=-46.419, y=-24.01)
    graph.add_edge(101, 202, length=100.0, travel_time=600.0)
    graph.add_edge(202, 101, length=100.0, travel_time=600.0)
    boundary = gpd.GeoDataFrame(
        geometry=[box(-46.43, -24.02, -46.40, -24.00)], crs="EPSG:4326"
    )
    return graph, boundary


def test_geojson_preserves_units_without_cnpj_and_with_shared_cnpj():
    rows = [
        establishment("1"),
        establishment("2", cnpj="12345678000199"),
        establishment("3", cnpj="12345678000199"),
        establishment("3", cnpj="12345678000199"),
    ]
    result = cnes.prepare_geojson(snapshot(*rows), "3541000")
    assert [row["id"] for row in result["features"]] == [
        "0000001",
        "0000002",
        "0000003",
    ]
    assert result["features"][0]["geometry"]["coordinates"] == [-46.42, -24.01]
    assert result["metadata"]["duplicate_count"] == 1


@pytest.mark.parametrize("lat,lon", [(None, None), ("nan", -46), (91, -46), (0, 0)])
def test_invalid_coordinates_are_reported_not_mapped(lat, lon):
    result = cnes.prepare_geojson(snapshot(establishment(lat=lat, lon=lon)), "354100")
    assert result["features"] == []
    assert result["metadata"]["excluded"] == [
        {"codigo_cnes": "1234567", "motivo": "sem_coordenadas_validas"}
    ]


def test_rejects_partial_snapshot_and_wrong_municipality():
    partial = snapshot(establishment())
    partial["conjunto_completo"] = False
    with pytest.raises(ValueError, match="listagem completa"):
        cnes.prepare_geojson(partial, "354100")
    with pytest.raises(ValueError, match="não corresponde"):
        cnes.prepare_geojson(snapshot(establishment()), "3548500")
    foreign = establishment()
    foreign["localizacao"]["codigo_municipio_cnes"] = 354850
    with pytest.raises(ValueError, match="outro município"):
        cnes.prepare_geojson(snapshot(foreign), "354100")


def test_pagination_uses_record_offsets_and_normalizes_raw_api(monkeypatch):
    first = [
        {
            "codigo_cnes": i,
            "codigo_municipio": 354100,
            "nome_fantasia": f"Unidade {i}",
            "latitude_estabelecimento_decimo_grau": "-24.01",
            "longitude_estabelecimento_decimo_grau": "-46.42",
        }
        for i in range(1, 21)
    ]
    calls = []

    def page(parameters):
        calls.append(parameters)
        return first if parameters["offset"] == 0 else [{**first[0], "codigo_cnes": 21}]

    monkeypatch.setattr(cnes, "fetch_page", page)
    result = cnes.fetch_municipality("3541000")
    assert [call["offset"] for call in calls] == [0, 20]
    assert all(
        call["status"] == 1 and call["codigo_municipio"] == 354100 for call in calls
    )
    assert result["conjunto_completo"] is True
    assert result["quantidade"] == 21
    assert result["estabelecimentos"][0]["codigo_cnes"] == "0000001"


def test_repeated_api_page_does_not_loop_forever(monkeypatch):
    monkeypatch.setattr(
        cnes, "fetch_page", lambda _: [establishment(str(i)) for i in range(20)]
    )
    with pytest.raises(ValueError, match="repetiu"):
        cnes.fetch_municipality("354100")


def test_loader_reports_outside_boundary_and_far_from_network(tmp_path, network):
    graph, boundary = network
    path = write_collection(
        tmp_path / "health.geojson",
        establishment("1"),
        establishment("2", lon=-46.41),
        establishment("3", lon=-45),
    )
    loaded, report = load_cnes_health_services(graph, path, boundary)
    assert loaded.nodes_by_category == {"health": [101]}
    assert report["included"][0]["codigo_cnes"] == "0000001"
    assert report["included"][0]["snap_distance_m"] < 1
    assert [row["motivo"] for row in report["excluded"]] == [
        "fora_do_municipio",
        "distante_da_rede",
    ]
    assert len(report["sha256"]) == 64


def test_wrong_city_or_no_located_units_cannot_produce_false_coverage(
    tmp_path, network
):
    graph, boundary = network
    path = write_collection(tmp_path / "health.geojson", establishment(lon=-45))
    with pytest.raises(ValueError, match="Nenhum serviço"):
        load_cnes_health_services(graph, path, boundary)


def test_region_runs_existing_dijkstra_with_cnes_and_provenance(tmp_path, network):
    graph, boundary = network
    region = Region({"city": "Praia Grande", "country": "Brazil"})
    region._Region__graph = graph
    region._boundary = boundary
    region._graph_artifact = SimpleNamespace(
        region_pbf_path="unused.pbf", cache_key="test", pbf_checksum="test"
    )
    path = write_collection(tmp_path / "health.geojson", establishment())
    assert region.locate_services(cnes_health_path=path) == {"health": [101]}
    result = region.calculate_accessibility(include_details=True)
    assert result.node_report.categories["health"].coverage_percentage == 100
    registry = result.node_report.metadata["health_service_registry"]
    assert registry["included"][0]["codigo_cnes"] == "1234567"
    assert registry["included"][0]["graph_node_id"] == 101
    assert result.node_report.metadata["services"] == ["cnes"]


def test_experiment_rejects_other_categories_before_graph_load():
    region = Region({"city": "Praia Grande"})
    with pytest.raises(ValueError, match="somente --services health"):
        region.locate_services(["food"], cnes_health_path="health.geojson")


def test_cli_accepts_original_script_json_and_writes_safe_inspection_map(tmp_path):
    row = establishment()
    row["nome_fantasia"] = "</script><script>alert(1)</script>"
    path = tmp_path / "original.json"
    path.write_text(json.dumps(snapshot(row)), encoding="utf-8")
    destination = tmp_path / "pilot"
    assert (
        cnes.main(
            [
                "--municipio",
                "3541000",
                "--input",
                str(path),
                "--output-dir",
                str(destination),
            ]
        )
        == 0
    )
    assert (destination / "snapshot.json").exists()
    result = json.loads((destination / "health.geojson").read_text())
    assert result["features"][0]["properties"]["codigo_cnes"] == "1234567"
    html = (destination / "mapa.html").read_text()
    assert row["nome_fantasia"] not in html
    assert "textContent=text" in html
    with pytest.raises(SystemExit):
        cnes.main(
            [
                "--municipio",
                "3541000",
                "--input",
                str(path),
                "--output-dir",
                str(destination),
            ]
        )


def test_duplicate_geojson_identity_is_rejected(tmp_path, network):
    graph, boundary = network
    result = cnes.prepare_geojson(snapshot(establishment()), "354100")
    result["features"].append(deepcopy(result["features"][0]))
    path = tmp_path / "duplicate.geojson"
    path.write_text(json.dumps(result))
    with pytest.raises(ValueError, match="duplicado"):
        load_cnes_health_services(graph, path, boundary)
