"""Synthetic IPC-2581 C acceptance data, never preloaded in normal startup."""
from pathlib import Path


def create_qt_fixture(folder):
    folder=Path(folder)
    folder.mkdir(parents=True,exist_ok=True)
    path=folder/"SYNTHETIC_QT_ONLY.xml"
    path.write_text('''<?xml version="1.0"?>
<IPC-2581 xmlns="http://webstds.ipc.org/2581" revision="C">
 <Content><DictionaryStandard units="MM"><EntryStandard id="pad"><Circle diameter="0.6"/></EntryStandard></DictionaryStandard>
 <DictionaryLineDesc units="MM"><EntryLineDesc id="line"><LineDesc lineWidth="0.12"/></EntryLineDesc></DictionaryLineDesc></Content>
 <Ecad><CadHeader units="MM"/><CadData>
 <Layer name="TOP" layerFunction="CONDUCTOR" side="TOP"/><Layer name="BOTTOM" layerFunction="CONDUCTOR" side="BOTTOM"/>
 <Layer name="DRILL" layerFunction="DRILL"><Span fromLayer="TOP" toLayer="BOTTOM"/></Layer>
 <Stackup><StackupGroup><StackupLayer layerOrGroupRef="TOP" thickness="0.035"/><StackupLayer layerOrGroupRef="BOTTOM" thickness="0.035"/></StackupGroup></Stackup>
 <Step name="SYNTHETIC_ACCEPTANCE_ONLY">
 <LogicalNet name="TEST_GND"><PinRef componentRef="TEST_R1" pin="1"/><PinRef componentRef="TEST_R2" pin="1"/></LogicalNet>
 <Profile><Polygon><PolyBegin x="-1" y="-1"/><PolyStepSegment x="22" y="-1"/><PolyStepSegment x="22" y="10"/><PolyStepSegment x="-1" y="10"/><PolyStepSegment x="-1" y="-1"/></Polygon></Profile>
 <LayerFeature layerRef="TOP"><Set net="TEST_GND">
 <Pad><Location x="0" y="0"/><StandardPrimitiveRef id="pad"/><PinRef componentRef="TEST_R1" pin="1"/></Pad>
 <Pad><Location x="20" y="0"/><StandardPrimitiveRef id="pad"/><PinRef componentRef="TEST_R2" pin="1"/></Pad>
 <Features><UserSpecial><Line startX="0" startY="0" endX="6" endY="0"><LineDescRef id="line"/></Line>
 <Line startX="6" startY="0" endX="10" endY="5"><LineDescRef id="line"/></Line></UserSpecial></Features>
 </Set></LayerFeature>
 <LayerFeature layerRef="BOTTOM"><Set net="TEST_GND"><Features><Line startX="0" startY="0" endX="10" endY="5"><LineDescRef id="line"/></Line></Features></Set></LayerFeature>
 <LayerFeature layerRef="DRILL"><Set net="TEST_GND"><Hole name="TEST_V1" diameter="0.2" platingStatus="VIA" x="0" y="0"/></Set></LayerFeature>
 </Step></CadData></Ecad></IPC-2581>''',encoding="utf-8")
    return path
