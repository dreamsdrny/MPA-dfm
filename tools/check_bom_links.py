"""Read-only real or synthetic BOM acceptance from a source checkout."""
import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out",type=Path,required=True)
    parser.add_argument("--bom",default="")
    parser.add_argument("--native-snapshot",default="")
    parser.add_argument("--odb-inventory",default="")
    parser.add_argument("--step")
    args=parser.parse_args()
    from src.application.bom_link_diagnostic import check_bom_links
    result=check_bom_links(bom_path=args.bom,native_snapshot=args.native_snapshot,odb_path=args.odb_inventory,step=args.step)
    args.out.parent.mkdir(parents=True,exist_ok=True)
    args.out.write_text(json.dumps(result,ensure_ascii=False,indent=2,default=str),encoding="utf-8")
    summary={k:v for k,v in result.items() if k not in ("brd","odb","input_fingerprints")}
    for key in ("brd","odb"):
        if key in result:summary[key]={k:result[key].get(k) for k in ("placement_total","refdes_matched","nonplacement_total","findings")}
    print(json.dumps(summary,ensure_ascii=False))
    return 0 if result["valid"] else 1


if __name__=="__main__":
    import multiprocessing
    multiprocessing.freeze_support()
    raise SystemExit(main())
