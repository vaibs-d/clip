"""UAT 12 Nov, end to end through the agent: la.workbook stores every formula's
result in the download, and la.sheets returns the five linked sheets laid out as
the bank's template lays them out. Needs the runtime, LibreOffice and the template,
so it runs in the image build and is skipped anywhere else."""
import asyncio
import base64
import pathlib
import sys
import zipfile
from io import BytesIO

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "src"))

PAYLOAD = {"caseId": "LA-TEST", "cif": "1234567", "customerName": "Test Trading LLC",
           "values": {"LA": {"B5": "ER/SME/2026/001", "A59": "TEST TRADING LLC", "C59": "1234567"}},
           "overflow": []}


def main():
    try:
        import agent
        import la_calc
    except Exception as exc:                      # no runtime here
        print("skip: %s" % exc)
        return
    if not la_calc.soffice() or agent._la_template_path() is None:
        print("skip: no LibreOffice or no template")
        return
    out = asyncio.run(agent.la_workbook(dict(PAYLOAD)))
    assert out.get("ok"), out
    calc = out["report"].get("calculated") or {}
    assert calc.get("CAM", 0) >= 500 and calc.get("Credit Tracker", 0) >= 30, out["report"]
    z = zipfile.ZipFile(BytesIO(base64.b64decode(out["base64"])))
    assert any(n.startswith("xl/worksheets/") for n in z.namelist())
    # 13 Nov: two <v> in a cell and Excel will not open the download.
    import xml.etree.ElementTree as ET
    ns = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
    for name in z.namelist():
        if name.startswith("xl/worksheets/sheet"):
            for c in ET.fromstring(z.read(name)).iter(ns + "c"):
                assert len(c.findall(ns + "v")) <= 1, ("two values", name, c.get("r"))
    got = asyncio.run(agent.la_sheets(dict(PAYLOAD)))
    assert got.get("ok"), got
    assert set(got["sheets"]) == set(la_calc.LINKED_SHEETS), sorted(got["sheets"])
    assert "TEST TRADING LLC" in got["sheets"]["CAM"], "CAM does not read the LA"
    assert "1234567" in got["sheets"]["Credit Tracker"]
    print("ok test_la_sheets_agent: stored results", sum(calc.values()), "| sheets", ", ".join(got["order"]))


if __name__ == "__main__":
    main()
