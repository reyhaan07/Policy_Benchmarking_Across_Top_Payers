"""python -m polbench fetch | build | all | update"""
import sys

from . import build, ingest, update


def main():
    step = sys.argv[1] if len(sys.argv) > 1 else "all"
    if step == "update":
        sys.exit(update.main())
    if step not in ("fetch", "build", "all"):
        sys.exit(__doc__)
    failures = ingest.run() if step in ("fetch", "all") else []
    if step in ("build", "all"):
        r = build.run()
        a = r["accuracy"]
        print(f"{len(r['records'])} policies, {len(r['findings'])} findings, {len(r['code_conflicts'])} code conflicts")
        for name, s in {**a["groups"], "Overall": a["overall"]}.items():
            print(f"  {name:<18} precision {s['precision']:.3f}  recall {s['recall']:.3f}")
        print(f"  labels signed off by a reviewer: {a['reviewed']} of {a['policies']}")
    if failures:
        sys.exit(f"{len(failures)} documents could not be fetched")


if __name__ == "__main__":
    main()
