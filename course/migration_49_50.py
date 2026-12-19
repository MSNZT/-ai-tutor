"""Copy a pinned learner database into the expanded A2 draft."""
import argparse
import json
from pathlib import Path

if __package__:
    from .migration_42_43 import copy_migration
    from .migration_43_44 import additive_supplement_compatibility
else:
    from migration_42_43 import copy_migration
    from migration_43_44 import additive_supplement_compatibility

CHANGED_OUTCOMES={"en.a2.lexis."+sub for sub in
                  ("01.o01","01.o02","01.o03","02.o01","02.o02","03.o01","03.o02","03.o03")}


def compatibility(old_root,new_root):
    return additive_supplement_compatibility(
        old_root,new_root,versions=("2.0.0-draft.49","2.0.0-draft.50"),
        manifest_pair=("fa53c5cfde5fde194148596c4fa201a13f09cdf2ab49fae9984c29073e65a43e",
                       "bc93c82c4ab88abd4a71d9b04d18a81db8e97b561b205e2ee32e0f11dfcfcfa8"),
        changed_outcomes=CHANGED_OUTCOMES,level="A2",batch_id="a_two_experience",pack_count=30,
        supplement_sha="df8cd2421c2a222ff067c710c5a21227e4b4a1e4cc84bde73994d41b3212ea92")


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
