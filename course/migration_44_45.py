"""Copy-only draft.44 -> draft.45 vocabulary expansion; close all writers first."""
import argparse
import json
from pathlib import Path
if __package__:
    from .migration_42_43 import copy_migration
    from .migration_43_44 import additive_compatibility
else:
    from migration_42_43 import copy_migration
    from migration_43_44 import additive_compatibility

FROM_VERSION="2.0.0-draft.44"
TO_VERSION="2.0.0-draft.45"
CHANGED_OUTCOMES={
    "en.a2.lexis.01.o01","en.a2.lexis.01.o02","en.a2.lexis.01.o03","en.a2.lexis.02.o01",
    "en.b1.lexis.01.o01","en.b1.lexis.01.o02","en.b1.lexis.01.o03",
}

def compatibility(old_root,new_root):
    return additive_compatibility(old_root,new_root,from_version=FROM_VERSION,to_version=TO_VERSION,changed_outcomes=CHANGED_OUTCOMES)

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
