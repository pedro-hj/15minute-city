"""Stream official RFB CSV/ZIP files without a database or paid API."""

from __future__ import annotations

import csv
import io
import re
import zipfile
from datetime import UTC, datetime
from pathlib import Path

from fifteen_minute_city.infrastructure.cnpj_food import (
    DINING_CNAES,
    RETAIL_CNAES,
    cnaes,
    cnpj_key,
    normalized_text,
)


def csv_rows(paths: list[Path], *, columns: int):
    """Official files have no header, Latin-1 encoding and ';' separators."""
    for path in paths:
        entries = sorted(path.iterdir()) if path.is_dir() else [path]
        if not entries:
            raise ValueError(f"Pasta sem arquivos: {path}")
        for entry in entries:
            if entry.is_dir():
                raise ValueError(
                    "Informe uma pasta contendo somente os arquivos de uma tabela RFB"
                )
            if entry.suffix.lower() == ".zip":
                with zipfile.ZipFile(entry) as archive:
                    for name in archive.namelist():
                        if name.endswith("/"):
                            continue
                        with archive.open(name) as binary:
                            yield from _read_rows(
                                io.TextIOWrapper(
                                    binary, encoding="latin-1", newline=""
                                ),
                                columns,
                                entry,
                            )
            else:
                with entry.open(encoding="latin-1", newline="") as stream:
                    yield from _read_rows(stream, columns, entry)


def _read_rows(stream, columns: int, path: Path):
    for index, row in enumerate(csv.reader(stream, delimiter=";"), 1):
        if not row:
            continue
        if len(row) != columns:
            raise ValueError(
                f"{path.name}: linha {index} tem {len(row)} campos; esperados {columns}. Use a tabela RFB correta, sem cabeçalho."
            )
        yield [value.strip() for value in row]


def extract_food(
    establishments: list[Path],
    municipalities: Path,
    *,
    city: str,
    municipality_ibge: str,
    uf: str,
    simples: Path | None = None,
    retail_only: bool = False,
) -> dict:
    if not re.fullmatch(r"[0-9]{7}", municipality_ibge):
        raise ValueError("Informe o código IBGE de 7 dígitos")
    codes = {
        row[0].zfill(4)
        for row in csv_rows([municipalities], columns=2)
        if normalized_text(row[1]) == normalized_text(city)
    }
    if not codes:
        raise ValueError("Município não encontrado na tabela Municipios da RFB")
    selected = RETAIL_CNAES | (set() if retail_only else DINING_CNAES)
    records = {}
    for row in csv_rows(establishments, columns=30):
        if row[19] != uf or row[20].zfill(4) not in codes:
            continue
        record = {
            "cnpj": cnpj_key(row[0].zfill(8) + row[1].zfill(4) + row[2].zfill(2)),
            "nome_fantasia": row[4],
            "razao_social": None,
            "situacao_cadastral": row[5],
            "cnae_fiscal": row[11],
            "cnaes_secundarios": [
                {"codigo": value} for value in row[12].split(",") if value
            ],
            "descricao_tipo_de_logradouro": row[13],
            "logradouro": row[14],
            "numero": row[15],
            "complemento": row[16],
            "bairro": row[17],
            "cep": row[18],
            "uf": row[19],
            "codigo_municipio_rfb": row[20],
            "codigo_municipio_ibge": municipality_ibge,
            "municipio": city,
            "opcao_pelo_mei": None,
        }
        if not cnaes(record) & selected:
            continue
        identifier = record["cnpj"]
        if identifier in records:
            raise ValueError(
                f"CNPJ repetido entre arquivos RFB: {identifier}. Não misture competências."
            )
        records[identifier] = record
    if simples is not None:
        bases = {identifier[:8] for identifier in records}
        mei = {}
        for row in csv_rows([simples], columns=7):
            base = row[0].zfill(8)
            if base in bases:
                mei[base] = {"S": True, "N": False}.get(row[4].upper())
        for identifier, record in records.items():
            record["opcao_pelo_mei"] = mei.get(identifier[:8])
    return {
        "source": "rfb_open_files",
        "source_url": "https://www.gov.br/receitafederal/pt-br/acesso-a-informacao/dados-abertos/cadastros",
        "collected_at": datetime.now(UTC).isoformat(),
        "complete": True,
        "municipality_code": municipality_ibge,
        "municipality_name": city,
        "rfb_municipality_candidates": sorted(codes),
        "uf": uf,
        "queried_cnaes": sorted(selected),
        "input_files": [
            str(path.resolve())
            for path in [
                *establishments,
                municipalities,
                *([simples] if simples else []),
            ]
        ],
        "completeness_scope": "Todos os arquivos locais informados; a cobertura nacional exige todas as partes da mesma competência",
        "records": list(records.values()),
    }
