"""Private, explicitly authored runtime semantics for the 32 non-text reserves.

The data, not a model-generated question or answer, defines each variant.
The supplemental bank pins these recipes separately from the legacy text bank.
"""
import json
from hashlib import sha256

# Keys are suffixes of recovery.en.a0.<outcome>.<stage>.v1.
RECIPES={
 "listening.01.o01.initial":{"kind":"spelling","answer":"nina"},
 "listening.01.o01.delayed":{"kind":"spelling","answer":"tom"},
 "listening.01.o02.initial":{"kind":"numbers","answer":[17,50,82]},
 "listening.01.o02.delayed":{"kind":"numbers","answer":[19,70,46]},
 "listening.02.o01.initial":{"kind":"aliases","answer":["прощание","завершение встречи","закончить встречу","прощается"]},
 "listening.02.o01.delayed":{"kind":"aliases","answer":["приветствие","начало встречи","начать встречу","здоровается"]},
 "listening.02.o02.initial":{"kind":"aliases","answer":["имя","личное имя","как зовут","как его зовут","как ее зовут","как её зовут"]},
 "listening.02.o02.delayed":{"kind":"aliases","answer":["страна","страна происхождения","откуда","откуда человек","откуда он","откуда она"]},
 "listening.02.o03.initial":{"kind":"action","options":["Встать","Открыть дверь","Закрыть книгу"],"correct":1},
 "listening.02.o03.delayed":{"kind":"action","options":["Открыть окно","Поднять ручку","Сесть"],"correct":2},
 "phonology.01.o02.initial":{"kind":"contrast","choices":[["cat","kite","cake"]],"correct":["cat"]},
 "phonology.01.o02.delayed":{"kind":"contrast","choices":[["a","b","sheep","ship"]],"correct":["b","ship"]},
 "phonology.02.o01.initial":{"kind":"contrast","choices":[["teethe","teeth"],["vet","wet"],["beat","bit"]],"correct":["teeth","vet","beat"]},
 "phonology.02.o01.delayed":{"kind":"contrast","choices":[["teeth","teethe"],["vest","west"],["seat","sit"]],"correct":["teethe","west","sit"]},
 "integration.01.o02.initial":{"kind":"rubric"},
 "integration.01.o02.delayed":{"kind":"rubric"},
 "speaking.01.o01.initial":{"kind":"spoken","cues":[None]},
 "speaking.01.o01.delayed":{"kind":"spoken","cues":[None]},
 "speaking.01.o02.initial":{"kind":"spoken","cues":[None]},
 "speaking.01.o02.delayed":{"kind":"spoken","cues":[None]},
 "speaking.01.o03.initial":{"kind":"spoken","cues":["Where are you from?"],
                           "closing_profile":{"name":"Maya","country":"Italy","city":"Rome","reciprocal":"I'm from Italy."}},
 "speaking.01.o03.delayed":{"kind":"spoken","cues":["How are you?"],
                           "closing_profile":{"name":"Dan","country":"Spain","city":"Madrid","reciprocal":"I'm fine, thanks."}},
 "speaking.02.o01.initial":{"kind":"spoken","cues":["My name is Mae."],"closing":"My name is Mae."},
 "speaking.02.o01.delayed":{"kind":"spoken","cues":["Your number is forty."],"closing":"Your number is forty."},
 "speaking.02.o02.initial":{"kind":"spoken","cues":["Could you spell your name?"],"closing":"Say the letters in your name, please."},
 "speaking.02.o02.delayed":{"kind":"spoken","cues":["Please take a seat."],"closing":"Please sit down."},
 "speaking.02.o03.initial":{"kind":"spoken","cues":["Good morning!","How are you?","Where are you from?","Bye!"]},
 "speaking.02.o03.delayed":{"kind":"spoken","cues":["Hello! What's your name?","Where do you live?","Do you like coffee?","Goodbye!"]},
 "pragmatics.02.o01.initial":{"kind":"spoken","cues":["Hello!","Her name is Mina. She's from Canada."]},
 "pragmatics.02.o01.delayed":{"kind":"spoken","cues":["Hello!","I'm Omar. I'm from Spain."]},
 "integration.01.o01.initial":{"kind":"spoken","cues":["Hi, I'm Leo.","Where are you from?","@answer"],
                             "answer_profile":{"name":"Leo","country":"Canada","city":"Toronto","reciprocal":"I'm from Canada."}},
 "integration.01.o01.delayed":{"kind":"spoken","cues":["Hello, I'm Eva.","Where do you live?","@answer"],
                             "answer_profile":{"name":"Eva","country":"Italy","city":"Rome","reciprocal":"I live in Rome."}},
}


def task_id(suffix):
    return "recovery.en.a0."+suffix+".v1"


BY_TASK={task_id(k):v for k,v in RECIPES.items()}


def fingerprint():
    return sha256(json.dumps(RECIPES,ensure_ascii=False,sort_keys=True,separators=(",",":")).encode()).hexdigest()
