"""Free municipal CNPJ food search with explicit evidence of fixed premises.

Minha Receita provides the public RFB records. CNAE, MEI and address filters
are screening rules, not proof of a shop. Only reviewed location references
are exported as routing destinations; other candidates remain in the report.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
import sys
import time
import unicodedata
from datetime import UTC, datetime
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from fifteen_minute_city.infrastructure.cnes import coordinates, write_map

API_URL = "https://minhareceita.org/"
# Explicit subclasses avoid including department stores or tobacconists through
# broad 47.1 / 47.2 prefixes. 1091102 includes traditional production bakeries.
RETAIL_CNAES = {
    "1091102",
    "4711301",
    "4711302",
    "4712100",
    "4721102",
    "4721103",
    "4721104",
    "4722901",
    "4722902",
    "4723700",
    "4724500",
    "4729602",
    "4729699",
}
DINING_CNAES = {"5611201", "5611203", "5611204", "5611205"}
AMBULANT_CNAE = "5612100"
ADDRESS_ALERTS = {"FEIRA", "BOX", "QUIOSQUE", "MERCADO MUNICIPAL", "TERMINAL"}
EXPORT_FIELDS = [
    "cnpj",
    "nome_fantasia",
    "razao_social",
    "cnae_principal",
    "cnaes_alimentacao",
    "opcao_pelo_mei",
    "endereco",
    "status",
    "motivos",
    "alertas_endereco",
    "latitude",
    "longitude",
    "ponto_fixo",
    "fonte",
]


def normalized_text(value: object) -> str:
    value = unicodedata.normalize("NFKD", str(value or ""))
    return " ".join(
        "".join(c for c in value if not unicodedata.combining(c)).upper().split()
    )


def cnpj_key(value: object) -> str:
    value = re.sub(r"[.\-/\s]", "", str(value or "")).upper()
    if not re.fullmatch(r"[A-Z0-9]{12}[0-9]{2}", value):
        raise ValueError("CNPJ deve conter 14 posições, preservadas como texto")
    return value


def cnaes(record: dict) -> set[str]:
    values = [record.get("cnae_fiscal")]
    values += [item.get("codigo") for item in record.get("cnaes_secundarios") or []]
    return {str(value).zfill(7) for value in values if value is not None}


def fetch_page(parameters: dict) -> dict:
    request = Request(
        f"{API_URL}?{urlencode(parameters)}",
        headers={
            "Accept": "application/json",
            "User-Agent": "15minute-city-food-pilot/1.0",
        },
    )
    for attempt in range(3):
        try:
            # A single sequential client; avoid bursts on the shared public API.
            time.sleep(1.1)
            with urlopen(request, timeout=30) as response:
                result = json.load(response)
            break
        except HTTPError as exc:
            if exc.code not in {429, 502, 503, 504} or attempt == 2:
                raise ValueError(f"Falha na busca Minha Receita: {exc}") from exc
            retry_after = exc.headers.get("Retry-After", "") if exc.headers else ""
            # An HTTP-date or long requested pause is not ignored: stop and
            # let the operator retry later instead of hammering the service.
            if retry_after and (not retry_after.isdigit() or int(retry_after) > 30):
                raise ValueError(
                    f"API indisponível; respeite Retry-After: {retry_after}"
                ) from exc
            delay = int(retry_after) if retry_after else 15 * (attempt + 1)
            print(
                f"API HTTP {exc.code}; nova tentativa em {delay}s",
                file=sys.stderr,
                flush=True,
            )
            time.sleep(delay)
        except (URLError, TimeoutError) as exc:
            raise ValueError(f"Falha na busca Minha Receita: {exc}") from exc
    if not isinstance(result, dict) or not isinstance(result.get("data"), list):
        raise TypeError("Resposta sem a lista data da busca paginada")
    return result


def municipal_search(municipality: str, uf: str, *, retail_only: bool = False) -> dict:
    """Follow opaque cursors verbatim; never claim a truncated search is complete."""
    if not re.fullmatch(r"[0-9]{7}", municipality):
        raise ValueError("Informe o código IBGE de 7 dígitos, por exemplo 3541000")
    if not re.fullmatch(r"[A-Z]{2}", uf):
        raise ValueError("Informe a UF, por exemplo SP")
    selected = RETAIL_CNAES | (set() if retail_only else DINING_CNAES)
    parameters = {
        "municipio": municipality,
        "uf": uf,
        "cnae": ",".join(sorted(selected)),
        "limit": 1024,
    }
    records, cursors = {}, set()
    # Only retain establishment fields needed by this experiment, not QSA,
    # personal names in shareholder records, or contact details.
    fields = {
        "cnpj",
        "nome_fantasia",
        "razao_social",
        "situacao_cadastral",
        "cnae_fiscal",
        "cnaes_secundarios",
        "codigo_municipio_ibge",
        "uf",
        "municipio",
        "descricao_tipo_de_logradouro",
        "logradouro",
        "numero",
        "complemento",
        "bairro",
        "cep",
        "opcao_pelo_mei",
        "codigo_natureza_juridica",
        "codigo_porte",
    }
    pages = 0
    while True:
        result = fetch_page(parameters)
        pages += 1
        new_count = 0
        for record in result["data"]:
            if not isinstance(record, dict):
                raise TypeError("Estabelecimento inválido na resposta da API")
            if (
                str(record.get("codigo_municipio_ibge")) != municipality
                or record.get("uf") != uf
            ):
                raise ValueError("A API retornou estabelecimento de outro município/UF")
            if not cnaes(record) & selected:
                raise ValueError("A API não respeitou o filtro de CNAE")
            identifier = cnpj_key(record.get("cnpj"))
            if identifier not in records:
                records[identifier] = {
                    key: value for key, value in record.items() if key in fields
                }
                new_count += 1
        cursor = result.get("cursor")
        print(
            f"Página {pages}: {len(records)} CNPJs coletados",
            file=sys.stderr,
            flush=True,
        )
        if cursor is None or cursor == "":
            break
        # A page can repeat some records, but must make forward progress.
        marker = json.dumps(cursor, sort_keys=True)
        if marker in cursors or not new_count:
            raise ValueError("Paginação repetida ou sem avanço; coleta não concluída")
        cursors.add(marker)
        parameters["cursor"] = cursor
    return {
        "source": "minha_receita",
        "source_url": API_URL,
        "collected_at": datetime.now(UTC).isoformat(),
        "complete": True,
        "municipality_code": municipality,
        "uf": uf,
        "queried_cnaes": sorted(selected),
        "pages": pages,
        "records": list(records.values()),
    }


def read_locations(path: Path | None) -> dict[str, dict]:
    """Reviewed references can come from field checks or a local/licensing base.

    The CSV is an interchange format, not an automatic Cadastur importer.
    Coordinates alone (e.g. from geocoding) never set ponto_fixo to true.
    """
    if path is None:
        return {}
    result = {}
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        required = {"cnpj", "latitude", "longitude", "ponto_fixo", "fonte"}
        if not required <= set(reader.fieldnames or []):
            raise ValueError(
                "CSV de locais exige cnpj,latitude,longitude,ponto_fixo,fonte"
            )
        for row in reader:
            identifier = cnpj_key(row["cnpj"])
            if identifier in result:
                raise ValueError(f"CNPJ repetido no CSV de locais: {identifier}")
            row["cnpj"] = identifier
            result[identifier] = row
    return result


def screen_snapshot(
    snapshot: dict,
    *,
    locations: dict[str, dict] | None = None,
    exclude_mei: bool = False,
    exclude_address_terms: bool = False,
    retail_only: bool = False,
) -> tuple[dict, list[dict]]:
    if not isinstance(snapshot, dict) or snapshot.get("complete") is not True:
        raise ValueError("É necessária uma coleta completa do comando cnpj-food")
    if not isinstance(snapshot.get("records"), list):
        raise TypeError("Snapshot sem lista records")
    selected = RETAIL_CNAES | (set() if retail_only else DINING_CNAES)
    if not selected <= set(snapshot.get("queried_cnaes", [])):
        raise ValueError("O snapshot não cobre todos os CNAEs pedidos; refaça a coleta")
    municipality, uf = snapshot.get("municipality_code"), snapshot.get("uf")
    if not re.fullmatch(r"[0-9]{7}", str(municipality)):
        raise ValueError("Snapshot sem código municipal IBGE válido")
    locations = locations or {}
    rows, features, seen = [], [], set()
    counts = {"aprovado": 0, "pendente": 0, "excluido": 0}
    for record in snapshot["records"]:
        identifier = cnpj_key(record.get("cnpj"))
        if identifier in seen:
            raise ValueError(f"CNPJ duplicado no snapshot: {identifier}")
        seen.add(identifier)
        if (
            str(record.get("codigo_municipio_ibge")) != str(municipality)
            or record.get("uf") != uf
        ):
            raise ValueError("Snapshot contém estabelecimento de outro município/UF")
        activities = cnaes(record)
        matches = sorted(activities & selected)
        address = ", ".join(
            str(record.get(key) or "").strip()
            for key in (
                "descricao_tipo_de_logradouro",
                "logradouro",
                "numero",
                "complemento",
                "bairro",
                "municipio",
                "uf",
                "cep",
            )
            if str(record.get(key) or "").strip()
        )
        address_tokens = normalized_text(
            " ".join(
                str(record.get(key) or "")
                for key in (
                    "descricao_tipo_de_logradouro",
                    "logradouro",
                    "complemento",
                )
            )
        )
        alerts = sorted(
            term
            for term in ADDRESS_ALERTS
            if re.search(rf"\b{re.escape(term)}\b", address_tokens)
        )
        reasons = []
        if record.get("situacao_cadastral") not in (2, "2", "02"):
            reasons.append("cnpj_nao_ativo")
        if not matches:
            reasons.append("fora_dos_cnaes_selecionados")
        if AMBULANT_CNAE in activities:
            reasons.append("cnae_ambulante")
        mei = record.get("opcao_pelo_mei")
        if exclude_mei and mei is True:
            reasons.append("mei_excluido_por_opcao")
        if exclude_address_terms and alerts:
            reasons.append("termo_de_endereco_excluido_por_opcao")
        reference = locations.get(identifier, {})
        fixed = normalized_text(reference.get("ponto_fixo"))
        point = coordinates(reference.get("latitude"), reference.get("longitude"))
        source = str(reference.get("fonte") or "").strip()
        if reasons:
            status = "excluido"
        elif fixed in {"NAO", "FALSE", "0"}:
            status = "excluido"
            reasons.append("ponto_fixo_negado_na_referencia")
        else:
            status = "pendente"
            if fixed not in {"SIM", "TRUE", "1"}:
                reasons.append("ponto_fixo_nao_confirmado")
            if not source:
                reasons.append("referencia_sem_fonte")
            if point is None:
                reasons.append("sem_coordenadas_validas")
            if not record.get("logradouro"):
                reasons.append("sem_logradouro_cadastral")
            if exclude_mei and mei is None:
                reasons.append("situacao_mei_desconhecida")
            if not reasons:
                status = "aprovado"
        lat, lon = point or (None, None)
        row = {
            "cnpj": identifier,
            "nome_fantasia": record.get("nome_fantasia"),
            "razao_social": record.get("razao_social"),
            "cnae_principal": str(record.get("cnae_fiscal") or "").zfill(7),
            "cnaes_alimentacao": matches,
            "opcao_pelo_mei": mei,
            "endereco": address,
            "status": status,
            "motivos": reasons,
            "alertas_endereco": alerts,
            "latitude": lat,
            "longitude": lon,
            "ponto_fixo": fixed,
            "fonte": source,
        }
        rows.append(row)
        counts[status] += 1
        if status == "aprovado":
            features.append(
                {
                    "type": "Feature",
                    "id": identifier,
                    "properties": {
                        **row,
                        "category": "food",
                        "source": "cnpj_food",
                        "physical_location_confirmed": True,
                        "localizacao": {"endereco_completo": address},
                    },
                    "geometry": {"type": "Point", "coordinates": [lon, lat]},
                }
            )
    return {
        "type": "FeatureCollection",
        "metadata": {
            "source": "cnpj_food",
            "source_url": snapshot.get("source_url"),
            "collection_source": snapshot.get("source"),
            "completeness_scope": snapshot.get(
                "completeness_scope",
                "Consulta completa da fonte para o município e CNAEs informados",
            ),
            "municipality_code": municipality,
            "uf": uf,
            "complete": True,
            "collected_at": snapshot.get("collected_at"),
            "selected_cnaes": sorted(selected),
            "counts": counts,
            "exclude_mei": exclude_mei,
            "exclude_address_terms": exclude_address_terms,
            "snapshot_sha256": hashlib.sha256(
                json.dumps(snapshot, sort_keys=True, ensure_ascii=False).encode()
            ).hexdigest(),
        },
        "features": features,
    }, rows


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Triagem gratuita de CNPJs de alimentação"
    )
    parser.add_argument(
        "--municipio", required=True, help="IBGE de 7 dígitos: Praia Grande 3541000"
    )
    parser.add_argument("--uf", required=True)
    parser.add_argument("--input", type=Path, help="snapshot.json já coletado")
    parser.add_argument(
        "--rfb-establishments",
        type=Path,
        nargs="+",
        help="CSV/ZIP oficiais ou pasta exclusiva de Estabelecimentos",
    )
    parser.add_argument(
        "--rfb-municipalities", type=Path, help="Municipios.zip ou CSV da RFB"
    )
    parser.add_argument(
        "--rfb-city", help="Nome do município na tabela RFB, ex.: Praia Grande"
    )
    parser.add_argument(
        "--rfb-simples", type=Path, help="Simples.zip para verificar opção pelo MEI"
    )
    parser.add_argument(
        "--locations", type=Path, help="CSV de referências de pontos fixos"
    )
    parser.add_argument(
        "--retail-only", action="store_true", help="Somente comércio de alimentos"
    )
    parser.add_argument("--exclude-mei", action="store_true")
    parser.add_argument("--exclude-address-terms", action="store_true")
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args(argv)
    if args.input and args.rfb_establishments:
        parser.error("Use --input ou --rfb-establishments, sem combinar os dois modos")
    if args.rfb_establishments and (not args.rfb_municipalities or not args.rfb_city):
        parser.error("O modo RFB exige --rfb-municipalities e --rfb-city")
    if not args.rfb_establishments and any(
        [args.rfb_municipalities, args.rfb_city, args.rfb_simples]
    ):
        parser.error("Os argumentos --rfb-* exigem --rfb-establishments")
    try:
        if args.output_dir.exists():
            raise ValueError("A pasta de saída já existe; escolha uma nova pasta")
        if args.input:
            snapshot = json.loads(args.input.read_text(encoding="utf-8-sig"))
        elif args.rfb_establishments:
            from fifteen_minute_city.infrastructure.rfb_food import extract_food

            snapshot = extract_food(
                args.rfb_establishments,
                args.rfb_municipalities,
                city=args.rfb_city,
                municipality_ibge=args.municipio,
                uf=args.uf.upper(),
                simples=args.rfb_simples,
                retail_only=args.retail_only,
            )
        else:
            snapshot = municipal_search(
                args.municipio, args.uf.upper(), retail_only=args.retail_only
            )
        if (
            str(snapshot.get("municipality_code")) != args.municipio
            or snapshot.get("uf") != args.uf.upper()
        ):
            raise ValueError("Snapshot de outro município/UF")
        collection, rows = screen_snapshot(
            snapshot,
            locations=read_locations(args.locations),
            exclude_mei=args.exclude_mei,
            exclude_address_terms=args.exclude_address_terms,
            retail_only=args.retail_only,
        )
        args.output_dir.mkdir(parents=True, exist_ok=False)
        for filename, value in (
            ("snapshot.json", snapshot),
            ("food.geojson", collection),
            ("report.json", {"metadata": collection["metadata"], "records": rows}),
        ):
            (args.output_dir / filename).write_text(
                json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
                encoding="utf-8",
            )
        with (args.output_dir / "candidatos.csv").open(
            "w", encoding="utf-8-sig", newline=""
        ) as stream:
            writer = csv.DictWriter(stream, fieldnames=EXPORT_FIELDS)
            writer.writeheader()
            for row in rows:
                cells = {
                    key: ";".join(value) if isinstance(value, list) else value
                    for key, value in row.items()
                }
                for key in ("nome_fantasia", "razao_social", "endereco", "fonte"):
                    value = cells.get(key)
                    if isinstance(value, str) and value.lstrip().startswith(
                        ("=", "+", "-", "@")
                    ):
                        cells[key] = "'" + value
                writer.writerow(cells)
        write_map(args.output_dir / "mapa.html", collection, category="food")
    except (OSError, ValueError, TypeError) as exc:
        parser.error(str(exc))
    print(json.dumps(collection["metadata"]["counts"], ensure_ascii=False))
    print(f"Relatório: {args.output_dir / 'report.json'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
