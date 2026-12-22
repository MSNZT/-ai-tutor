import test from 'node:test';
import assert from 'node:assert/strict';
import {richText,separateClauses} from '../src/features/session/rich-text.js';

test('parallel examples make a bilingual table between narration paragraphs',()=>{
  const text="Запомни формы to be:\nI am — я есть; You are — ты есть\nShe is — она есть\n\nТеперь сравни формы.";
  assert.deepEqual(richText(text),[
    {kind:'paragraph',text:'Запомни формы to be:'},
    {kind:'table',headers:['Английский','Русский'],rows:[['I am','я есть'],['You are','ты есть'],['She is','она есть']],languages:['en','ru']},
    {kind:'paragraph',text:'Теперь сравни формы.'}
  ]);
});
test('public study form records keep blank lines and exact field values',()=>{
  const blocks=richText("Name: Mia\nPhone: 083 417 2096\n\nName: Sam\nEmail: sam@example.com",'study');
  assert.equal(blocks.length,2);
  assert.deepEqual(blocks[0].rows,[['Name','Mia'],['Phone','083 417 2096']]);
  assert.deepEqual(blocks[1].rows,[['Name','Sam'],['Email','sam@example.com']]);
  assert.deepEqual(blocks[0].headers,['Поле','Значение']);
});
test('instructions remain instructions and semicolon separators become lines',()=>{
  const text='Сначала послушай; затем повтори.\nI am — я; You are — ты';
  assert.deepEqual(richText(text,'instruction'),[{kind:'paragraph',text:'Сначала послушай\nзатем повтори.\nI am — я\nYou are — ты'}]);
});
test('quotes and brackets preserve intentional punctuation; contractions are not quotes',()=>{
  assert.equal(separateClauses("Say 'I'm here; yes'; then wait."),"Say 'I'm here; yes'\nthen wait.");
  assert.equal(separateClauses("I'm here; «I am here; she is there»; (A; B); It's fine."),"I'm here\n«I am here; she is there»\n(A; B)\nIt's fine.");
});
test('assessment and learner text stay literal including punctuation and whitespace',()=>{
  const text="  Name: Ben\nPhone: 47281;\n\n'I am'\n";
  assert.deepEqual(richText(text,'literal'),[{kind:'paragraph',text}]);
});
test('normal sentences and ambiguous multi-dash examples are not assumed to be a table',()=>{
  const text='Я объясню — сначала простое правило.\nЗатем — посмотрим на пример.\n13 — thirteen / 30 — thirty';
  assert.deepEqual(richText(text),[{kind:'paragraph',text}]);
});
test('explicit bullet or sequential numbered lists retain item order and numbering',()=>{
  assert.deepEqual(richText('- Послушай\n- Повтори'),[{kind:'list',items:['Послушай','Повтори'],start:null}]);
  assert.deepEqual(richText('3. Name\n4. Country'),[{kind:'list',items:['Name','Country'],start:3}]);
  assert.deepEqual(richText('4. Name\n7. Country'),[{kind:'paragraph',text:'4. Name\n7. Country'}]);
});
test('markup is not executable or a source of examples',()=>{
  const text='<script>alert(1)</script>\n**Hello**';
  assert.deepEqual(richText(text),[{kind:'paragraph',text}]);
});
test('single expression is simple prose, not a one-row table',()=>{
  assert.deepEqual(richText('Hello — привет'),[{kind:'paragraph',text:'Hello — привет'}]);
});
