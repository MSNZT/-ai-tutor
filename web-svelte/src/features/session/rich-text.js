// Display only. Never feed these blocks back into TTS, history, grading or
// learner input. No HTML or Markdown execution, and no inferred examples.

/** @typedef {{kind:'paragraph',text:string}|{kind:'list',items:string[],start:number|null}|{kind:'table',headers:string[],rows:string[][],languages:('en'|'ru'|undefined)[]}} TextBlock */
/** @typedef {'tutor'|'instruction'|'study'|'literal'} TextMode */

const cyrillic=/\p{Script=Cyrillic}/u;
const latin=/\p{Script=Latin}/u;
const english=value=>latin.test(value)&&!cyrillic.test(value);
const russian=value=>cyrillic.test(value)&&!latin.test(value);

// Semicolons in narration commonly separate examples or instructions.
// Keep punctuation inside quoted text and brackets (including contractions).
export function separateClauses(value){
  const closing={'«':'»','“':'”','„':'“','"':'"','(' : ')','[':']'};
  const stack=[];
  let result='';
  for(let i=0;i<value.length;i++){
    const char=value[i];
    // Single quotes may enclose a literal example, but apostrophes in
    // contractions and possessives must not open or close a quote.
    if(char==="'"){
      const prev=value[i-1]||'',next=value[i+1]||'';
      const word=/[\p{L}\p{N}]/u;
      if(stack.at(-1)==="'"&&!word.test(next))stack.pop();
      else if(!stack.length&&!word.test(prev)&&word.test(next))stack.push("'");
      result+=char;continue
    }
    if(stack.at(-1)===char)stack.pop();
    else if(Object.hasOwn(closing,char)&&(!stack.length||!['»','”','“','"',"'"].includes(stack.at(-1))))stack.push(closing[char]);
    if(char===';'&&!stack.length)result+='\n';
    else result+=char;
  }
  return result.split('\n').map(line=>line.trim()).join('\n');
}

const bullet=/^([-•*]|\d{1,3}[.)])\s+(.+)$/u;
const label=/^[\p{L}\p{N}][\p{L}\p{N} .’'-]{0,35}$/u;
function pair(line){
  // Do not interpret bullets as part of the example or split arbitrary prose
  // on hyphens, apostrophes, or multiple ambiguous delimiters.
  const body=line.replace(/^[-•]\s+/u,'');
  if(/^\d{1,3}[.)]\s/u.test(body))return null;
  const parts=body.split(/\s+(—|–|→)\s+|(:)\s+/u);
  // Capturing alternatives give [left, dash/arrow, colon, right].
  if(parts.length!==4)return null;
  const [a,arrow,colon,b]=parts;
  const left=a.trim(),right=b.trim(),separator=arrow||colon;
  if(!left||!right||left.length>100||right.length>140)return null;
  if(separator===':'&&!label.test(left))return null;
  if(separator!=='→'&&separator!==':'&&
     !(english(left)&&russian(right))&&!(russian(left)&&english(right))&&
     !(label.test(left)&&!cyrillic.test(left)&&right.length<=45&&!/[.!?]$/.test(right)))return null;
  return {separator, row:[left,right]};
}

/** @param {{separator:string,row:string[]}[]} pairs @returns {Extract<TextBlock,{kind:'table'}>|null} */
function tableFor(pairs){
  if(pairs.length<2)return null;
  const rows=pairs.map(item=>item.row);
  const bilingual=rows.every(([a,b])=>english(a)&&russian(b));
  const reversed=rows.every(([a,b])=>russian(a)&&english(b));
  if(bilingual||reversed)return {kind:'table',headers:bilingual?['Английский','Русский']:['Русский','Английский'],rows,languages:bilingual?['en','ru']:['ru','en']};
  const fields=pairs[0].separator===':'&&rows.every(([a])=>label.test(a));
  // Neutral headers only for explicit field/value records; other pair sets
  // remain headerless rather than assigning a pedagogical meaning.
  return {kind:'table',headers:fields?['Поле','Значение']:[],rows,languages:[undefined,undefined]};
}

/** @param {string} value @param {TextMode} [mode] @returns {TextBlock[]} */
export function richText(value,mode='tutor'){
  if(!value||!value.trim())return [];
  if(mode==='literal')return [{kind:'paragraph',text:value}];
  const lines=separateClauses(value.replace(/\r\n?/g,'\n')).split('\n');
  /** @type {TextBlock[]} */
  const blocks=[];
  let plain=[];
  const flush=()=>{if(plain.length){blocks.push({kind:'paragraph',text:plain.join('\n')});plain=[]}};
  for(let i=0;i<lines.length;){
    const line=lines[i];
    if(!line){flush();i++;continue}
    const first=pair(line);
    if(first){
      const pairs=[first];
      let end=i+1;
      while(end<lines.length){
        const next=pair(lines[end]);
        if(!next||next.separator!==first.separator)break;
        pairs.push(next);end++;
      }
      const table=tableFor(pairs);
      // Instructions must stay instructions; only tutor explanations and
      // explicitly public study material may become correspondence tables.
      if(table&&mode!=='instruction'){flush();blocks.push(table);i=end;continue}
    }
    const match=line.match(bullet);
    if(match){
      const ordered=/^\d/.test(match[1]),start=ordered?parseInt(match[1],10):null;
      const items=[match[2]];
      let end=i+1;
      while(end<lines.length){
        const next=lines[end].match(bullet);
        if(!next||ordered!==/^\d/.test(next[1])||
          (ordered&&parseInt(next[1],10)!==start+items.length))break;
        items.push(next[2]);end++;
      }
      if(items.length>1){flush();blocks.push({kind:'list',items,start});i=end;continue}
    }
    plain.push(line);i++;
  }
  flush();
  return blocks;
}
