"""Net inventory, presentation selection and coordinate report use cases."""
from src.infrastructure.snapshots import capture_sources, copy_request, verify_sources


def attach_network_inventory(result, brd_path=""):
    """Select one coordinate owner, retaining independent source inventories.

    Never merge coordinates by matching net names across unregistered origins.
    No nearby CSV discovery: only this run's native evidence or parsed inputs.
    """
    from copy import deepcopy
    from src.adapters.net_inventory import inventory, native_inventory
    candidates = list(result.get("network_inventories", []))
    if brd_path:
        native = native_inventory(result.get("native_extraction", {}), brd_path)
        candidates.insert(0, native)
    chosen = next((i for i in candidates if i.get("has_geometry")),
                  next((i for i in candidates if i.get("net_count")), candidates[0] if candidates else None))
    chosen = deepcopy(chosen) if chosen is not None else inventory(warnings=["本轮资料未含可识别的网络名"])
    chosen["brd_path"] = brd_path
    chosen["input_fingerprints"] = deepcopy(result.get("input_fingerprints", []))
    chosen["alternatives"] = deepcopy(candidates)
    if len(candidates) > 1:
        chosen.setdefault("warnings", []).append("存在多个独立来源；当前窗口仅显示 " + chosen.get("name_source", "") + "，不跨原点混合坐标")
    result["net_inventory"] = chosen
    return result


def load_net_inventory(brd_path, files=()):
    from src.net_locate import load_net_inventory as load
    sources = capture_sources([brd_path, *files])
    result = load(brd_path, files=files)
    verify_sources(sources)
    result["input_fingerprints"] = sources
    return result


def find_nets(*args, **options):
    from src.net_locate import find_nets as find
    return find(*args, **options)


def export_net_csv(net, path):
    from src.net_locate import export_net_csv as export
    from pathlib import Path
    from src.infrastructure.staging import stage_outputs
    target = Path(path).resolve()
    net = copy_request(net)
    return stage_outputs(target.parent, lambda temp: export(net, str(Path(temp) / target.name)))


def parse_traces_csv(path):
    from src.net_locate import parse_traces_csv as parse
    return parse(path)
