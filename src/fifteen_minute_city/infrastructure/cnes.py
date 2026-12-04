"""Municipal health-registry experiment, adapted from the supplied api-cnpj.py.

The municipal listing comes from CNES. CNPJ is optional establishment metadata,
never the deduplication key. No BrasilAPI lookup or address geocoding is needed.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
from datetime import UTC, datetime
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

URL_CNES = "https://apidadosabertos.saude.gov.br/cnes/estabelecimentos"
PAGE_SIZE = 20
UF_CODES = {
    11,
    12,
    13,
    14,
    15,
    16,
    17,
    21,
    22,
    23,
    24,
    25,
    26,
    27,
    28,
    29,
    31,
    32,
    33,
    35,
    41,
    42,
    43,
    50,
    51,
    52,
    53,
}


def municipality_code(value: str | int) -> str:
    """Accept the script's six-digit CNES or seven-digit IBGE code."""
    code = str(value).strip()
    if not re.fullmatch(r"[0-9]{6,7}", code) or int(code[:2]) not in UF_CODES:
        raise ValueError("Informe o código municipal CNES (6) ou IBGE (7 dígitos)")
    return code[:6]


def cnes_id(value: object) -> str:
    code = str(value).strip()
    if not re.fullmatch(r"[0-9]{1,7}", code):
        raise ValueError("Estabelecimento sem código CNES válido")
    return code.zfill(7)


def coordinates(latitude: object, longitude: object) -> tuple[float, float] | None:
    try:
        lat, lon = float(latitude), float(longitude)
    except (TypeError, ValueError, OverflowError):
        return None
    if (
        not math.isfinite(lat)
        or not math.isfinite(lon)
        or not -90 <= lat <= 90
        or not -180 <= lon <= 180
        or (lat == 0 and lon == 0)
    ):
        return None
    return lat, lon


def normalize_establishment(data: dict) -> dict:
    """Keep the supplied script's normalized JSON contract and source fields."""
    if "localizacao" in data:
        result = dict(data)
        result["localizacao"] = dict(data["localizacao"])
    else:
        result = {
            "codigo_cnes": data.get("codigo_cnes"),
            "cnpj": data.get("numero_cnpj"),
            "cnpj_mantenedora": data.get("numero_cnpj_entidade"),
            "razao_social": data.get("nome_razao_social"),
            "nome_fantasia": data.get("nome_fantasia"),
            "codigo_tipo_unidade": data.get("codigo_tipo_unidade"),
            "natureza_juridica_original": data.get(
                "descricao_natureza_juridica_estabelecimento"
            ),
            "atendimento_ambulatorial_sus": data.get(
                "estabelecimento_faz_atendimento_ambulatorial_sus"
            ),
            "data_atualizacao": data.get("data_atualizacao"),
            "localizacao": {
                "codigo_municipio_cnes": data.get("codigo_municipio"),
                "logradouro": data.get("endereco_estabelecimento"),
                "numero": data.get("numero_estabelecimento"),
                "bairro": data.get("bairro_estabelecimento"),
                "cep": data.get("codigo_cep_estabelecimento"),
                "codigo_uf": data.get("codigo_uf"),
                "latitude": data.get("latitude_estabelecimento_decimo_grau"),
                "longitude": data.get("longitude_estabelecimento_decimo_grau"),
            },
        }
    result["codigo_cnes"] = cnes_id(result.get("codigo_cnes"))
    location = result["localizacao"]
    location["codigo_municipio_cnes"] = municipality_code(
        location.get("codigo_municipio_cnes", "")
    )
    point = coordinates(location.get("latitude"), location.get("longitude"))
    location["latitude"], location["longitude"] = point or (None, None)
    return result


def fetch_page(parameters: dict) -> list[dict]:
    request = Request(
        f"{URL_CNES}?{urlencode(parameters)}",
        headers={"Accept": "application/json", "User-Agent": "15minute-city-CNES/1.0"},
    )
    try:
        with urlopen(request, timeout=20) as response:
            data = json.load(response)
    except (HTTPError, URLError, TimeoutError) as exc:
        raise ValueError(f"Falha ao consultar o CNES: {exc}") from exc
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise ValueError("O CNES retornou um JSON inválido") from exc
    if not isinstance(data, dict) or not isinstance(data.get("estabelecimentos"), list):
        raise TypeError("Resposta CNES sem lista de estabelecimentos")
    if any(not isinstance(row, dict) for row in data["estabelecimentos"]):
        raise ValueError("Resposta CNES contém estabelecimento inválido")
    return data["estabelecimentos"]


def fetch_municipality(code: str, *, unit_type: int | None = None) -> dict:
    code = municipality_code(code)
    filters = {"status": 1, "codigo_municipio": int(code)}
    if unit_type is not None:
        if unit_type < 1:
            raise ValueError("O tipo de unidade deve ser positivo")
        filters["codigo_tipo_unidade"] = unit_type
    establishments: dict[str, dict] = {}
    offset = 0
    while True:
        page = fetch_page({**filters, "limit": PAGE_SIZE, "offset": offset})
        previous_count = len(establishments)
        for raw in page:
            row = normalize_establishment(raw)
            if row["localizacao"]["codigo_municipio_cnes"] != code:
                raise ValueError("A API retornou unidades de outro município")
            establishments.setdefault(row["codigo_cnes"], row)
        if page and len(establishments) == previous_count:
            raise ValueError("O CNES repetiu a página sem avançar a paginação")
        offset += len(page)
        if len(page) < PAGE_SIZE:
            break
    return {
        "fonte": URL_CNES,
        "coletado_em": datetime.now(UTC).isoformat(),
        "filtros": filters,
        "quantidade": len(establishments),
        "conjunto_completo": True,
        "proximo_offset": None,
        "estabelecimentos": list(establishments.values()),
    }


def prepare_geojson(snapshot: dict, code: str) -> dict:
    """Accept a full JSON listing produced by the user's --todos --json command."""
    code = municipality_code(code)
    if not isinstance(snapshot, dict) or snapshot.get("conjunto_completo") is not True:
        raise ValueError("Use a listagem completa: --todos --json, sem --offset")
    filters = snapshot.get("filtros", {})
    if municipality_code(filters.get("codigo_municipio", "")) != code:
        raise ValueError("O município do arquivo não corresponde ao solicitado")
    if filters.get("status") not in (1, "1"):
        raise ValueError("O arquivo deve conter somente unidades ativas (status=1)")
    rows = snapshot.get("estabelecimentos")
    if not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows):
        raise ValueError("Arquivo sem lista válida de estabelecimentos")
    features, excluded, seen = [], [], set()
    duplicates = 0
    for data in rows:
        row = normalize_establishment(data)
        identifier = row["codigo_cnes"]
        if row["localizacao"]["codigo_municipio_cnes"] != code:
            raise ValueError("O arquivo contém unidade de outro município")
        if identifier in seen:
            duplicates += 1
            continue
        seen.add(identifier)
        location = row["localizacao"]
        point = coordinates(location["latitude"], location["longitude"])
        if point is None:
            excluded.append(
                {"codigo_cnes": identifier, "motivo": "sem_coordenadas_validas"}
            )
            continue
        lat, lon = point
        features.append(
            {
                "type": "Feature",
                "id": identifier,
                "properties": {**row, "category": "health", "source": "cnes"},
                "geometry": {"type": "Point", "coordinates": [lon, lat]},
            }
        )
    return {
        "type": "FeatureCollection",
        "metadata": {
            "source": "cnes",
            "source_url": snapshot.get("fonte", URL_CNES),
            "municipality_code": code,
            "filters": filters,
            "collected_at": snapshot.get("coletado_em"),
            "complete": True,
            "input_count": len(rows),
            "unique_count": len(seen),
            "located_count": len(features),
            "duplicate_count": duplicates,
            "excluded": excluded,
            "snapshot_sha256": hashlib.sha256(
                json.dumps(snapshot, sort_keys=True, ensure_ascii=False).encode("utf-8")
            ).hexdigest(),
        },
        "features": features,
    }


def write_map(path: Path, collection: dict, *, category: str = "health") -> None:
    """Standalone inspection map; points are embedded, tiles need internet."""
    data = json.dumps(collection, ensure_ascii=False, allow_nan=False).replace(
        "<", "\\u003c"
    )
    template = """<!doctype html>
<html lang="pt-BR"><meta charset="utf-8"><title>Saúde — CNES</title>
<meta name="viewport" content="width=device-width,initial-scale=1">
<link rel="stylesheet" href="https://unpkg.com/leaflet@1.9.4/dist/leaflet.css">
<style>body{margin:0;font:16px system-ui}header{padding:12px}#map{height:85vh}</style>
<header>Estabelecimentos de saúde · CNES <span id="count"></span></header><div id="map"></div>
<script src="https://unpkg.com/leaflet@1.9.4/dist/leaflet.js"></script>
<script>
const data = __DATA__;
document.getElementById('count').textContent = '· '+data.features.length+' pontos';
const map = L.map('map').setView([-24.01,-46.42],12);
L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', {
  attribution:'© OpenStreetMap contributors · Estabelecimentos: CNES/Ministério da Saúde',
  maxZoom:19
}).addTo(map);
const layer = L.geoJSON(data, {onEachFeature(feature, marker) {
  const p=feature.properties, box=document.createElement('div');
  for (const text of [p.nome_fantasia||p.razao_social||'Sem nome',
    'CNES: '+p.codigo_cnes, 'CNPJ: '+(p.cnpj||'Não informado'),
    'Tipo de unidade: '+(p.codigo_tipo_unidade??'Não informado'),
    p.localizacao.endereco_completo||[p.localizacao.logradouro,p.localizacao.numero,
      p.localizacao.bairro].filter(Boolean).join(', ')]) {
    const line=document.createElement('div'); line.textContent=text; box.appendChild(line);
  }
  marker.bindPopup(box);
}}).addTo(map);
if(data.features.length) map.fitBounds(layer.getBounds(),{padding:[20,20]});
</script></html>
"""
    if category == "food":
        template = template.replace("Saúde — CNES", "Alimentação — CNPJ")
        template = template.replace(
            "Estabelecimentos de saúde · CNES", "Alimentação · CNPJ · pontos aprovados"
        )
        template = template.replace(
            "Estabelecimentos: CNES/Ministério da Saúde",
            "Estabelecimentos: RFB/Minha Receita · referências informadas",
        )
        template = template.replace("'CNES: '+p.codigo_cnes", "'Situação: '+p.status")
        template = template.replace(
            "'Tipo de unidade: '+(p.codigo_tipo_unidade??'Não informado')",
            "'Fonte do local: '+p.fonte",
        )
    path.write_text(template.replace("__DATA__", data), encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Experimento municipal de saúde via CNES"
    )
    parser.add_argument("--municipio", required=True, help="Praia Grande/SP: 3541000")
    parser.add_argument(
        "--input", type=Path, help="JSON gerado por api-cnpj.py --todos --json"
    )
    parser.add_argument("--tipo-unidade", type=int)
    parser.add_argument(
        "--output-dir", type=Path, required=True, help="Nova pasta de saída"
    )
    args = parser.parse_args(argv)
    if args.input and args.tipo_unidade is not None:
        parser.error("--tipo-unidade aplica-se somente à consulta da API")
    try:
        code = municipality_code(args.municipio)
        if args.output_dir.exists():
            raise ValueError("A pasta de saída já existe; escolha uma nova pasta")
        snapshot = (
            json.loads(args.input.read_text(encoding="utf-8-sig"))
            if args.input
            else fetch_municipality(code, unit_type=args.tipo_unidade)
        )
        collection = prepare_geojson(snapshot, code)
        args.output_dir.mkdir(parents=True, exist_ok=False)
        for filename, value in (
            ("snapshot.json", snapshot),
            ("health.geojson", collection),
        ):
            (args.output_dir / filename).write_text(
                json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
                encoding="utf-8",
            )
        write_map(args.output_dir / "mapa.html", collection)
    except (OSError, ValueError, TypeError) as exc:
        parser.error(str(exc))
    print(json.dumps(collection["metadata"], ensure_ascii=False, indent=2))
    print(f"Mapa: {args.output_dir / 'mapa.html'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
