"""Authored B1 dialogue scenarios; reference answers are examples, not scripts."""
import json
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
S=[]
def scenario(id,title,req,steps):
    S.append({'id':'b1_'+id,'title':title,'required':['en.b1.'+req], 'steps':[{'cue':cue,'line':line,'goal':cue,'answers':[answer], 'hint':hint,'targets':[word]} for cue,line,answer,hint,word in steps]})
scenario('interview','Собеседование','t01',[
('Расскажи, что работаешь в ИТ два года.','Could you tell me about your work experience?','I’ve been working in IT for two years.','I’ve been working…','work experience'),
('Скажи, что хорошо решаешь проблемы.','What would you say is your main strength?','I’m good at solving problems.','I’m good at…','work experience'),
('Объясни, почему подаёшь заявку: хочешь развить навыки общения.','Why did you apply for this job?','I applied for this job because I want to develop my communication skills.','I applied because…','apply for a job')])
scenario('deadline','Согласование срока','t02',[
('Объясни задержку технической проблемой.','How is the report coming along?','I’ve fallen behind because of a technical issue.','I’ve fallen behind…','fall behind'),
('Предложи новый срок — пятницу.','When do you think you can finish?','Could we move the deadline to Friday?','Could we move…','meet a deadline'),
('Пообещай прислать обновление завтра.','Friday works. Can you keep me updated?','I’ll send you an update tomorrow.','I’ll send…','meet a deadline')])
scenario('study','Обсуждение учёбы','t03',[
('Расскажи, что раньше учил списки слов.','How did you use to study English?','I used to memorise word lists.','I used to…','learn by doing'),
('Объясни, что теперь используешь слова в предложениях, так проще запоминать.','What has changed about your approach?','Now I use words in sentences because it helps me remember them.','Now I… because…','learn by doing'),
('Скажи, что замечаешь прогресс.','Is that approach working for you?','Yes, I’m making progress.','make progress','make progress')])
scenario('complaint','Претензия в отеле','t08',[
('Объясни, что в номере нет обещанного отопления.','Good evening. Is there a problem with your room?','The room was advertised with heating, but it has none.','The room was advertised…','make a complaint'),
('Попроси другой номер.','I’m sorry about that. What would help?','Could we have a different room?','Could we…','make a complaint'),
('Попроси возврат денег, если другого номера нет.','Unfortunately, all our other rooms are occupied.','In that case, could we get a refund?','In that case…','get a refund')])
scenario('team','Совместное решение','t14',[
('Предложи два дня встречи.','We need to choose a day for our team meeting. Any ideas?','We could meet on Tuesday or Thursday.','We could…','come up with'),
('Скажи, что четверг тебе тоже подходит.','Thursday is better for me.','Thursday works for me too.','works for me','reach an agreement'),
('Уточни, всем ли подходит четверг.','Great. Shall we confirm the day?','Does Thursday work for everyone?','Does … work for everyone?','reach an agreement')])
scenario('smalltalk','Неформальная беседа','t15',[
('Прояви интерес и спроси, как прошло собеседование.','I had a job interview yesterday.','Oh, really? How did it go?','How did…','How did it go?'),
('Поздравь собеседника с новой работой.','It went really well. They offered me the job!','That’s great! Congratulations!','Congratulations!','How did it go?'),
('Смени тему: спроси, когда он начинает.','Thanks! I’m really excited.','By the way, when do you start?','By the way…','by the way')])
if __name__=='__main__':
    (ROOT/'resources/pedagogy/en_b1_dialogues_v1.json').write_text(json.dumps({'version':1,'language':'en','scenarios':S},ensure_ascii=False,indent=2)+'\n')
