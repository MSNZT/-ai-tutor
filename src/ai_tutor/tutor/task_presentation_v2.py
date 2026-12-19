"""Presentation-only contract; does not change authored stimuli or grading."""
import re
from dataclasses import dataclass,asdict

@dataclass(frozen=True)
class Presentation:
    activity: str
    response_language: str
    response_mode: str
    instruction: str
    spoken_instruction: str

    def public(self):
        return asdict(self)


def presentation(task,level,*,conversation=False,checkpoint=False,marathon=False):
    if task.kind=='listening':
        activity='listening'
        language='either'
        mode='comprehension'
    elif task.kind=='speaking':
        activity='speaking'
        language='en'
        mode='dialogue' if conversation or marathon else 'production'
    else:
        activity='speaking'
        language='en'
        mode='dialogue'
    scene=task.scene.strip()
    spoken=scene
    instruction=scene
    # Keep authored constraints for number/letter tasks and formal tests.
    # Do not expose a rubric, hidden audio, answer or sample in this object.
    if not checkpoint:
        if activity=='speaking' and level in ('A0','A1') and not conversation and not marathon:
            if scene and not re.search(r'английск',scene,re.I):
                instruction=spoken=scene+' Ответь по-английски.'
        elif activity=='listening' and level in ('A0','A1') and not marathon:
            if scene and not re.search(r'русск|английск',scene,re.I):
                instruction=spoken=scene+' Можно ответить по-русски.'
    if not instruction:
        instruction='Ответь собеседнику по-английски.' if activity=='speaking' else 'Послушай реплику и передай смысл.'
    # A running conversation with a spoken question does not need another
    # audible generic instruction before every turn.
    if not checkpoint and not marathon and activity=='listening' and not task.review:
        # Keep language guidance visible, not repeatedly spoken in every prompt.
        spoken=re.sub(r'\s*(?:Можно|Можешь)\s+(?:ответить\s+)?по-русски[.!]?\s*$', '', spoken, flags=re.I).strip()
    return Presentation(activity,language,mode,instruction,spoken)


def feedback_for_display(reply,previous):
    """Suppress only exact repeated empty praise; never discard a correction."""
    simple=lambda text: re.sub(r'[.!?]+$','',text.strip().casefold()).strip()
    stock={'отлично','верно','правильно','хорошо','молодец','great','correct','well done','nice','good'}
    current=simple(reply)
    return '' if current in stock and current==simple(previous) else reply
