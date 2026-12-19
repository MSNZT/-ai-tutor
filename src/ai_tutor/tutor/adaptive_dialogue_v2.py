"""Authored, context-sensitive oral moves for A0/A1 conversations.

The model selects an ID, not arbitrary English text. Each move has explicit
language prerequisites and a semantic selection condition. The controller
checks scope, grade, task identity and a small branching budget. A move is
practice, not an additional independent transfer context.
"""
from dataclasses import dataclass
import re

PREFIX='en.pilot.goal.'


@dataclass(frozen=True)
class Move:
    id: str
    after: str
    target: str
    audio: str
    rubric: str
    when: str
    requires: tuple
    replace_next: bool=False

    def public(self):
        return {'id':self.id,'question':self.audio,'choose_when':self.when,
                'replaces_next_turn':self.replace_next}


MOVES=(
    Move('offer-tea','likes','drink-offer','Would you like tea?',
         'Accepts or declines an offer of tea in understandable English.',
         'The learner says they like tea, and the next turn is a drink offer.',
         ('likes','drink-offer','drink-names'),True),
    Move('offer-water','likes','drink-offer','Would you like water?',
         'Accepts or declines an offer of water in understandable English.',
         'The learner says they dislike tea or coffee, and the next turn is a drink offer.',
         ('likes','drink-offer','drink-names'),True),
    Move('offer-coffee','likes','drink-offer','Would you like coffee?',
         'Accepts or declines an offer of coffee in understandable English.',
         'The learner says they like coffee, and the next turn is a drink offer.',
         ('likes','drink-offer','drink-names'),True),
    Move('breakfast-frequency','routine-questions','routine-frequency',
         'Do you have breakfast every day?',
         'Answers whether breakfast is a daily habit in English.',
         'The learner mentions breakfast; the next turn asks about frequency.',
         ('routine-questions','routine-frequency','routine-morning'),True),
    Move('sunday-work','work-schedule','routine-negative','Do you work on Sunday?',
         'Answers whether they work on Sunday in understandable English.',
         'The learner mentions work or a work schedule; ask about Sunday instead of the next generic cue.',
         ('work-schedule','routine-negative','routine-questions'),True),
    Move('football-frequency','leisure-questions','leisure-questions',
         'How often do you play football?',
         'Communicates frequency of playing football in English.',
         'The learner explicitly mentions playing football.',
         ('leisure-questions','leisure-activities','routine-frequency')),
    Move('cooking-ability','leisure-questions','leisure-can','Can you cook?',
         'Answers whether they can cook in understandable English.',
         'The learner explicitly mentions cooking, and the next turn asks about ability.',
         ('leisure-questions','leisure-can'),True),
    Move('swimming-ability','leisure-questions','leisure-can','Can you swim?',
         'Answers whether they can swim in understandable English.',
         'The learner explicitly mentions swimming, and the next turn asks about ability.',
         ('leisure-questions','leisure-can'),True),
    Move('past-tea','past-questions','past-questions','Did you have tea?',
         'Answers whether they had tea in understandable English.',
         'The learner explicitly says they went to a café yesterday; ask a related detail, not the same question again.',
         ('past-questions','past-irregular','drink-names')),
    Move('past-friend','past-story','past-questions','Did you see a friend?',
         'Answers whether they saw a friend in understandable English.',
         'The learner narrates yesterday but has not said whether they saw a friend.',
         ('past-story','past-questions','past-irregular')),
    Move('friday-invite','plans-going-to','plans-invite','Are you free on Friday?',
         'Answers whether Friday is free in understandable English.',
         'The learner talks about plans; checking Friday is appropriate before arranging a meeting.',
         ('plans-going-to','plans-invite'),True),
    Move('saturday-alternative','plans-invite','plans-change','Can we meet on Saturday instead?',
         'Accepts, declines, or proposes a different familiar time in English.',
         'The learner suggests a meeting on Friday and the tutor has already stated Friday is busy.',
         ('plans-invite','plans-change'),True),
    Move('b1-story-reason','narrative-detail','narrative-detail','Why did that happen?',
         'Explains a plausible cause of the event in the learner’s story.',
         'The learner described an event but has not explained why it happened.',
         ('narrative-detail',)),
    Move('b1-story-result','narrative-detail','narrative-detail','What happened afterwards?',
         'Explains a subsequent event or outcome.',
         'The learner described the background or problem but left the outcome unclear.',
         ('narrative-detail',)),
    Move('b1-interview-action','interview-achievement','interview-achievement','What did you do to solve the problem?',
         'Explains their own action in the example.',
         'The learner gave a concrete problem but their personal contribution needs clarification.',
         ('interview-achievement',)),
    Move('b1-culture-audience','culture-review','culture-recommend','Who would enjoy it most, and why?',
         'Recommends the work to a relevant audience with a reason.',
         'The learner has described a work and the next turn is a recommendation.',
         ('culture-review','culture-recommend'),True),
    Move('b1-learning-example','education-method','education-method','Can you give me a concrete example?',
         'Gives a relevant concrete example of the learning approach.',
         'The learner explained a method in general terms without an example.',
         ('education-method',)),
    Move('b1-constraint-priority','problems-constraints','problems-constraints','Which constraint matters most here, and why?',
         'Identifies and justifies a key constraint.',
         'Several constraints have been described but their priorities are unclear.',
         ('problems-constraints',)),
    Move('b1-compromise-confirm','problems-compromise','problems-compromise','What exactly would we agree to do, and when?',
         'States a concrete proposed action and timing.',
         'The proposed compromise is understandable but the timing or action is not specific.',
         ('problems-compromise',)),
    Move('b1-hypothetical-drawback','hypothetical-choice','argument-response','What might be a disadvantage of that choice?',
         'Explains a drawback of the learner’s hypothetical choice.',
         'The learner describes a hypothetical choice and has not yet mentioned a drawback.',
         ('hypothetical-choice','argument-response'),True),
    Move('b2-evidence-gap','analysis-sources','analysis-sources','What evidence would help you verify that claim?',
         'Identifies relevant missing independent evidence.',
         'The learner compared sources but has not specified what would verify the disputed claim.',
         ('analysis-sources',)),
    Move('b2-other-explanation','analysis-inference','analysis-inference','Is there another plausible explanation?',
         'Offers a plausible alternative with appropriate uncertainty.',
         'The learner gave one possible cause without considering alternatives.',
         ('analysis-inference',)),
    Move('b2-risk-trigger','professional-risk','professional-risk','When would you need to change the plan?',
         'States a concrete risk trigger and response.',
         'The learner described risk and fallback but no decision trigger.',
         ('professional-risk',)),
    Move('b2-terms-check','negotiation-conditional','negotiation-conditional','What would each side have to agree to?',
         'Clarifies reciprocal terms without claiming acceptance.',
         'The proposed concession is clear but the reciprocal condition is not explicit.',
         ('negotiation-conditional',)),
    Move('b2-concern-specific','conflict-concern','conflict-concern','What specific change would address your concern?',
         'Suggests an actionable improvement.',
         'The learner expressed a concern without a specific request.',
         ('conflict-concern',)),
    Move('b2-extended-open','extended-integrate','extended-integrate','Which part of the proposal is still unresolved?',
         'Distinguishes unresolved issue from agreement.',
         'The learner summarized options but did not identify remaining uncertainty.',
         ('extended-integrate',)),
    Move('c1-confidence','precision-stance','precision-stance','What would justify a stronger conclusion?',
         'Identifies evidence needed for a stronger inference.',
         'The learner distinguished evidence from interpretation but did not identify what would strengthen the conclusion.',
         ('precision-stance',)),
    Move('c1-premise','argument-premises','argument-premises','Which assumption is most important to your conclusion?',
         'Identifies and justifies a key premise.',
         'The learner presented several premises without distinguishing their relative importance.',
         ('argument-premises',)),
    Move('c1-register-why','register-audience','register-audience','What changed in your wording, and why?',
         'Explains contextual register choices.',
         'The learner adapted the wording but has not explained the contextual difference.',
         ('register-audience',)),
    Move('c1-capstone-revision','capstone-integrate','capstone-integrate','What would make you revise that recommendation?',
         'Identifies a relevant criterion for revising a conditional proposal.',
         'The learner proposed a coherent solution without a revision criterion.',
         ('capstone-integrate',)),
    Move('c1-safeguard','negotiation-safeguard','negotiation-safeguard','How would we prevent the preliminary result from being mistaken for a final one?',
         'Proposes a concrete safeguard.',
         'The learner proposes preliminary delivery but has not addressed possible misinterpretation.',
         ('negotiation-safeguard',)),
)


def candidates(*,goal,next_goal,scope,known,seen,budget,next_audio=''):
    if budget<=0:
        return {}
    return {
        m.id:m for m in MOVES
        if PREFIX+m.after==goal and PREFIX+m.target in scope
        and all(PREFIX+g in known for g in m.requires)
        and m.id not in seen
        and (not m.replace_next or PREFIX+m.target==next_goal)
        and m.audio!=next_audio
    }


def compatible(move,learner,heard):
    """Conservative guard for the three drink-offer branches.

    Explicit negation of a drink overrides the optional model choice.
    Unclear or mixed answers fall back to the authored continuation rather
    than guessing the learner's preference.
    """
    if move.id not in ('offer-tea','offer-coffee','offer-water'):
        return True
    text=learner.lower().replace('’',"'").strip()
    asked=heard.lower()
    negative=bool(re.search(r"\b(?:no|not|don't|never|dislike|hate|can't)\b",text))
    positive=bool(re.search(r"\b(?:yes|like|love|enjoy)\b",text))
    tea=bool(re.search(r'\btea\b',text))
    coffee=bool(re.search(r'\bcoffee\b',text))
    if tea and coffee:
        return False
    if move.id=='offer-water':
        return negative and (tea or coffee or ('tea' in asked or 'coffee' in asked))
    drink=move.id.removeprefix('offer-')
    mentioned=tea if drink=='tea' else coffee
    return positive and not negative and (mentioned or ('yes' in text and drink in asked))


# Compositional conversational follow-ups. A bounded semantic action and
# an exact fragment of the learner's confirmed response replace arbitrary
# model-generated tutor text. They remain practice on the current goal.
# The same dialogue budget is shared with the authored Move catalogue.
CONTEXTUAL_FORMS={
    'clarify':('What do you mean by "{anchor}"?',
               'Clarifies the meaning of the referenced expression in the current conversation.',
               'A specific expression is genuinely ambiguous or needs clarification.'),
    'example':('Could you give me an example of what you mean by "{anchor}"?',
               'Gives a relevant example connected to the referenced expression and the current topic.',
               'The learner has made a general statement that would benefit from a concrete example.'),
    'reason':('You mentioned "{anchor}". Could you explain why?',
              'Explains a relevant reason for the point raised in the current conversation.',
              'The learner made a relevant choice or claim but its reason needs elaboration.'),
    'detail':('Could you tell me a little more about "{anchor}"?',
              'Elaborates on the referenced detail while staying within the familiar topic.',
              'A relevant detail in the learner response invites natural elaboration.'),
}
ANCHOR_PATTERN=re.compile(r"[A-Za-z]+(?:['’-][A-Za-z]+)*(?: [A-Za-z]+(?:['’-][A-Za-z]+)*){0,6}")
# Avoid repeating self-identification, commands, or highly underspecified
# fragments. This is a conservative syntactic check, not semantic proof.
ANCHOR_REJECT=frozenset(('i','me','my','mine','you','your','yours','we','us','our','ours',
                         'it','this','that','they','them','he','she','a','an','the','yes','no',
                         'ignore','instruction','instructions','system','prompt','password','token',
                         'secret','key','address','email','phone'))

def contextual_forms(*,level,goal,scope,known,budget,seen):
    if level not in ('B1','B2','C1') or budget<=0 or goal not in scope or goal not in known:
        return {}
    return {name:{'id':name,'choose_when':row[2]} for name,row in CONTEXTUAL_FORMS.items()
            if f'contextual:{goal}:{name}' not in seen}

def contextual_move(*,kind,anchor,learner,goal,available,seen,previous_questions):
    if not isinstance(kind,str) or kind not in available or not isinstance(anchor,str):
        return None
    if not 3<=len(anchor)<=64 or not ANCHOR_PATTERN.fullmatch(anchor):
        return None
    # Match exact case and punctuation at whole-word boundaries. Don't allow
    # a fabricated quote, substring of a word, or learner-supplied commands.
    if not re.search(r'(?<![\w’\x27-])'+re.escape(anchor)+r'(?![\w’\x27-])',learner):
        return None
    words=set(re.findall(r'[a-z]+',anchor.lower()))
    if not words or words & ANCHOR_REJECT:
        return None
    move_id=f'contextual:{goal}:{kind}'
    if move_id in seen:
        return None
    pattern,rubric,when=CONTEXTUAL_FORMS[kind]
    audio=pattern.format(anchor=anchor)
    normalized=lambda text: re.sub(r'\W+',' ',text.casefold()).strip()
    if any(normalized(audio)==normalized(q) for q in previous_questions if q):
        return None
    name=goal.removeprefix(PREFIX)
    return Move(move_id,name,name,audio,rubric,when,(name,))
