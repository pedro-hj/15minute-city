"""Load prepared CNES health and approved CNPJ food points into the graph."""

from __future__ import annotations

import hashlib
import json
from math import isfinite
from pathlib import Path

import geopandas as gpd
import networkx as nx
import osmnx as ox
from shapely.geometry import Point

from fifteen_minute_city.infrastructure.cnes import cnes_id, coordinates
from fifteen_minute_city.infrastructure.cnpj_food import cnpj_key
from fifteen_minute_city.infrastructure.osm.services import (
    ServiceLoadResult,
    snap_services_to_graph,
)


def load_cnes_health_services(
    graph: nx.MultiDiGraph,
    path: Path,
    boundary: gpd.GeoDataFrame,
    *,
    max_snap_distance_m: float = 250.0,
) -> tuple[ServiceLoadResult, dict]:
    return load_registry_services(
        graph,
        path,
        boundary,
        category="health",
        source="cnes",
        max_snap_distance_m=max_snap_distance_m,
    )


def load_registry_services(
    graph: nx.MultiDiGraph,
    path: Path,
    boundary: gpd.GeoDataFrame,
    *,
    category: str,
    source: str,
    max_snap_distance_m: float = 250.0,
) -> tuple[ServiceLoadResult, dict]:
    if (category, source) not in {("health", "cnes"), ("food", "cnpj_food")}:
        raise ValueError("Fonte de serviços não suportada")
    identifier_field = "codigo_cnes" if source == "cnes" else "cnpj"
    if not isfinite(max_snap_distance_m) or max_snap_distance_m <= 0:
        raise ValueError("A distância máxima até a rede deve ser positiva e finita")
    if graph.graph.get("crs") is None:
        raise ValueError("O grafo deve informar seu CRS")
    if boundary.empty or boundary.crs is None:
        raise ValueError("O limite municipal deve possuir geometria e CRS")
    contents = Path(path).read_bytes()
    collection = json.loads(contents)
    metadata = collection.get("metadata", {})
    if (
        collection.get("type") != "FeatureCollection"
        or metadata.get("source") != source
        or metadata.get("complete") is not True
        or not isinstance(collection.get("features"), list)
    ):
        raise ValueError(
            f"Use o {category}.geojson gerado pelo comando da fonte {source}"
        )

    polygon = boundary.to_crs("EPSG:4326").geometry.union_all()
    candidates, properties, seen = [], [], set()
    excluded = list(metadata.get("excluded", []))
    for feature in collection["features"]:
        props = feature.get("properties", {})
        identifier = (
            cnes_id(props.get(identifier_field))
            if source == "cnes"
            else cnpj_key(props.get(identifier_field))
        )
        if identifier in seen:
            raise ValueError(f"Identificador duplicado no GeoJSON: {identifier}")
        seen.add(identifier)
        if props.get("category") != category or props.get("source") != source:
            raise ValueError(
                f"O arquivo deve conter somente serviços {category} de {source}"
            )
        if source == "cnpj_food" and (
            props.get("physical_location_confirmed") is not True
            or props.get("status") != "aprovado"
            or not str(props.get("fonte") or "").strip()
        ):
            raise ValueError(
                "Ponto de alimentação sem confirmação de local fixo e fonte"
            )
        geometry = feature.get("geometry") or {}
        values = geometry.get("coordinates", [])
        point = (
            coordinates(values[1], values[0])
            if geometry.get("type") == "Point" and len(values) == 2
            else None
        )
        if point is None:
            excluded.append(
                {identifier_field: identifier, "motivo": "sem_coordenadas_validas"}
            )
            continue
        lat, lon = point
        location = Point(lon, lat)
        if not polygon.covers(location):
            excluded.append(
                {identifier_field: identifier, "motivo": "fora_do_municipio"}
            )
            continue
        candidates.append(
            (props.get("nome_fantasia") or props.get("razao_social"), location)
        )
        properties.append(props)

    loaded = snap_services_to_graph(graph, {category: candidates})
    projected = ox.project_graph(graph)
    points = gpd.GeoSeries(
        [service.geometry for service in loaded.services_by_category[category]],
        crs="EPSG:4326",
    ).to_crs(projected.graph["crs"])
    accepted, included = [], []
    for service, props, point in zip(
        loaded.services_by_category[category], properties, points, strict=True
    ):
        node = projected.nodes[service.graph_node_id]
        distance = point.distance(Point(node["x"], node["y"]))
        details = {
            identifier_field: props[identifier_field],
            "cnpj": props.get("cnpj"),
            "codigo_tipo_unidade": props.get("codigo_tipo_unidade"),
            "graph_node_id": service.graph_node_id,
            "snap_distance_m": round(distance, 2),
        }
        if distance > max_snap_distance_m:
            excluded.append({**details, "motivo": "distante_da_rede"})
        else:
            accepted.append(service)
            included.append(details)
    if not accepted:
        raise ValueError(
            f"Nenhum serviço {source} válido dentro do município e da distância máxima "
            "até a rede. Confira o mapa, o limite municipal e as coordenadas."
        )
    return (
        ServiceLoadResult(
            nodes_by_category={
                category: [service.graph_node_id for service in accepted]
            },
            services_by_category={category: accepted},
        ),
        {
            **metadata,
            "path": str(Path(path).resolve()),
            "sha256": hashlib.sha256(contents).hexdigest(),
            "max_snap_distance_m": max_snap_distance_m,
            "included_count": len(included),
            "included": included,
            "excluded": excluded,
        },
    )
