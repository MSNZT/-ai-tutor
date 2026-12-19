"""Copy a pinned learner database after reaching the A1 lexical target."""
import argparse
import json
from pathlib import Path

if __package__:
    from .migration_42_43 import copy_migration
    from .migration_47_48 import check_a1_expansion
else:
    from migration_42_43 import copy_migration
    from migration_47_48 import check_a1_expansion


def compatibility(old_root,new_root):
    return check_a1_expansion(
        old_root,new_root,versions=("2.0.0-draft.48","2.0.0-draft.49"),
        manifest_pair=("c8a9751e9033f25dfa697d5601682a827a317de8cf6e16b3c01e050b6c326a5b",
                       "fa53c5cfde5fde194148596c4fa201a13f09cdf2ab49fae9984c29073e65a43e"),
        supplement_sha="f5fb5b969b87f8e2cace75343818ecde92c0b765302394c62a9ef1c13b3ac760",
        batch_id="a_one_core",pack_count=55)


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
