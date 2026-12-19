"""Audit additional A1/A2/B1/B2/C1 teaching paths without exposing private task keys.

This is inventory and contract validation, not a learner assessment.
"""
if __package__:
    from .guided_vocabulary import load_vocabulary
    from .guided_lexical_packs import load_packs,load_all_packs
    from .guided_transfer import load_transfer
    from .guided_speaking_transfer import load_speaking
    from .guided_adaptive_speaking import load_adaptive
    from .guided_extended_listening import load_extended_listening
    from .free_talk_a1 import load_topics
else:
    from guided_vocabulary import load_vocabulary
    from guided_lexical_packs import load_packs,load_all_packs
    from guided_transfer import load_transfer
    from guided_speaking_transfer import load_speaking
    from guided_adaptive_speaking import load_adaptive
    from guided_extended_listening import load_extended_listening
    from free_talk_a1 import load_topics

def inventory(course,level="A1"):
    if level not in ("A1","A2","B1","B2","C1"):
        raise ValueError("Unsupported lexical inventory level")
    explained=load_vocabulary(course,level=level)
    core=load_packs(course,level=level)
    extra=load_packs(course,supplement=True,level=level)
    # The merged loader independently rejects duplicate sense IDs.
    load_all_packs(course,level=level)
    expected={tid for tid,t in course.targets.items()
              if t["level"]==level and t["kind"]=="lexical_unit" and t["sense_id"]==tid}
    explained_list=[i["target"] for route in explained.values() for links in route.values() for i in links]
    explained_ids=set(explained_list)
    # A1 historically repeats one explained sense in a reading lesson.
    # Its two teaching observations are intentional, not new vocabulary.
    if level in ("A2","B1","B2","C1") and len(explained_list)!=len(explained_ids):
        raise ValueError("Duplicate explicit lexical introduction")
    core_ids={i["target"] for route in core.values() for pack in route.values() for i in pack["items"]}
    extra_ids={i["target"] for route in extra.values() for pack in route.values() for i in pack["items"]}
    introduced=explained_ids|core_ids|extra_ids
    if explained_ids&(core_ids|extra_ids) or core_ids&extra_ids or introduced-expected:
        raise ValueError("Overlapping or unknown "+level+" introduction paths")
    transfer=load_transfer(course,level)
    oral=load_speaking(course,level)
    adaptive=load_adaptive(course,level)
    listening=load_extended_listening(course,level)
    listening_tasks=[t for ts in listening.values() for t in ts]
    topics=load_topics(course,level)
    return {
        "lexical_bank_senses":len(expected),
        "explicit_explanation_senses":len(explained_ids),
        "contextual_opening_senses":len(core_ids),
        "supplemental_library_senses":len(extra_ids),
        "authored_introduction_senses":len(introduced),
        "missing_introduction_sense_ids":sorted(expected-introduced),
        "opening_packs":sum(len(route) for route in core.values()),
        "library_extra_packs":sum(len(route) for route in extra.values()),
        "transfer_phases":len(transfer),
        "unseen_listening_tasks":sum(t["kind"]=="listening" for ts in transfer.values() for t in ts),
        "independent_writing_practice_tasks":sum(t["kind"]=="writing" for ts in transfer.values() for t in ts),
        "extended_reading_tasks":sum(t["kind"]=="reading" for ts in transfer.values() for t in ts),
        "extended_listening_tasks":sum(t["kind"]=="listening_open" for ts in transfer.values() for t in ts),
        "independent_oral_practice_tasks":sum(len(ts) for ts in oral.values()),
        "independent_oral_practice_turns":sum(len(t["turns"]) for ts in oral.values() for t in ts),
        "adaptive_oral_practice_tasks":sum(len(ts) for ts in adaptive.values()),
        "adaptive_oral_practice_criteria":sum(len(t["criteria"]) for ts in adaptive.values() for t in ts),
        "supplemental_listening_tasks":len(listening_tasks),
        "supplemental_listening_words":sum(len(t["audio"].split()) for t in listening_tasks),
        "supplemental_listening_criteria":sum(len(t["criteria"]) for t in listening_tasks),
        "supplemental_listening_genres":sorted({t["genre"] for t in listening_tasks}),
        "open_conversation_topics":len(topics),
        "independent_mastery_established":False,
        "audio_quality_established":False,
        "scope":"authored introduction and formative practice only; optional activities are not guaranteed exposure"
    }
