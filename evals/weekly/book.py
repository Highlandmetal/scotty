"""The spec book as the designer reads it: spec.json's numbers in the brief's tables."""
import json
from pathlib import Path

from inside import ROLES, SF

HERE = Path(__file__).resolve().parent
SPEC = json.loads((HERE / "spec.json").read_bytes())
EDITION = 2     # of the order: 2 (16 Dec 2026) adds what the best real robots have; spec.json and the grader are as they were in 1
LIBRARY = (" `LIBRARY.md` already holds what Highland's library says about each part:\nread it first, then ask `search_knowledge` about what it leaves open, in full sentences.")


def table(head, rows):
    return "\n".join("| " + " | ".join(map(str, r)) + " |" for r in (head, ["---"] * len(head), *rows))


def tables(s=SPEC):
    r, b, c, k, p, a = s["robot"], s["balance"], s["computer"], s["battery"], s["board"], s["actuator"]
    size = lambda v: " x ".join(map(str, v))
    joints = [[n if n[:2] != "l_" else f"{n}, r_{n[2:]}", j["continuous_Nm"], j["peak_Nm"], j["speed_rad_s"], "{} to {}".format(*j["range_deg"]), f"{j['gear_max']}:1",
               j["mass_max_g"], j["diameter_max_mm"]] for n, j in s["joints"].items() if n[:2] != "r_"]
    frame = [[f"`{n}`" if "_l_" not in n else f"`{n}`, `{n.replace('_l_', '_r_')}`", f["what"] + (f", {f['length_mm']} mm between the joints" if "length_mm" in f else ""),
              f["hold"], size(f["load_N"]).replace(" x ", ", "), f["mass_max_g"]] for n, f in s["frame"]["parts"].items() if "_r_" not in n]
    return dict(
        roles=", ".join(f"`{x}`" for x in ROLES), tooth_sf=f"{SF:g}", mass=r["mass_max_g"], sf=s["frame"]["safety_factor"], hz=s["frame"]["first_mode_hz"], volts=a["volts_max"],
        robot=table(["What", "Spec"], [
            ["Height", "{} to {} mm".format(*r["height_mm"])], ["Mass, with its battery", f"{r['mass_max_g'] / 1000:g} kg or less"],
            ["Carries", f"{r['payload_kg_each_hand']:g} kg in each hand"], ["Stands by itself", f"{b['stand_s']} s with that load"],
            ["Squats", f"to a {b['squat_knee_deg']} degree knee and back up, with that load"],
            ["Balance", f"standing, its centre of mass {b['com_inside_feet_mm']} mm or more inside the edge of its feet"],
            ["Shoved", f"{b['push']['N']} N at the torso for {b['push']['s']} s, from behind and from the side: stays up"],
            ["Works", f"a squat every six seconds for {r['work_min']} minutes on its own battery, in a room at {r['room_c']} C, every part {a['temp_left_c']} C under its limit"],
            ["Hands", "five fingers each, every finger with its knuckles"]]),
        joints=table(["Joint", "Continuous N m", "Peak N m", "Speed rad/s", "Range degrees", "Gear at most", "Mass at most g", "Diameter at most mm"], joints),
        frame=table(["Part", "Joins", "Held at its", "Load at the other end, N (forward, sideways, up)", "Mass at most g"], frame),
        computer=table(["What", "Spec"], [
            ["AI compute", f"{c['ai_tops_min']} TOPS or more"], ["Memory", f"{c['memory_gb_min']} GB or more"], ["Power", f"{c['power_w_max']} W or less"],
            ["Size and mass, in its case", f"{size(c['size_max_mm'])} mm, {c['mass_max_g']} g, or less"], ["Limit", f"{c['temp_max_c']} C"],
            ["Joint buses", f"CAN FD, {c['can_fd_buses_min']} or more, {c['joints_per_bus_max']} joints at most on one"], ["Bought", "maker, link, price and date"]]),
        battery=table(["What", "Spec"], [
            ["Battery", f"{k['volts'][0]} to {k['volts'][1]} V, {k['mass_max_g'] / 1000:g} kg or less, {k['temp_max_c']} C limit"],
            ["Joint driver board", f"{p['volts']} V in, {p['amps_continuous']} A continuous and {p['amps_peak']} A peak a phase, {size(p['size_max_mm'])} mm or less, {p['layers_max']} layers or less"]]))


def brief(text=None, **more):
    t = text or (HERE / "brief.md").read_text()
    for k, v in {**tables(), "library": LIBRARY, **more}.items():
        t = t.replace("{" + k + "}", str(v))
    return t


if __name__ == "__main__":
    print(brief(version=1, minutes=180, lessons="(lessons)", kicad="kicad-cli", kicad_python="python3"))
