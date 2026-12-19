"""Narrow TTS-only overrides. Not a general Russian G2P engine."""
import re
WORD=re.compile(r'[А-Яа-яЁё\u0301]+')
FORMS={'того':'тово́','этого':'э́тово','чего':'чево́','кого':'ково́',
       'самочувствие':'самочу́ствие','самочувствии':'самочу́ствии',
       'самочувствия':'самочу́ствия','самочувствием':'самочу́ствием'}

def spoken_russian(text):
    def replace(m):
        word=m.group()
        value=FORMS.get(word.replace('\u0301','').casefold())
        if value is None:
            return word
        if word.isupper():
            return value.upper()
        return value[0].upper()+value[1:] if word[0].isupper() else value
    return WORD.sub(replace,text)
