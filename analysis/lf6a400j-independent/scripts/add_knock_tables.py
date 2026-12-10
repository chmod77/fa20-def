#!/usr/bin/env python3
"""Overlay the code-traced knock-control tables onto the research definitions.

Run after build_research_definition.py (it regenerates the XML from scratch):
    python3 scripts/add_knock_tables.py RR_LF6A401A_INDEPENDENT_RESEARCH.xml [more.xml ...]

Evidence: KNOCK_ZONE_TRACE.md (traced 2026-12-11 on LF6A400J; every address below is
byte-identical in LF6A401A). Table *roles* are proven from code flow (which value is
compared, subtracted, clamped). Physical units marked "(inferred)" rest on scale fits
and log cross-checks, not on an OBD/SSM converter anchor, so per the project rules
they stay labelled as inferred. Every table stays locked.
"""
import sys
import xml.etree.ElementTree as ET

CAT = "Knock control (code-traced)"
DEG = "0.3515625"          # deg per high-byte count of the feedback value (inferred: 90/256)
NOTE = " Evidence: analysis/lf6a400j-independent/KNOCK_ZONE_TRACE.md."


def scaling(el, st, units="raw", expr="x", to_byte="x", fmt="0"):
    ET.SubElement(el, "scaling", units=units, expression=expr, to_byte=to_byte, format=fmt,
                  fineincrement="1", coarseincrement="1", storagetype=st, endian="big")


def static_axis(parent, name, labels):
    ax = ET.SubElement(parent, "table", type="Static Y Axis", name=name, sizey=str(len(labels)))
    for l in labels:
        ET.SubElement(ax, "data").text = str(l)


def array(rom, name, addr, st, n, labels, desc, **sc):
    t = ET.SubElement(rom, "table", type="2D", name=name, category=CAT, storageaddress=f"{addr:X}",
                      storagetype=st, endian="big", locked="true", userlevel="1",
                      description=desc + NOTE, sizey=str(n))
    scaling(t, st, **sc)
    static_axis(t, "Index", labels)


def scalar(rom, name, addr, st, desc, **sc):
    t = ET.SubElement(rom, "table", type="1D", name=name, category=CAT, storageaddress=f"{addr:X}",
                      storagetype=st, endian="big", locked="true", userlevel="1", description=desc + NOTE)
    scaling(t, st, **sc)


def rename(rom, addr, name, desc, axes=None, **sc):
    for t in rom.findall("table"):
        if t.get("storageaddress") == f"{addr:X}":
            t.set("name", name); t.set("category", CAT)
            t.set("description", desc + NOTE + " Original layout note: " + t.get("description", ""))
            if sc:
                s = t.find("scaling"); s.attrib.update({k: v for k, v in
                    dict(units=sc.get("units", "raw"), expression=sc.get("expr", "x"),
                         to_byte=sc.get("to_byte", "x"), format=sc.get("fmt", "0")).items()})
            for ax, (aname, asc) in zip(t.findall("table"), axes or []):
                ax.set("name", aname)
                if asc:
                    ax.find("scaling").attrib.update(units=asc[0], expression=asc[1], to_byte=asc[2], format=asc[3])
            return True
    return False


def apply(rom):
    # Remove any earlier overlay so the script is idempotent.
    for t in list(rom.findall("table")):
        if t.get("category") == CAT and t.get("name", "").startswith("Knock "):
            if "Original layout note" not in t.get("description", ""):
                rom.remove(t)

    cyl = [1, 2, 3, 4]
    band = list(range(16))
    RPM = ("rpm (inferred)", "x/256*50", "x*256/50", "0")
    LOADIDX = ("load index (inferred: tracks MAP)", "x/256", "x*256", "0.0")

    # Detection
    for c, a in zip(cyl, (0xCBCE, 0xCBEE, 0xCC0E, 0xCC2E)):
        array(rom, f"Knock Threshold Cyl {c}", a, "uint16", 16, band,
              f"Per-cylinder knock threshold. Knock is declared when intensity 0xFFFF1620[cyl] exceeds "
              f"this (0xA4000, via 0xA33A4 -> 0xFFFF162C). Indexed by band byte 0xFFFF2A04 (probably an rpm band, edges unresolved). "
              f"Units: signal/background ratio x256 (inferred from 0xA2430 math).",
              units="ratio", expr="x/256", to_byte="x*256", fmt="0.00")
    for c, a in zip(cyl, (0x14AAF, 0x14ABF, 0x14ACF, 0x14ADF)):
        array(rom, f"Knock Sensor Gain Cyl {c}", a, "uint8", 16, band,
              f"Per-cylinder intensity divisor (0xA2430): intensity = (X<<13)/(gain*ref). 32 = neutral; higher = less sensitive. "
              f"Indexed by band (edges unresolved). Capped by 0x14AEF.",
              units="x neutral", expr="x/32", to_byte="x*32", fmt="0.00")
    scalar(rom, "Knock Sensor Gain Cap", 0x14AEF, "uint8", "Upper cap applied to the per-cylinder gain (0xA2430).")
    for c, a in zip(cyl, (0xD05A, 0xD07A, 0xD09A, 0xD0BA)):
        array(rom, f"Knock Threshold Secondary Cyl {c}", a, "uint16", 16, band,
              "Secondary detector threshold (0xA3AC8 via 0xA33F0 -> 0xFFFF1634, sets 0xFFFF04B3 bit6). "
              "All 0xFFFF in this ROM = detector disabled.",
              units="ratio", expr="x/256", to_byte="x*256", fmt="0.00")
    scalar(rom, "Knock Secondary Condition Limit", 0xCC4E, "uint16",
           "Second condition in 0xA4000 (0xFFFF2A06[cyl] >= this also flags knock). 65535 = effectively off.")
    array(rom, "Knock Intensity Parameters (unresolved)", 0xCBC0, "uint8", 16, list(range(16)),
          "Parameter block read by 0xA2430. [12] caps a counter (<=5). Roles of the other bytes unresolved.")

    # Feedback correction behaviour
    array(rom, "Knock Feedback Step", 0xCDA0, "int16", 3, ["Retard (heavy)", "Retard", "Recovery"],
          "Per-event feedback correction step (0x9E6CE): [0] subtracted in states 9-11, [1] in state 8, "
          "[2] added in recovery states 5-7. Matches logged -1.406 / +0.352 deg steps.",
          units="deg (inferred)", expr=f"x/256*{DEG}", to_byte=f"x*256/{DEG}", fmt="0.000")
    scalar(rom, "Knock Feedback Retard Limit", 0xCDA6, "int8",
           "Hard lower clamp on the per-zone feedback value (0x9E68C).",
           units="deg (inferred)", expr=f"x*{DEG}", to_byte=f"x/{DEG}", fmt="0.00")
    scalar(rom, "Knock Feedback Advance Limit", 0xCDA7, "int8",
           "Hard upper clamp on the per-zone feedback value (0x9E68C).",
           units="deg (inferred)", expr=f"x*{DEG}", to_byte=f"x/{DEG}", fmt="0.00")
    scalar(rom, "Knock Feedback Minimum Range", 0xCDA8, "uint8",
           "Retard states require range 0xFFFF04BA >= this (0x9EA38).")
    scalar(rom, "Knock Feedback Recovery Delay", 0xCDAA, "uint16",
           "Knock-free count 0xFFFF0C36 must reach this before each recovery step (0x9EA38). "
           "Logged recovery was ~1 step/s, so ~10 ms per count (inferred).", units="counts")
    scalar(rom, "Knock Feedback Range Split", 0xCDF6, "uint8",
           "Splits range 0xFFFF04BA into advance (16-x)/16 and retard x/16 portions for the recovery "
           "ceiling and state choice (0x9EA38/0x9E6CE); copied to 0xFFFF3669 by 0x9FA10.", units="/16")
    scalar(rom, "Knock Feedback Output Filter Rate", 0xD058, "uint8",
           "Rate for the filter between the per-zone value 0xFFFF0C1A and logged FBK 0xFFFF04BB (0xA304C).")

    # Feedback zone grid (storage cells of 0xFFFF389C, index 0xFFFF04A3)
    array(rom, "Knock Feedback Zone Load Breakpoints", 0xCDAC, "uint16", 4, [1, 2, 3, 4],
          "Load breakpoints of the 35-cell feedback storage grid (0x9EC30, input 0xFFFF09B4). Cell = rpm column*5 + load row.",
          units=LOADIDX[0], expr=LOADIDX[1], to_byte=LOADIDX[2], fmt="0.0")
    scalar(rom, "Knock Feedback Zone Load Hysteresis", 0xCDB4, "uint16", "Hysteresis for the load breakpoints (0x9EC30).",
           units=LOADIDX[0], expr=LOADIDX[1], to_byte=LOADIDX[2], fmt="0.00")
    array(rom, "Knock Feedback Zone RPM Breakpoints", 0xCDB6, "uint16", 6, [1, 2, 3, 4, 5, 6],
          "RPM breakpoints of the 35-cell feedback storage grid (0x9EC30, input 0xFFFF2ADA).",
          units=RPM[0], expr=RPM[1], to_byte=RPM[2], fmt="0")
    scalar(rom, "Knock Feedback Zone RPM Hysteresis", 0xCDC2, "uint16", "Hysteresis for the rpm breakpoints (0x9EC30).",
           units=RPM[0], expr=RPM[1], to_byte=RPM[2], fmt="0")

    # No-recovery zone grid (0xA3118 -> 0xFFFF04BC / 0xFFFF04BD)
    array(rom, "Knock No-Recovery Zone Load Breakpoints", 0x14AF2, "uint16", 4, [1, 2, 3, 4],
          "Load breakpoints of the 7x5 zone grid used for the no-recovery flag (0xA3118, input 0xFFFF09B4).",
          units=LOADIDX[0], expr=LOADIDX[1], to_byte=LOADIDX[2], fmt="0.0")
    scalar(rom, "Knock No-Recovery Zone Load Hysteresis", 0x14AFA, "uint16", "Hysteresis (0xA3118).",
           units=LOADIDX[0], expr=LOADIDX[1], to_byte=LOADIDX[2], fmt="0.00")
    array(rom, "Knock No-Recovery Zone RPM Breakpoints", 0x14AFC, "uint16", 6, [1, 2, 3, 4, 5, 6],
          "RPM breakpoints of the 7x5 zone grid (0xA3118, input 0xFFFF2ADA). Confirmed against logged zone changes at 2100 rpm.",
          units=RPM[0], expr=RPM[1], to_byte=RPM[2], fmt="0")
    scalar(rom, "Knock No-Recovery Zone RPM Hysteresis", 0x14B08, "uint16", "Hysteresis (0xA3118).",
           units=RPM[0], expr=RPM[1], to_byte=RPM[2], fmt="0")

    ok = [
        rename(rom, 0x14B0A, "Knock No-Recovery Zone Flag",
               "1 = feedback knock correction may not recover in this zone (flag -> 0xFFFF04BD -> blocks states 4-7 in 0x9EA38). "
               "Index = rpm column*5 + load row of the 0xA3118 grid (rpm edges 2100/3000/3400/3800/4300/8000, load 110/130/150/170).",
               axes=[("Zone index (rpm col*5 + load row)", None)]),
        rename(rom, 0xCE58, "Knock Feedback Range (DAM low)",
               "Feedback range 0xFFFF04BA = DAM*A + (1-DAM)*B (0xA2F20); this is B. Blend factor 0xFFFF0E90, very likely DAM (inferred). "
               "0 = no feedback correction (light load).",
               axes=[("Engine Speed (inferred)", RPM), ("Load index (inferred)", LOADIDX)]),
        rename(rom, 0xCF58, "Knock Feedback Range (DAM high)",
               "Feedback range 0xFFFF04BA = DAM*A + (1-DAM)*B (0xA2F20); this is A. Blend factor 0xFFFF0E90, very likely DAM (inferred).",
               axes=[("Engine Speed (inferred)", RPM), ("Load index (inferred)", LOADIDX)]),
    ]
    return ok


def main():
    for p in sys.argv[1:]:
        tree = ET.parse(p)
        rom = tree.getroot().find("rom")
        ok = apply(rom)
        ET.indent(tree, space="  ")
        tree.write(p, encoding="utf-8", xml_declaration=True)
        n = sum(1 for t in rom.findall("table") if t.get("category") == CAT)
        print(f"{p}: {n} knock tables, renamed existing: {ok}")


if __name__ == "__main__":
    main()
