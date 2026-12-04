import csv
import io
import json
import zipfile

import pytest

from fifteen_minute_city.infrastructure.cnpj_food import main, screen_snapshot
from fifteen_minute_city.infrastructure.rfb_food import extract_food


def write_zip(path, rows):
    stream = io.StringIO(newline="")
    writer = csv.writer(stream, delimiter=";")
    writer.writerows(rows)
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("dados.CSV", stream.getvalue().encode("latin-1"))
    return path


def establishment(base="00123456", uf="SP", code="9999", cnae="5611201", secondary=""):
    row = [""] * 30
    row[0:6] = [base, "0001", "99", "1", "PADARIA E LANCHONETE", "02"]
    row[11:21] = [
        cnae,
        secondary,
        "RUA",
        "Rua do Pão",
        "10",
        "BOX 1",
        "Centro",
        "11700000",
        uf,
        code,
    ]
    return row


def test_offline_zip_stream_filters_uf_and_rfb_municipal_code_and_joins_simei(tmp_path):
    cities = write_zip(
        tmp_path / "Municipios.zip", [["9999", "PRAIA GRANDE"], ["1111", "SANTOS"]]
    )
    establishments = write_zip(
        tmp_path / "Estabelecimentos0.zip",
        [
            establishment(),
            establishment(base="00123457", uf="SC"),
            establishment(base="00123458", code="1111"),
            establishment(base="00123459", cnae="4729601"),
            establishment(base="AB12CD34", cnae="9999999", secondary="4724500"),
        ],
    )
    simples = write_zip(
        tmp_path / "Simples.zip",
        [["00123456", "S", "20200101", "00000000", "S", "20200101", "00000000"]],
    )
    snapshot = extract_food(
        [establishments],
        cities,
        city="Praia Grande",
        municipality_ibge="3541000",
        uf="SP",
        simples=simples,
    )
    assert [row["cnpj"] for row in snapshot["records"]] == [
        "00123456000199",
        "AB12CD34000199",
    ]
    assert snapshot["records"][0]["opcao_pelo_mei"] is True
    assert snapshot["records"][1]["opcao_pelo_mei"] is None
    assert snapshot["records"][0]["logradouro"] == "Rua do Pão"
    result, rows = screen_snapshot(snapshot, exclude_mei=True)
    assert rows[0]["status"] == "excluido"
    assert rows[1]["status"] == "pendente"
    assert result["metadata"]["collection_source"] == "rfb_open_files"
    assert "arquivos locais" in result["metadata"]["completeness_scope"]


def test_cli_offline_mode_does_not_call_public_api(tmp_path, monkeypatch):
    cities = write_zip(tmp_path / "Municipios.zip", [["9999", "PRAIA GRANDE"]])
    folder = tmp_path / "Estabelecimentos"
    folder.mkdir()
    write_zip(folder / "parte0.zip", [establishment()])

    def no_network(*_args, **_kwargs):
        raise AssertionError("O modo local não deve consultar a API")

    monkeypatch.setattr(
        "fifteen_minute_city.infrastructure.cnpj_food.municipal_search", no_network
    )
    output = tmp_path / "pilot"
    assert (
        main(
            [
                "--municipio",
                "3541000",
                "--uf",
                "SP",
                "--rfb-city",
                "Praia Grande",
                "--rfb-establishments",
                str(folder),
                "--rfb-municipalities",
                str(cities),
                "--output-dir",
                str(output),
            ]
        )
        == 0
    )
    snapshot = json.loads((output / "snapshot.json").read_text())
    assert len(snapshot["records"]) == 1
    assert snapshot["source"] == "rfb_open_files"


def test_wrong_rfb_table_or_mixed_competences_are_not_silently_accepted(tmp_path):
    cities = write_zip(tmp_path / "Municipios.zip", [["9999", "PRAIA GRANDE"]])
    wrong = write_zip(tmp_path / "Wrong.zip", [["not", "30", "fields"]])
    with pytest.raises(ValueError, match="esperados 30"):
        extract_food(
            [wrong], cities, city="Praia Grande", municipality_ibge="3541000", uf="SP"
        )
    first = write_zip(tmp_path / "First.zip", [establishment()])
    second = write_zip(tmp_path / "Second.zip", [establishment()])
    with pytest.raises(ValueError, match="Não misture competências"):
        extract_food(
            [first, second],
            cities,
            city="Praia Grande",
            municipality_ibge="3541000",
            uf="SP",
        )
