"""Copy a pinned learner database into the expanded A1 draft."""
import argparse
import json
from pathlib import Path

if __package__:
    from .migration_42_43 import copy_migration
    from .migration_43_44 import additive_supplement_compatibility
else:
    from migration_42_43 import copy_migration
    from migration_43_44 import additive_supplement_compatibility

FROM_VERSION="2.0.0-draft.47"
TO_VERSION="2.0.0-draft.48"
APPROVED_PAIR=("7d13cb930c728618369c266bc528cf07846f2debee17a2425953ef53a16ff253",
               "c8a9751e9033f25dfa697d5601682a827a317de8cf6e16b3c01e050b6c326a5b")
CHANGED_OUTCOMES={"en.a1.lexis."+sub for sub in
                  ("01.o01","01.o02","01.o03","02.o01","02.o02","02.o03","03.o01","03.o02","03.o03")}
def check_a1_expansion(old_root,new_root,*,versions,manifest_pair,supplement_sha,batch_id,pack_count):
    return additive_supplement_compatibility(
        old_root,new_root,versions=versions,manifest_pair=manifest_pair,
        changed_outcomes=CHANGED_OUTCOMES,level="A1",supplement_sha=supplement_sha,
        batch_id=batch_id,pack_count=pack_count)


def compatibility(old_root,new_root):
    return check_a1_expansion(
        old_root,new_root,versions=(FROM_VERSION,TO_VERSION),manifest_pair=APPROVED_PAIR,
        supplement_sha="db02cabd368e6ffbad0ed5edb5ef647da4a384e9132e44acd896de508c907c2a",
        batch_id="a_one_daily",pack_count=52)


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
    main()
