"""The KiCad reader on a made-up netlist and a made-up board (no KiCad needed)."""
from scotty import checks, kicad

NET = '''(export (version "E")
  (components
    (comp (ref "J1") (value "Conn_01x04") (description "Generic connector") (libsource (lib "Connector_Generic") (part "Conn_01x04")))
    (comp (ref "U1") (value "MCU") (description "STM32") (libsource (lib "MCU_ST") (part "STM32")))
    (comp (ref "U2") (value "BARO") (description "PLACEHOLDER: pin numbers are not the datasheet's") (libsource (lib "x") (part "y"))))
  (nets
    (net (code "1") (name "+5V") (node (ref "J1") (pin "1")) (node (ref "U1") (pin "1")))
    (net (code "2") (name "GND") (node (ref "J1") (pin "2")) (node (ref "U1") (pin "2")))
    (net (code "3") (name "/Radios/GPS_FC_RX") (node (ref "J1") (pin "3")) (node (ref "U1") (pin "3")))
    (net (code "4") (name "unconnected-(J1-Pin_4-Pad4)") (node (ref "J1") (pin "4")))
    (net (code "5") (name "I2C1_SDA") (node (ref "U1") (pin "5")) (node (ref "U2") (pin "1")))))'''

PCB = '''(kicad_pcb (version 20250101)
  (gr_rect (start 0 0) (end 40 20) (layer "Edge.Cuts"))
  (footprint "lib:big" (layer "F.Cu") (at 10 10 90) (property "Reference" "U1")
    (fp_rect (start -10 -5) (end 10 5) (layer "F.CrtYd")))
  (footprint "lib:cap" (layer "F.Cu") (at 30 10) (property "Reference" "C1")
    (fp_rect (start -10 -10) (end 10 10) (layer "F.CrtYd")))
  (footprint "lib:res" (layer "B.Cu") (at 5 5) (property "Reference" "R1")
    (fp_line (start -1 -1) (end 1 1) (layer "B.CrtYd")))
  (footprint "lib:pad" (layer "F.Cu") (at 1 1) (property "Reference" "TP1")))'''


def test_board_device_from_netlist():
    d = kicad.device_from_netlist(kicad.parse(NET), "made-up")
    assert d["pins"] == {"J1-1": {"kind": "power", "volts": 5.0, "net": "+5V"}, "J1-2": {"kind": "gnd", "net": "GND"},
                         "J1-3": {"kind": "uart_rx", "net": "/Radios/GPS_FC_RX"}, "J1-4": {"kind": "nc"}}
    assert d["needs"] == ["J1-1", "J1-2", "J1-3"] and d["unverified"] == ["U2"]
    found = checks.wiring(dict(devices=dict(board=d)))
    assert {f["code"] for f in found} == {"pin_unconnected", "pins_unverified"}, found


def test_kinds_from_net_names():
    k = lambda n: kicad.kind_of(n)["kind"]
    assert [k(n) for n in ("+3V3", "AVDD_1V8", "VBAT", "PGND", "CAN_H", "MIPI_CSI_RX_D0P", "UART2_TX", "I2C1_SCL",
                           "SPI1_SCLK", "/ESC1/PH_A", "THM_DM", "LED1_A")] == \
        ["power", "power", "power", "gnd", "can_h", "mipi", "uart_tx", "i2c_scl", "spi", "phase", "usb", "signal"]
    assert kicad.kind_of("+3V3")["volts"] == 3.3 and kicad.kind_of("AVDD_1V8")["volts"] == 1.8


def test_board_fill(tmp_path):
    """800 mm2 board; on top a 20 x 10 courtyard turned 90 degrees (200) and a 20 x 20 (400): 75 %, crowded."""
    (tmp_path / "b.kicad_pcb").write_text(PCB)
    r = kicad.board_fill(tmp_path / "b.kicad_pcb")
    assert r["board_mm2"] == 800.0 and r["sides"]["top"] == dict(parts=3, fill_pct=75.0)
    assert r["sides"]["bottom"] == dict(parts=1, fill_pct=0.5) and r["no_courtyard"] == ["TP1"]
    assert [f["code"] for f in r["findings"]] == ["board_crowded"]
