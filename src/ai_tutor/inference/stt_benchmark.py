"""Text metrics only; keep comparable input across local ASR engines."""
import re
import unicodedata

def normalized(text):
    text=unicodedata.normalize('NFKC',text).casefold().replace('’',"'").replace('ё','е')
    return re.findall(r"[^\W_]+(?:'[^\W_]+)*",text)

def distance(a,b):
    row=list(range(len(b)+1))
    for i,x in enumerate(a,1):
        next_row=[i]
        for j,y in enumerate(b,1):
            next_row.append(min(next_row[-1]+1,row[j]+1,row[j-1]+(x!=y)))
        row=next_row
    return row[-1]

def metrics(reference,actual):
    a,b=normalized(reference),normalized(actual)
    chars_a=''.join(a);chars_b=''.join(b)
    return {'exact':a==b,'word_errors':distance(a,b),'reference_words':len(a),
            'char_errors':distance(chars_a,chars_b),'reference_chars':len(chars_a),
            'false_speech':not a and bool(b)}
