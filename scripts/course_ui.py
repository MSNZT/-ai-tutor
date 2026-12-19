"""Return the same non-secret dashboard JSON used by both clients."""
import argparse
import json
from pathlib import Path
import sys
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from course.ui_catalog import public_dashboard,change_profile,DB_NAME
def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--db",type=Path,default=ROOT/"data"/DB_NAME)
    parser.add_argument("--action",choices=("create","select","rename","logout","delete","set_level"))
    parser.add_argument("--level",help="Preview a route, or persist the choice with create/set_level; not an awarded level")
    parser.add_argument("--profile-id")
    parser.add_argument("--name")
    parser.add_argument("--vocab",choices=("next","reveal","rate","skip","export"))
    parser.add_argument("--pronunciation",choices=("catalog","start","complete","skip","settings"))
    parser.add_argument("--unit-id")
    parser.add_argument("--practice-token")
    parser.add_argument("--pronunciation-mode",choices=("manual","after_lesson"))
    parser.add_argument("--card-id")
    parser.add_argument("--rating")
    args=parser.parse_args()
    args.db.parent.mkdir(parents=True,exist_ok=True)
    try:
        if args.pronunciation:
            from course.ui_pronunciation import action
            value=action(args.db,ROOT/"course",args.pronunciation,expected=args.profile_id,
                         unit_id=args.unit_id,token=args.practice_token,mode=args.pronunciation_mode)
        elif args.vocab:
            from course.ui_vocabulary import action
            value=action(args.db,ROOT/"course",args.vocab,expected=args.profile_id,token=args.card_id,rating=args.rating)
        else:
            value=change_profile(args.db,ROOT/"course",args.action,profile_id=args.profile_id,name=args.name,level=args.level) if args.action else public_dashboard(args.db,ROOT/"course",level=args.level)
    except (ValueError,RuntimeError) as exc:
        value={"error":str(exc)}
    print(json.dumps(value,ensure_ascii=False))
if __name__=="__main__":
    main()
