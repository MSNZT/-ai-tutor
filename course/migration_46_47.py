"""Copy a pinned learner database into the expanded A0 draft."""
import argparse
import json
from pathlib import Path

if __package__:
    from .migration_42_43 import copy_migration, sha
    from .migration_43_44 import additive_compatibility, same_except, subset
else:
    from migration_42_43 import copy_migration, sha
    from migration_43_44 import additive_compatibility, same_except, subset

FROM_VERSION="2.0.0-draft.46"
TO_VERSION="2.0.0-draft.47"
APPROVED_PAIR=("46db749f02c53cfed550201f26a5555841d3257fe1682488788584892fd51d9d",
               "7d13cb930c728618369c266bc528cf07846f2debee17a2425953ef53a16ff253")
CHANGED_OUTCOMES={"en.a0.lexis.02.o03","en.a0.lexis.03.o01","en.a0.lexis.03.o02","en.a0.lexis.04.o02"}
SUPPLEMENT="a0_lexical_supplement.json"
PRESENTATION="presentation.json"


def compatibility(old_root,new_root):
    old_root,new_root=Path(old_root),Path(new_root)
    if (sha(old_root/"manifest.json"),sha(new_root/"manifest.json"))!=APPROVED_PAIR:
        raise ValueError("Unsupported A0 lexical expansion pair")
    report=additive_compatibility(old_root,new_root,from_version=FROM_VERSION,
                                  to_version=TO_VERSION,changed_outcomes=CHANGED_OUTCOMES)
    a,b=(root/"authoring/lessons" for root in (old_root,new_root))
    changed={SUPPLEMENT,PRESENTATION}
    old_files={p.name for p in a.glob("*.json")}
    if old_files!={p.name for p in b.glob("*.json")} or any(
            sha(a/name)!=sha(b/name) for name in old_files-changed):
        raise ValueError("Unexpected guided authoring changes")
    if (sha(b/SUPPLEMENT),sha(b/PRESENTATION))!=(
            "cc55ee15151d50c76ce082388613eae89d3fa67d06d54e71d9a9578785769d64",
            "f7079f7029d78ad6e48c5948497bb1943b2fcce8c8ba070f0dcaa423b4281131"):
        raise ValueError("Unrecognized A0 authoring sidecars")
    old_packs,new_packs=(json.loads((root/SUPPLEMENT).read_bytes()) for root in (a,b))
    same_except(old_packs,new_packs,{"packs"})
    added=subset(old_packs["packs"],new_packs["packs"],"id")
    if len(added)!=21 or any(not p["id"].startswith("a0.extra.batch_a_zero_foundation_") for p in added):
        raise ValueError("Unexpected A0 lexical packs")
    old_intro,new_intro=(json.loads((root/PRESENTATION).read_bytes()) for root in (a,b))
    for route,lesson in (("a0.personal.v1","personal_dialogue"),("a0.exchange.v1","exchange_at_class")):
        old_intro["routes"][route][lesson]=new_intro["routes"][route][lesson]
    if old_intro!=new_intro:
        raise ValueError("Unexpected lesson presentation changes")
    return report


def migrate(source,destination,old_root,new_root):
    return copy_migration(source,destination,old_root,new_root,compatibility(old_root,new_root))


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source",type=Path,required=True)
    parser.add_argument("--destination",type=Path,required=True)
    parser.add_argument("--old-root",type=Path,required=True)
    parser.add_argument("--new-root",type=Path,default=Path(__file__).resolve().parent)
    args=parser.parse_args()
    print(json.dumps(migrate(args.source,args.destination,args.old_root,args.new_root),indent=2))
    return 0


if __name__=="__main__":
    raise SystemExit(main())
