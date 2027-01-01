// Save decisions, never the three statements or account totals.
export default function checkpoint(value){
 if(!Array.isArray(value?.entries)||value.entries.length<1||value.entries.length>300)
   throw Error('Save between 1 and 300 decisions. For bigger batches use the review file.')
 const ids=new Set()
 const entries=value.entries.map(row=>{
   const {id,action,note,version}=row??{}
   if(typeof id!=='string'||!/^[a-z0-9][a-z0-9._-]{0,47}$/i.test(id)||ids.has(id)||
     !['Investigate','Escalated','Explained'].includes(action)||
     typeof note!=='string'||!note.trim()||note.length>240||
     typeof version!=='string'||!/^[a-f0-9]{64}$/.test(version))throw Error('Check each review and its order reference.')
   ids.add(id)
   return {id,action,note:note.trim(),version}
 })
 return {format:'LedgerPulse/1',entries}
}
