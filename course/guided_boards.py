"""Typed, presentation-only boards. Optional assembly is formative practice.

The authored route, written answers, hidden stimuli and evidence contracts
are not altered. Only the server sees assembly order and feedback rules.
"""
import json

PATH="authoring/lessons/boards.json"


def _text(value,limit=240):
    return isinstance(value,str) and bool(value.strip()) and len(value)<=limit


def _validate(board):
    if (not isinstance(board,dict) or not {"route","kind","source","visual"}<=set(board)
            or set(board)-{"route","kind","source","visual","practice","references"}
            or not _text(board["route"],120) or board["kind"] not in ("study","read_choice","model")
            or not _text(board["source"],2000)):
        raise ValueError("Invalid guided board")
    visual=board["visual"]
    if not isinstance(visual,dict) or set(visual)!={"type","columns","rows"} or visual["type"]!="table":
        raise ValueError("Invalid guided board visual")
    columns=visual["columns"]
    rows=visual["rows"]
    if (not isinstance(columns,list) or not 2<=len(columns)<=3
            or any(not isinstance(col,dict) or set(col)!={"label","lang"}
                   or not _text(col["label"],80) or col["lang"] not in ("en","ru") for col in columns)
            or not isinstance(rows,list) or not 1<=len(rows)<=8
            or any(not isinstance(row,list) or len(row)!=len(columns)
                   or any(not _text(cell,180) for cell in row) for row in rows)):
        raise ValueError("Invalid guided table")
    # A reading board is a faithful layout of the existing visible menu.
    # No extra translation or hint may be introduced during assessment.
    if board["kind"]=="read_choice":
        if len(columns)!=2 or board["source"]!=columns[0]["label"]+"\n"+"\n".join(" — ".join(row) for row in rows):
            raise ValueError("Reading table must preserve the authored stimulus")
    if board["kind"]=="model":
        refs=board.get("references")
        if (not isinstance(refs,list) or not refs or len(refs)>8
                or any(not _text(s,120) for s in refs) or len(set(refs))!=len(refs)):
            raise ValueError("Model table requires authored example references")
    elif "references" in board:
        raise ValueError("Only a model table may reference prior modeled examples")
    if "practice" not in board:
        return
    p=board["practice"]
    if (board["kind"]!="study" or not isinstance(p,dict)
            or set(p)!={"type","prompt","tiles","answer","hint","success"} or p["type"]!="assemble"
            or any(not _text(p[k],400) for k in ("prompt","hint","success"))):
        raise ValueError("Assembly is only available as study practice")
    tiles=p["tiles"]
    order=p["answer"]
    if (not isinstance(tiles,list) or not 3<=len(tiles)<=10
            or any(not _text(tile,48) or tile!=tile.strip() for tile in tiles)
            or not isinstance(order,list) or any(type(i) is not int for i in order)
            or sorted(order)!=list(range(len(tiles)))
            or [tiles[i] for i in order]==tiles):
        raise ValueError("Invalid assembly tiles or order")
    # Optional drill must assemble an explicitly taught example, not a
    # future test answer. Exact spacing/case/punctuation are intentional.
    phrase=" ".join(tiles[i] for i in order)
    if not any(phrase==cell or phrase in cell.split(" / ") for row in rows for cell in row):
        raise ValueError("Assembly example must already be visible in the study board")
    if phrase not in board["source"]:
        raise ValueError("Assembly example must occur in the authored study stimulus")


def load_boards(root):
    path=root/PATH
    if not path.is_file():
        return {}
    doc=json.loads(path.read_bytes())
    if (not isinstance(doc,dict) or set(doc)!={"schema_version","boards"}
            or type(doc["schema_version"]) is not int or doc["schema_version"]!=1
            or not isinstance(doc["boards"],dict)):
        raise ValueError("Invalid guided boards document")
    for step_id,board in doc["boards"].items():
        if not _text(step_id,120):
            raise ValueError("Invalid guided board ID")
        _validate(board)
    return doc["boards"]


def board_for_step(boards,plan,step):
    board=boards.get(step["id"])
    if board is None:
        return None
    model=step["kind"]=="model"
    if (board["route"]!=plan.route_id or board["kind"]!=step["kind"]
            or board["source"]!=step.get("cue" if model else "stimulus")
            or (not model and step.get("cue"))):
        raise ValueError("Guided board no longer matches the visible authored activity: "+step["id"])
    if model:
        # Only the current public model and earlier models in THIS lesson.
        lesson,_=plan.steps[step["id"]]
        index=next(i for i,s in enumerate(lesson["steps"]) if s["id"]==step["id"])
        available={s["id"]:s["cue"] for s in lesson["steps"][:index+1] if s["kind"]=="model"}
        refs=board["references"]
        cells=[cell for row in board["visual"]["rows"] for cell in row]
        if step["id"] not in refs or any(sid not in available or available[sid] not in cells for sid in refs):
            raise ValueError("Model table may only use already presented or current model examples")
    return board


def check_boards(boards,plans,patches):
    if __package__:
        from .guided_presentation import presented_step
    else:
        from guided_presentation import presented_step
    visited=set()
    for plan in plans:
        for sid,(_,authored) in plan.steps.items():
            if sid in boards:
                _validate(boards[sid])
                if sid in visited:
                    raise ValueError("Ambiguous guided board step: "+sid)
                board_for_step(boards,plan,presented_step(patches,authored))
                visited.add(sid)
    if visited!=set(boards):
        raise ValueError("Unknown guided board step")
    return len(visited)


def public_visual(board):
    # Never include the complete authored record, grading order or hint.
    visual=board["visual"]
    return {"type":"table","columns":[dict(c) for c in visual["columns"]],
            "rows":[list(r) for r in visual["rows"]]}


def public_assembly(board):
    p=board.get("practice")
    if p is None:
        return None
    return {"type":"assemble","prompt":p["prompt"],"tiles":[{"id":i,"text":v} for i,v in enumerate(p["tiles"])]}


def assembly_result(board,submission):
    """Return (status, phrase) from the actual submitted tile IDs.

    No fuzzy matching, LLM or course progression. Reject partial/duplicate
    IDs and fabricated tokens before considering the order.
    """
    p=board.get("practice")
    if not p or not isinstance(submission,str) or len(submission)>256:
        return "invalid",""
    try:
        ids=json.loads(submission)
    except (ValueError,TypeError,RecursionError):
        return "invalid",""
    if (not isinstance(ids,list) or any(type(i) is not int for i in ids)
            or sorted(ids)!=list(range(len(p["tiles"])))):
        return "invalid",""
    # Identically written repeated tokens are interchangeable.
    values=lambda order:[p["tiles"][i] for i in order]
    actual=values(ids)
    return ("correct" if actual==values(p["answer"]) else "retry")," ".join(actual)
