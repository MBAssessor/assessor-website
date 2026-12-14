import React,{useState} from 'react';
import {Navigate,useNavigate,useLocation} from 'react-router-dom';
import {useAuth} from './auth';
import './Login.css';
export default function Login(){
 const {me,err,setErr,login}=useAuth();
 const [email,setEmail]=useState(''),[password,setPassword]=useState(''),[busy,setBusy]=useState(false);
 const navigate=useNavigate(),location=useLocation();
 const from=location.state?.from||'/';
 async function submit(e){
  e.preventDefault();if(busy)return;setBusy(true);setErr('');
  try{await login(email,password);navigate(from,{replace:true})}
  catch(e){setErr(/Login failed \((401|403)\)/.test(e.message)?'Neteisingas el. paštas arba slaptažodis.':e.message)}
  finally{setBusy(false)}
 }
 if(me)return <Navigate to="/" replace/>;
 return <main className="login-screen" aria-label="Prisijungimas"><section className="login-box">
 <h1>Web Assessor</h1><form onSubmit={submit} className="login-card"><h2>Prisijungimas</h2>
 <label htmlFor="login-email">El. paštas</label><input id="login-email" type="email" required autoComplete="username" value={email} onChange={e=>setEmail(e.target.value)} disabled={busy}/>
 <label htmlFor="login-password">Slaptažodis</label><input id="login-password" type="password" required autoComplete="current-password" value={password} onChange={e=>setPassword(e.target.value)} disabled={busy}/>
 <button type="submit" disabled={busy}>{busy?'Jungiamasi…':'Prisijungti'}</button>
 {err&&<p role="alert" className="login-error">{err}</p>}
 </form></section></main>;
}
