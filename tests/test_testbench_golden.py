"""Parsers for the NIST golden data, on tiny inline snippets (no NIST data in the repo)."""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from testbench.golden import score as G  # noqa: E402
from testbench.golden.fetch import SKIP_RE  # noqa: E402

STEP = """ISO-10303-21;
HEADER;
ENDSEC;
DATA;
#4=( LENGTH_UNIT() NAMED_UNIT(*) SI_UNIT(.MILLI.,.METRE.) );
#5=( CONVERSION_BASED_UNIT('INCH',#6) LENGTH_UNIT() NAMED_UNIT(#7) );
#70=( LENGTH_MEASURE_WITH_UNIT() MEASURE_REPRESENTATION_ITEM() MEASURE_WITH_UNIT(LENGTH_MEASURE(35.),#4)
 REPRESENTATION_ITEM('nominal value') );
#71=( LENGTH_MEASURE_WITH_UNIT() MEASURE_REPRESENTATION_ITEM() MEASURE_WITH_UNIT(LENGTH_MEASURE(0.),#4)
 REPRESENTATION_ITEM('upper limit') );
#72=( LENGTH_MEASURE_WITH_UNIT() MEASURE_REPRESENTATION_ITEM() MEASURE_WITH_UNIT(LENGTH_MEASURE(-0.2),#4)
 REPRESENTATION_ITEM('lower limit') );
#80=( LENGTH_MEASURE_WITH_UNIT() MEASURE_REPRESENTATION_ITEM() MEASURE_WITH_UNIT(LENGTH_MEASURE(1.5),#5)
 REPRESENTATION_ITEM('nominal value') );
#58=TOLERANCE_VALUE(#72,#71);
#64=PLUS_MINUS_TOLERANCE(#58,#120);
#104=SHAPE_DIMENSION_REPRESENTATION('',(#70),#9);
#105=SHAPE_DIMENSION_REPRESENTATION('',(#80),#9);
#120=DIMENSIONAL_SIZE(#130,'diameter');
#121=DIMENSIONAL_LOCATION('distance',$,#131,#132);
#112=DIMENSIONAL_CHARACTERISTIC_REPRESENTATION(#120,#104);
#113=DIMENSIONAL_CHARACTERISTIC_REPRESENTATION(#121,#105);
#90=FLATNESS_TOLERANCE('flat','',#91,#92);
#91=( LENGTH_MEASURE_WITH_UNIT() MEASURE_REPRESENTATION_ITEM() MEASURE_WITH_UNIT(LENGTH_MEASURE(0.05),#4)
 REPRESENTATION_ITEM('magnitude') );
ENDSEC;
END-ISO-10303-21;
"""

QIF = """<?xml version="1.0"?>
<QIFDocument xmlns="http://qifstandards.org/xsd/qif2">
 <Characteristics>
  <CharacteristicDefinitions>
   <DiameterCharacteristicDefinition id="1"><Name>D1</Name>
    <Tolerance><MaxValue>0.05</MaxValue><MinValue>-0.05</MinValue></Tolerance></DiameterCharacteristicDefinition>
  </CharacteristicDefinitions>
  <CharacteristicNominals>
   <DiameterCharacteristicNominal id="2"><CharacteristicDefinitionId>1</CharacteristicDefinitionId>
    <TargetValue>12.7</TargetValue></DiameterCharacteristicNominal>
  </CharacteristicNominals>
 </Characteristics>
</QIFDocument>
"""

PARTDATA = """2018-03-01T10:00:00.000000Z|Program_Name_Running|OP1-BOTTOM
2018-03-01T10:00:01.000000Z|Program_Status|ACTIVE
2018-03-01T10:05:00.000000Z|Program_Runtime_Seconds|290
2018-03-01T10:05:01.000000Z|Program_Status|PROGRAM_COMPLETED
2018-03-01T10:06:00.000000Z|Program_Status|ACTIVE
2018-03-01T10:08:00.000000Z|Program_Runtime_Seconds|118.5
2018-03-01T10:08:02.000000Z|Program_Status|PROGRAM_COMPLETED
"""


def test_step_pmi_dimensions_units_and_tolerance(tmp_path):
    p = tmp_path / "x.stp"
    p.write_text(STEP)
    r = G.pmi_dimensions(p)
    dims = {d["id"]: d for d in r["dimensions"]}
    d = dims["#120"]
    assert d["nominal"] == 35.0 and d["lower"] == -0.2 and d["upper"] == 0.0 and d["unit"] == "mm"
    assert dims["#121"]["nominal"] == 38.1 and dims["#121"]["upper"] is None  # inch -> mm
    assert [g["type"] for g in r["gdt"]] == ["FLATNESS_TOLERANCE"] and r["gdt"][0]["magnitude"] == 0.05


def test_qif_characteristics(tmp_path):
    p = tmp_path / "x.qif"
    p.write_text(QIF)
    (c,) = G.qif_characteristics(p)
    assert c["type"] == "Diameter" and c["nominal"] == 12.7 and c["max"] == 0.05 and c["name"] == "D1"


def test_partdata_blocks(tmp_path):
    p = tmp_path / "Box-01of20.txt"
    p.write_text(PARTDATA)
    b = G.program_blocks(p)
    assert len(b) == 2 and b[0]["runtime_s"] == 290 and b[1]["runtime_s"] == 118.5
    assert b[0]["program"] == "OP1-BOTTOM" and abs(b[0]["wall_s"] - 300) < 1


def test_fastener_skip():
    assert SKIP_RE.search("CAD/Rev-D/91274A118.SLDPRT") and SKIP_RE.search("90591A141.SLDPRT")
    assert not SKIP_RE.search("CAD/nist_mtc_crada_plate.STEP")
