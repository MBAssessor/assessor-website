// Non-mutating blank projection. Native Mode1 tries original, words, then
// characters. Unlike native import clipping, the canonical text stays intact.
export function exMarksLines(text,second='',{measureText,widths=[363,428]}={}){
 if(typeof text!=='string'||typeof second!=='string')throw new Error('Ženklų tekstas turi būti tekstinė reikšmė.');
 const original={lines:[text,second],fullText:text,overflow:false,legacy:Boolean(second),projected:false};
 // A saved second line is independent legacy data, never replace it with a
 // computed continuation. Unsupported controls also retain the original view.
 if(second||/[\r\n\t\u0000-\u001f\u007f]/.test(text))return original;
 if(typeof measureText!=='function'||widths.length!==2||widths.some(w=>!Number.isFinite(w)||w<=0))return original;
 const fits=(value,line)=>{const n=measureText(value,line);if(!Number.isFinite(n)||n<0)throw new Error('Nepavyko išmatuoti ženklų teksto.');return n<=widths[line]};
 if(fits(text,0))return original;
 const split=parts=>{
  let at=0;const lines=[];
  for(let line=0;line<2;line++){
   let value='';while(at<parts.length&&fits(value+parts[at],line))value+=parts[at++];
   lines.push(value);
  }
  return {lines,overflow:at<parts.length};
 };
 const words=split(text.split(/([^\p{L}\p{Mn}\p{Nd}\p{Pc}]+)/u));
 // Preserve surrogate pairs in the browser, including at the line boundary.
 const result=words.overflow?split(Array.from(text)):words;
 return {...original,...result,projected:true};
}
