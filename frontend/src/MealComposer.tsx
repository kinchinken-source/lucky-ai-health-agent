import {useState,useRef} from 'react';
import {post} from './api';

export type ReferenceFood={id:string;name:string;description:string;source_url:string;food_group?:string;license?:string;publication_date?:string;reference_unit?:string};
type Part={food_name:string;food_id:string|null;grams:number|null;portion_text:string;food_group:string};
export type ComposedMeal={record_id:string;revision:number;date:string;meal:string;food_name:string;components:Part[];ingredients?:string;declared_allergens?:string[]};
const empty=():Part=>({food_name:'',food_id:null,grams:null,portion_text:'',food_group:'unknown'});

export default function MealComposer({foods,today,record,onSaved,onCancel}:{foods:ReferenceFood[];today:string;record?:ComposedMeal|null;onSaved:()=>Promise<void>;onCancel:()=>void}){
 // A stored component also carries read-only nutrient/source audit fields.
 // Revisions submit only the editable input contract, never echo that metadata.
 const [parts,setParts]=useState<Part[]>(record?.components.map(p=>({food_name:p.food_name,
  food_id:p.food_id,grams:p.grams,portion_text:p.portion_text,food_group:p.food_group}))??[empty()]);
 const [date,setDate]=useState(record?.date??today),[meal,setMeal]=useState(record?.meal??'lunch'),[title,setTitle]=useState(record?.food_name??'');
 const [error,setError]=useState(''),[busy,setBusy]=useState(false);const keys=useRef(new Map<string,string>());
 function change(i:number,value:Partial<Part>){setParts(old=>old.map((p,j)=>j===i?{...p,...value}:p));}
 return <section className="card" aria-label="组合餐食编辑"><h4>{record?'更正组合餐食':'记录组合餐食'}</h4>
  <p>逐项记录实际食物与克数。参照注明了生熟和加工状态；没有称重或没有合适参照的项保持 unknown。</p>
  {error&&<p role="alert">{error}</p>}
  <form onSubmit={e=>{e.preventDefault();void(async()=>{setBusy(true);setError('');try{
   const body={date,meal,food_name:title,record_id:record?.record_id??null,expected_revision:record?.revision??0,components:parts,
    ingredients:record?.ingredients??'',declared_allergens:record?.declared_allergens??[],label_complete:false};
   const signature=JSON.stringify(body);if(!keys.current.has(signature))keys.current.set(signature,crypto.randomUUID());
   await post('/planning/product/meals',{...body,idempotency_key:keys.current.get(signature)});await onSaved();
  }catch(e){setError(e instanceof Error?e.message:'组合餐食保存失败');}finally{setBusy(false);}})();}}>
   <label>组合餐食日期<input type="date" required max={today} value={date} onChange={e=>setDate(e.target.value)}/></label>
   <label>组合餐次<select value={meal} onChange={e=>setMeal(e.target.value)}>{Object.entries({breakfast:'早餐',lunch:'午餐',dinner:'晚餐',snack:'加餐'}).map(([id,name])=><option key={id} value={id}>{name}</option>)}</select></label>
   <label>这餐的名称<input required maxLength={120} value={title} onChange={e=>setTitle(e.target.value)}/></label>
   {parts.map((p,i)=>{const ref=foods.find(f=>f.id===p.food_id);return <fieldset key={i}><legend>餐食组成 {i+1}</legend>
    <label>组成食物 {i+1}<input required maxLength={120} value={p.food_name} onChange={e=>change(i,{food_name:e.target.value})}/></label>
    <label>组成食品参照 {i+1}<select value={p.food_id??''} onChange={e=>{const f=foods.find(f=>f.id===e.target.value);change(i,{food_id:f?.id??null,...(f?{food_name:f.name,food_group:f.food_group??'unknown'}:{})});}}><option value="">没有匹配参照 · unknown</option>{foods.map(f=><option key={f.id} value={f.id}>{f.name}</option>)}</select></label>
    {ref&&<p>{ref.description} · {ref.id} · 每100克 · {ref.license??'USDA来源许可'} <a href={ref.source_url} target="_blank" rel="noreferrer">查看食品来源</a></p>}
    <label>组成克数 {i+1}（未知留空）<input type="number" min={0.1} max={5000} step="any" value={p.grams??''} onChange={e=>change(i,{grams:e.target.value?Number(e.target.value):null})}/></label>
    <label>组成份量描述 {i+1}<input maxLength={100} value={p.portion_text} onChange={e=>change(i,{portion_text:e.target.value})}/></label>
    <button type="button" disabled={parts.length===1||busy} onClick={()=>setParts(old=>old.filter((_,j)=>j!==i))}>移除组成 {i+1}</button>
   </fieldset>;})}
   <button type="button" disabled={parts.length>=20||busy} onClick={()=>setParts(old=>[...old,empty()])}>添加食物组成</button>
   <button disabled={busy}>保存组合餐食</button><button type="button" disabled={busy} onClick={onCancel}>取消组合编辑</button>
  </form>
 </section>;
}
