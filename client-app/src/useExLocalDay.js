import {useEffect,useState} from 'react';

// Refresh the informational 'today' choice at local midnight and after returning
// to the app. Never changes a declaration or sends a rate request.
export default function useExLocalDay(){
 const [now,setNow]=useState(()=>new Date());
 useEffect(()=>{
  let timer;
  const refresh=()=>{
   clearTimeout(timer);const value=new Date();setNow(value);
   const next=new Date(value.getFullYear(),value.getMonth(),value.getDate()+1);
   timer=setTimeout(refresh,Math.max(1000,next.getTime()-value.getTime()+100));
  };
  refresh();window.addEventListener('focus',refresh);document.addEventListener('visibilitychange',refresh);
  return()=>{clearTimeout(timer);window.removeEventListener('focus',refresh);document.removeEventListener('visibilitychange',refresh)};
 },[]);
 return now;
}
