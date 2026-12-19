"""Reject decoder control tokens; agreement is not calibrated confidence."""
import re
import unicodedata

def valid_transcript(text):
    return (isinstance(text,str) and 0<len(text.strip())<=2000
            and any(c.isalnum() for c in text)
            and not re.search(r'<[^<>]*>|�|\x00',text))

def normalized(text):
    return re.sub(r"[^\w']+",' ',unicodedata.normalize('NFKC',text).casefold().replace('’',"'").replace('ё','е')).strip()

def agree(a,b):
    return valid_transcript(a) and valid_transcript(b) and normalized(a)==normalized(b)
