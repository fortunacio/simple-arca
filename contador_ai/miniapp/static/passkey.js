// Página independiente: sin SDK, sesión de Telegram, cookies ni almacenamiento local.
;(() => {
  'use strict'
  const token=location.hash.slice(1)
  history.replaceState(null,'',location.pathname)
  const title=document.querySelector('#title'), message=document.querySelector('#message')
  const button=document.querySelector('button'), summary=document.querySelector('#summary')
  const hint=document.querySelector('#hint')
  const encode=buffer=>btoa(String.fromCharCode(...new Uint8Array(buffer)))
    .replaceAll('+','-').replaceAll('/','_').replace(/=+$/,'')
  const decode=s=>Uint8Array.from(atob(s.replaceAll('-','+').replaceAll('_','/')),c=>c.charCodeAt(0))

  async function request(action,credential){
    const response=await fetch('/passkey',{method:'POST',cache:'no-store',credentials:'omit',
      headers:{'Content-Type':'application/json'},body:JSON.stringify({action,token,credential})})
    if(!response.ok)throw Error()
    return response.json()
  }
  function end(heading,text){
    title.textContent=heading
    message.textContent=text
    button.hidden=hint.hidden=summary.parentElement.hidden=true
    summary.textContent=''
  }
  function expired(){
    end('No pude validar el enlace','Volvé a la Mini App y empezá de nuevo. Los enlaces vencen y son de un solo uso.')
  }
  function fields(credential){
    const r=credential.response
    const response={clientDataJSON:encode(r.clientDataJSON)}
    if(r.attestationObject)response.attestationObject=encode(r.attestationObject)
    else{
      response.authenticatorData=encode(r.authenticatorData)
      response.signature=encode(r.signature)
      response.userHandle=r.userHandle?encode(r.userHandle):null
    }
    return {id:credential.id,rawId:encode(credential.rawId),type:credential.type,response}
  }
  async function start(){
    if(!token)return expired()
    if(!window.isSecureContext||!window.PublicKeyCredential||!navigator.credentials){
      return end('Abrí el enlace en Safari o Chrome','Volvé a Simple ARCA e iniciá el trámite en un navegador compatible con passkeys.')
    }
    const {registration,publicKey,proofChallenge,summary:text}=await request('options')
    publicKey.challenge=decode(publicKey.challenge)
    if(registration)publicKey.user.id=decode(publicKey.user.id)
    for(const key of publicKey.allowCredentials||publicKey.excludeCredentials||[])key.id=decode(key.id)
    summary.textContent=text
    summary.parentElement.hidden=false
    title.textContent=registration?'Creá tu passkey':'Revisá la operación'
    message.textContent='Usá Face ID, tu huella o el desbloqueo del dispositivo. Simple ARCA nunca recibe tus datos biométricos.'
    button.textContent=registration?'Crear passkey':'Confirmar con passkey'
    button.hidden=false
    let created
    button.onclick=async()=>{
      button.disabled=true
      try{
        if(registration&&!created){
          created=fields(await navigator.credentials.create({publicKey}))
          title.textContent='Probá tu nueva passkey'
          message.textContent='Falta verificar que funciona antes de activarla. Elegí la passkey que acabás de crear.'
          button.textContent='Verificar y activar'
          button.disabled=false
          return
        }
        const options=registration?{
          rpId:publicKey.rp.id, challenge:decode(proofChallenge), timeout:60000,
          userVerification:'required', allowCredentials:[{id:decode(created.rawId),type:'public-key'}]
        }:publicKey
        const proof=fields(await navigator.credentials.get({publicKey:options}))
        await request('finish',registration?{...created,proof}:proof)
        end(registration?'Passkey registrada':'Autorización lista',registration?
          'Volvé a Telegram y tocá «Ya registré mi passkey».':
          'Volvé ahora a la Mini App y revisá el resultado de la operación.')
      }catch(e){
        if(e.name==='NotAllowedError'||e.name==='AbortError'){
          message.textContent='No se confirmó. Podés reintentar si el enlace sigue vigente.'
          button.disabled=false
        }else if(e.name==='InvalidStateError'){
          end('La passkey ya existe','Probá con otro dispositivo o gestor de passkeys.')
        }else if(e.name==='SecurityError'||e.name==='NotSupportedError'){
          end('Navegador incompatible','Volvé a iniciar el trámite con Safari o Chrome.')
        }else expired()
      }
    }
  }
  start().catch(expired)
})()
