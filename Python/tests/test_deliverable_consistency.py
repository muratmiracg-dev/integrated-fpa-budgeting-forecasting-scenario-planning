"""Committed deliverables must quote the governed scenario results.

The Excel model and the decks are built by a tool that is not part of this repository, so a
pipeline correction does not rebuild them. After the year-to-date scenario tax fix (#24) they,
the PBIP and the PDF kept the superseded Stress figures (net income TRY 35.4m, ending cash
TRY 115.9m). These checks read each file directly and compare it with ``Data/``.
"""

from __future__ import annotations

import base64
import io
import json
import re
import zipfile
from xml.etree import ElementTree

import pandas as pd
import pytest
from fpa_system.config import DATA_DIR

ROOT = DATA_DIR.parent
WORKBOOK = ROOT / "Excel" / "Integrated_FP&A_Budgeting_Forecasting_Scenario_Planning_Model.xlsx"
DECKS = [
    ROOT
    / "Presentation"
    / "Integrated_FPA_Budgeting_Forecasting_Scenario_Planning_Professional_Deck_EN.pptx",
    ROOT
    / "Presentation"
    / "Entegre_FPA_Butceleme_Tahminleme_Senaryo_Planlama_Profesyonel_Sunum_TR.pptx",
]
MODEL = (
    ROOT
    / "PowerBI"
    / "Integrated_FPA_PBIP"
    / "Integrated_FPA_Planning_Analytics.SemanticModel"
    / "model.bim"
)
PBIP_ZIP = ROOT / "PowerBI" / "Integrated_FPA_Planning_PBIP.zip"
REPORT = ROOT / "Reports" / "Integrated_FPA_Executive_Report_12_Page_Vector_HD.pdf"
NS = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
ORDER = ["Upside", "Base", "Downside", "Stress"]


@pytest.fixture(scope="module")
def scenarios() -> pd.DataFrame:
    return pd.read_csv(DATA_DIR / "scenario_summary.csv").set_index("Scenario")


def _sheet_values(sheet_number: int) -> dict[str, str]:
    with zipfile.ZipFile(WORKBOOK) as archive:
        root = ElementTree.fromstring(archive.read(f"xl/worksheets/sheet{sheet_number}.xml"))
    return {
        cell.get("r"): cell.find(f"{NS}v").text
        for cell in root.iter(f"{NS}c")
        if cell.find(f"{NS}v") is not None
    }


@pytest.mark.parametrize(
    ("sheet", "columns"),
    [
        (
            23,
            {
                "B": "RevenueTRY",
                "D": "EBITDATRY",
                "E": "NetIncomeTRY",
                "H": "EndingCashTRY",
                "I": "MinimumCashTRY",
            },
        ),
        (16, {"F": "RevenueTRY", "G": "EBITDATRY", "I": "EndingCashTRY", "J": "MinimumCashTRY"}),
        (21, {"H": "RevenueTRY", "I": "EBITDATRY", "J": "EndingCashTRY"}),
    ],
    ids=["Scenario Data", "Risk Analysis", "Dashboard Data"],
)
def test_workbook_scenario_tables_match_data(scenarios, sheet, columns) -> None:
    cells = _sheet_values(sheet)
    for offset, scenario in enumerate(ORDER):
        for column, field in columns.items():
            expected = scenarios.loc[scenario, field] / 1e6
            assert float(cells[f"{column}{6 + offset}"]) == pytest.approx(expected, abs=1e-6), (
                sheet,
                scenario,
                field,
            )


def test_scenario_control_matches_data(scenarios) -> None:
    cells = _sheet_values(3)
    for offset, scenario in enumerate(ORDER):
        assert float(cells[f"N{8 + offset}"]) == pytest.approx(
            scenarios.loc[scenario, "EndingCashTRY"] / 1e6, abs=1e-6
        )


@pytest.mark.parametrize("deck", DECKS, ids=["EN", "TR"])
def test_decks_quote_current_stress_cash(scenarios, deck) -> None:
    stress = scenarios.loc["Stress", "EndingCashTRY"] / 1e6
    with zipfile.ZipFile(deck) as archive:
        slides = " ".join(
            re.sub(r"<[^>]+>", " ", archive.read(name).decode("utf-8"))
            for name in archive.namelist()
            if re.fullmatch(r"ppt/slides/slide\d+\.xml", name)
        )
        charts = " ".join(
            archive.read(name).decode("utf-8")
            for name in archive.namelist()
            if "/charts/chart" in name
        )
    assert f"{stress:.1f}M" in slides
    assert "115.9M" not in slides
    cached = [float(v) for v in re.findall(r"<c:v>([0-9.]+)</c:v>", charts)]
    assert any(v == pytest.approx(stress, abs=1e-6) for v in cached)


def _embedded_table(model: dict, name: str) -> pd.DataFrame:
    table = next(t for t in model["model"]["tables"] if t["name"] == name)
    expression = "\n".join(table["partitions"][0]["source"]["expression"])
    encoded = re.search(r'Binary.FromText\("([^"]+)"', expression).group(1)
    return pd.read_csv(io.BytesIO(base64.b64decode(encoded)))


def test_pbip_embeds_current_scenarios(scenarios) -> None:
    folder = json.loads(MODEL.read_text(encoding="utf-8"))
    with zipfile.ZipFile(PBIP_ZIP) as archive:
        zipped = json.loads(
            archive.read("Integrated_FPA_Planning_Analytics.SemanticModel/model.bim").decode(
                "utf-8"
            )
        )
    assert zipped == folder
    embedded = _embedded_table(folder, "scenario_summary").set_index("Scenario")
    assert embedded.loc["Stress", "Ending Cash"] == pytest.approx(
        scenarios.loc["Stress", "EndingCashTRY"], rel=1e-9
    )


def test_pdf_report_quotes_current_stress_cash(scenarios) -> None:
    from pypdf import PdfReader

    text = " ".join(page.extract_text() for page in PdfReader(REPORT).pages)
    stress = scenarios.loc["Stress", "EndingCashTRY"] / 1e6
    assert f"TRY {stress:.1f}M" in text
    assert "TRY 115.9M" not in text
