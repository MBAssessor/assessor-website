export const attachmentLimits=Object.freeze({maxAttachments:9,maxBytes:3000000,extensions:['.pdf','.bmp','.gif','.png','.jpg','.jpeg']});
export function attachmentBase(recordId){
 if(!Number.isSafeInteger(Number(recordId))||Number(recordId)<=0)throw new Error('Pirmiausia išsaugokite deklaracijos juodraštį.');
 return `/api/record-templates/${Number(recordId)}/attachments`;
}
export function attachmentContentUrl(recordId,documentId){
 if(!Number.isSafeInteger(Number(documentId))||Number(documentId)<=0)throw new Error('Failas nerastas.');
 return `${attachmentBase(recordId)}/${Number(documentId)}/content`;
}
export function validateAttachmentFile(file){
 if(!file)throw new Error('Pasirinkite failą.');
 const name=String(file.name||''),extension=name.slice(name.lastIndexOf('.')).toLowerCase();
 if(!name||name.length>255||/[\\/:\x00-\x1f]/.test(name))throw new Error('Neteisingas failo pavadinimas.');
 if(!attachmentLimits.extensions.includes(extension))throw new Error('Galima įkelti PDF, BMP, GIF, PNG arba JPG failą.');
 if(!Number.isSafeInteger(file.size)||file.size<=0)throw new Error('Failas tuščias.');
 if(file.size>attachmentLimits.maxBytes)throw new Error('Failas viršija 3 000 000 baitų ribą.');
 return true;
}
export function attachmentMetadata(documentType='',description=''){
 const document_type_code=String(documentType).trim(),text=String(description).trim();
 if(!/^[A-Za-z0-9._-]{0,20}$/.test(document_type_code))throw new Error('Neteisingas dokumento tipo kodas.');
 if(text.length>2000||/[\x00-\x08\x0b\x0c\x0e-\x1f]/.test(text))throw new Error('Aprašymas turi būti iki 2000 ženklų, be valdymo simbolių.');
 return {document_type_code,description:text};
}
export async function attachmentRequest(url,{method='GET',body}={}){
 const multipart=typeof FormData!=='undefined'&&body instanceof FormData;
 const response=await fetch(url,{method,credentials:'include',headers:multipart?{}:{'Content-Type':'application/json'},body:body===undefined?undefined:multipart?body:JSON.stringify(body)});
 const data=await response.json().catch(()=>null);
 if(!response.ok){const detail=data?.detail;throw new Error(typeof detail==='string'?detail:`Failų operacija nepavyko (${response.status}).`)}
 return data;
}
