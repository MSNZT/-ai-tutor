"""Versioned, bounded data-only teaching board. No executable model output."""
import json
import re
from copy import deepcopy

OPEN, CLOSE = '<ui>', '</ui>'
MAX_COMMAND = 4096
MAX_CARDS = 24
MAX_PER_TURN = 6
ID = re.compile(r'[a-zA-Z][a-zA-Z0-9_-]{0,39}\Z')
SCHEMAS = {
    'show_text': {'title':'s','text':'s'},
    'show_grammar': {'title':'s','rule':'s','examples':'a'},
    'show_examples': {'title':'s','examples':'a'},
    'show_vocabulary': {'title':'s','entries':'rows2'},
    'show_flashcard': {'front':'s','back':'s'},
    'show_table': {'title':'s','headers':'a','rows':'rows'},
    'show_correction': {'original':'s','corrected':'s','explanation':'s'},
    'show_comparison': {'title':'s','entries':'rows2'},
    'show_timeline': {'title':'s','past':'s','present':'s','future':'s','example':'s'},
    'show_pronunciation': {'text':'s','ipa':'s','note':'s'},
    'show_dialogue': {'title':'s','lines':'rows2'},
}
KINDS = ('choice','fill_blank','match','reorder','translation','correction','free_response','paraphrase','roleplay','vocabulary','reading')


def prompt(allow_exercises=False, adaptive=False):
    fields = '; '.join(k+'('+','.join(v)+')' for k,v in SCHEMAS.items())
    out = ('\nTeaching board protocol v1. Speak normally as plain text. When useful, BEFORE the corresponding spoken explanation, emit one compact command '
           '<ui>{"type":"show_text","id":"note1","payload":{"title":"Example","text":"I am ready."}}</ui>. '
           'If the student explicitly asks to show a table, examples, comparison or other visual material, you MUST emit the corresponding command. For a requested comparison, cover BOTH named topics and prefer show_comparison or show_table. '
           'Example table (adapt content and ID): <ui>{"type":"show_table","id":"table1","payload":{"title":"Example","headers":["Pronoun","Verb"],"rows":[["I","work"],["She","works"]]}}</ui>. '
           'Visual cards require type and payload; id is optional unless you intend to highlight that card later. Use headers, not columns. For a table with N headers, each inner row MUST have exactly N strings; close each row with ], then open the next row with [. Never put multiple rows in a single inner array. '
           'Never speak or wrap commands in Markdown. Do not reuse existing IDs for new cards; the app can assign IDs automatically. Commands: '+fields+'. '
           'Example vocabulary: <ui>{"type":"show_vocabulary","payload":{"title":"Words","entries":[["hello","привет"],["thanks","спасибо"]]}}</ui>. All fields are strings except examples/headers (arrays of strings), rows (rectangular arrays of string rows), entries/lines (arrays of two strings per row). '
           'Other commands: {"type":"highlight","payload":{"id":"note1"}} to focus an existing card; {"type":"clear_board","payload":{}}. '
           'Use at most 3 cards per reply; omit cards only if no visual was requested and none is useful. Never refer to a visual you have not emitted. Do not invent progress or pronunciation judgments. No code, URLs as actions, or answer keys.')
    if allow_exercises:
        out += (' To offer a scored exercise in this practice/check phase, emit <ui>exercise:choice</ui> (replace choice with the intended kind) '
                'at the END of your reply. If the student explicitly requests an interactive exercise in practice/check, use this command rather than a spoken-only question. If the student wants to practice the vocabulary just displayed (including a generic request for an exercise immediately after a vocabulary explanation), use <ui>exercise:words</ui> to practice the latest visible vocabulary card without affecting course progress. If the topic is unclear, ask a short question. For course exercises kind must be one of '+', '.join(KINDS)+'. The engine generates and displays the actual exercise. Say only a brief transition before the command, not a question, options, or promises to show a card. Do not generate the question or answer yourself. Never emit a command with type exercise or exercise_result; these are app events, not model commands. For exercises use only the short exercise:kind command above, not JSON.')
        if adaptive:
            out += (' For the current course lesson, prefer <ui>exercise:auto</ui> to let the adaptive engine choose the kind, including after an intro explanation. '
                    'Never request a course-scored exercise for an unrelated topic; answer such questions normally. Do not announce success or completion before app results.')
    return out


def _pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result: raise ValueError('duplicate JSON key')
        result[key] = value
    return result


def _string(value):
    if not isinstance(value,str) or not value.strip() or len(value)>800 or any((ord(c)<32 and c not in '\n\t') or 0xD800<=ord(c)<=0xDFFF for c in value):
        raise ValueError('invalid string')
    return value


def _array(value):
    if not isinstance(value,list) or not 1<=len(value)<=8: raise ValueError('invalid array')
    return [_string(v) for v in value]


def _id(value):
    if not isinstance(value,str) or not ID.fullmatch(value): raise ValueError('invalid card id')
    return value


def decode(raw):
    if len(raw)>MAX_COMMAND: raise ValueError('command too long')
    raw=raw.strip()
    # Compact control frame for exercise requests; same canonical command/validator.
    if raw.startswith('exercise:'):
        kind=raw.removeprefix('exercise:')
        if kind not in (*KINDS,'auto','words'): raise ValueError('unknown exercise kind')
        return {'type':'request_exercise','payload':{'kind':kind}}
    try: data=json.loads(raw,object_pairs_hook=_pairs)
    except (ValueError,RecursionError) as exc:
        # Only recover one extra closing brace on a complete known card or exercise request.
        try:
            if not isinstance(exc,json.JSONDecodeError) or raw[exc.pos:].strip()!='}': raise ValueError()
            candidate=json.loads(raw[:exc.pos],object_pairs_hook=_pairs)
            if not isinstance(candidate,dict) or not isinstance(candidate.get('type'),str) or candidate['type'] not in (*SCHEMAS,'request_exercise'): raise ValueError()
            data=candidate
        except (ValueError,RecursionError,TypeError):
            raise ValueError('invalid command JSON') from exc
    if not isinstance(data,dict) or not isinstance(data.get('type'),str) or not isinstance(data.get('payload'),dict): raise ValueError('invalid command envelope')
    typ,p = data['type'],data['payload']
    if typ in SCHEMAS:
        if set(data) not in ({'type','id','payload'}, {'type','payload'}): raise ValueError('invalid card fields')
        if 'id' in data: _id(data['id'])
        schema=SCHEMAS[typ]
        if set(p)!=set(schema): raise ValueError('invalid payload fields')
        # Recover only a single flattened table row when its dimensions are unambiguous.
        # Do not pad, truncate, stringify, or repair mixed/ragged rows.
        if typ == 'show_table':
            headers = _array(p['headers'])
            width = len(headers)
            rows = p['rows']
            if not 1 <= width <= 6:
                raise ValueError('table must have 1–6 headers')
            if (isinstance(rows, list) and len(rows) == 1
                    and isinstance(rows[0], list) and len(rows[0]) > width):
                flat = rows[0]
                if len(flat) % width or len(flat) // width > 8:
                    raise ValueError(f'flattened table: {len(flat)} cells for {width} columns; expected 1–8 complete rows')
                for cell in flat:
                    _string(cell)
                p['rows'] = [flat[i:i+width] for i in range(0, len(flat), width)]
        for k,t in schema.items():
            v=p[k]
            if t=='s': _string(v)
            elif t=='a': _array(v)
            else:
                if not isinstance(v,list) or not 1<=len(v)<=8: raise ValueError('invalid rows')
                width=2 if t=='rows2' else len(p['headers']) if isinstance(p['headers'],list) else 0
                if not 1<=width<=6 or any(len(_array(row))!=width for row in v): raise ValueError('invalid row width')
    else:
        if set(data)!={'type','payload'}: raise ValueError('invalid action fields')
        if typ=='highlight' and set(p)=={'id'}: _id(p['id'])
        elif typ=='clear_board' and not p: pass
        elif typ=='request_exercise' and set(p)=={'kind'} and isinstance(p['kind'],str) and p['kind'] in (*KINDS,'auto','words'): pass
        else: raise ValueError('unknown or invalid command')
    return data


class _FramedParser:
    """Keep only a partial delimiter or a bounded command; never speak its body."""
    def __init__(self):
        self.tail=''; self.inside=False; self.raw=''; self.overflow=False; self.quoted=False; self.escaped=False

    @staticmethod
    def _suffix(text, markers):
        return max((n for m in markers for n in range(1,len(m)) if text.endswith(m[:n])),default=0)

    def feed(self, chunk):
        self.tail+=chunk; out=[]
        while self.tail:
            if self.inside:
                # A delimiter inside a JSON string is literal data, not a control marker.
                i=0
                closed=False
                while i<len(self.tail):
                    ch=self.tail[i]
                    if not self.quoted and ch=='<':
                        rest=self.tail[i:]
                        if rest.startswith(CLOSE): closed=True; break
                        if CLOSE.startswith(rest): break
                    if self.quoted:
                        if self.escaped: self.escaped=False
                        elif ch=='\\': self.escaped=True
                        elif ch=='"': self.quoted=False
                    elif ch=='"': self.quoted=True
                    i+=1
                piece=self.tail[:i]; self.tail=self.tail[i:]
                if not self.overflow:
                    if len(self.raw)+len(piece)>MAX_COMMAND: self.raw=''; self.overflow=True
                    else: self.raw+=piece
                if not closed: break
                self.tail=self.tail[len(CLOSE):]; self.inside=False
                if self.overflow: out.append(('error','command too long'))
                else:
                    try: out.append(('command',decode(self.raw)))
                    except (ValueError,TypeError) as exc: out.append(('error',str(exc)))
                self.raw='';self.overflow=False;self.quoted=False;self.escaped=False
            else:
                hits=[(i,m) for m in (OPEN,CLOSE) if (i:=self.tail.find(m))>=0]
                if not hits:
                    n=len(self.tail)-self._suffix(self.tail,(OPEN,CLOSE))
                    if n: out.append(('text',self.tail[:n]));self.tail=self.tail[n:]
                    break
                i,m=min(hits)
                if i: out.append(('text',self.tail[:i]))
                self.tail=self.tail[i+len(m):]
                if m==OPEN:self.inside=True
                else:out.append(('error','stray closing delimiter'))
        return out

    def finish(self):
        # Only recover an already complete visual card missing its final tag.
        # Never execute an unterminated action or guess missing JSON content.
        out = []
        if self.inside:
            if self.overflow:
                out.append(('error', 'command too long (unterminated)'))
            elif not self.quoted and (not self.tail or CLOSE.startswith(self.tail)):
                try:
                    obj = json.loads(self.raw, object_pairs_hook=_pairs)
                    if not isinstance(obj, dict) or obj.get('type') not in SCHEMAS:
                        raise ValueError('not a visual card')
                    out.append(('command', decode(self.raw)))
                except (ValueError, TypeError, RecursionError):
                    out.append(('error', 'unfinished command or delimiter: incomplete/invalid card or unclosed action'))
            else:
                out.append(('error', 'unfinished command or delimiter: incomplete JSON string'))
        elif self.tail:
            out.append(('error', 'unfinished command or delimiter: partial tag'))
        self.__init__();return out


class StreamParser:
    """Framed protocol plus bounded recovery of an unframed exercise control line.

    Buffer only a possible control prefix at the beginning of a text line.
    Ordinary text stays streaming; JSON bodies are handled by the framed parser.
    """
    _controls = tuple('exercise:'+kind for kind in (*KINDS, 'auto', 'words'))
    _prefixes = frozenset(c[:i] for c in _controls for i in range(len(c)+1))

    def __init__(self):
        self._framed = _FramedParser()
        self._candidate = ''
        self._at_start = True
        self._fenced = False
        self._ticks = 0

    def _text(self, text):
        out=[]; plain=[]
        def flush():
            if plain:
                out.append(('text',''.join(plain))); plain.clear()
        for ch in text:
            if self._at_start:
                # Preserve literal examples inside fenced Markdown code blocks.
                if ch == '`' and not self._candidate:
                    self._ticks += 1
                    plain.append(ch)
                    if self._ticks == 3:
                        self._fenced = not self._fenced
                        self._at_start = False
                    continue
                if self._ticks:
                    self._ticks = 0
                    self._at_start = False
                if self._at_start and not self._fenced:
                    candidate = self._candidate + ch
                    if ch == '\n' and self._candidate in self._controls:
                        flush(); out.append(('command',decode(self._candidate)))
                        self._candidate = ''; self._ticks = 0
                        continue
                    if candidate in self._prefixes:
                        self._candidate = candidate
                        continue
                    plain.append(self._candidate)
                    self._candidate = ''
            plain.append(ch)
            self._at_start = ch == '\n'
            if self._at_start:
                self._ticks = 0
        flush(); return out

    def _events(self, events):
        out=[]
        for kind,item in events:
            if kind == 'text':
                out.extend(self._text(item))
            else:
                # A framed command is a separate event, not part of a bare line.
                if self._candidate:
                    out.append(('text',self._candidate)); self._candidate = ''
                    self._at_start = False
                out.append((kind,item))
        return out

    def feed(self, chunk):
        return self._events(self._framed.feed(chunk))

    def finish(self):
        out = self._events(self._framed.finish())
        if self._candidate:
            if self._candidate in self._controls and not self._fenced:
                out.append(('command',decode(self._candidate)))
            else:
                out.append(('text',self._candidate))
        self.__init__()
        return out


class Board:
    def __init__(self):
        self.cards={};self.focus=None;self.seq=0;self._next_card=0

    def apply(self, command):
        # Always validate even when called outside the stream parser.
        command=decode(json.dumps(command,ensure_ascii=False));t=command['type'];p=command['payload']
        if t in SCHEMAS:
            if len(self.cards)>=MAX_CARDS: raise ValueError('board full; clear board first')
            cid=command.get('id')
            if cid is None or cid in self.cards:
                while True:
                    self._next_card += 1
                    cid=f'card_{self._next_card}'
                    if cid not in self.cards: break
            command['id']=cid
            self.cards[cid]=deepcopy(command)
        elif t=='highlight':
            if p['id'] not in self.cards: raise ValueError('unknown card id')
            self.focus=p['id']
        elif t=='clear_board': self.cards.clear();self.focus=None
        else: raise ValueError('not a visual command')
        return command

    def snapshot(self): return {'cards':deepcopy(list(self.cards.values())), 'highlight':self.focus}

    def event(self,typ,payload,conversation_id,offset=None):
        self.seq+=1
        return {'version':1,'seq':self.seq,'conversation_id':conversation_id,'type':typ,'payload':deepcopy(payload),'audio_offset_s':offset}

    def context(self):
        return 'Current board cards (ID and type): '+(', '.join(f'{cid} ({card["type"]})' for cid,card in self.cards.items()) or '(empty)')
