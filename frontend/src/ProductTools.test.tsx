import {render,screen,fireEvent,waitFor} from '@testing-library/react';
import {afterEach,test,expect,vi} from 'vitest';
import PlanIntakeCard from './PlanIntakeCard';
import ProductTools from './ProductTools';
afterEach(()=>vi.unstubAllGlobals());
test('confirmation only requests a draft, with a stable request key after a transport failure',async()=>{
 const requests:any[]=[];const onOpen=vi.fn();let calls=0;
 vi.stubGlobal('fetch',vi.fn(async(_url:string,options?:RequestInit)=>{
  if(options?.method==='POST'){requests.push(JSON.parse(String(options.body)));if(++calls===1)throw Error('offline');return {ok:true,json:async()=>({plan_id:'p1'})};}
  return {ok:true,json:async()=>({id:'i1',revision:1,status:'proposed',goal:{title:'规律活动',primary_domain:'activity'},questions:[],missing_fields_count:0})};
 }));render(<PlanIntakeCard intakeId="i1" onOpen={onOpen}/>);
 const submit=await screen.findByRole('button',{name:'确认信息并生成草稿'});expect(submit).toBeDisabled();
 fireEvent.click(screen.getByLabelText('我确认自己是成年人'));fireEvent.click(screen.getByLabelText('我确认这些信息，用于一般生活习惯支持'));fireEvent.click(submit);await screen.findByRole('alert');fireEvent.click(submit);
 await waitFor(()=>expect(onOpen).toHaveBeenCalledWith('p1'));expect(requests[0].idempotency_key).toBe(requests[1].idempotency_key);expect(requests[1]).not.toHaveProperty('approve');
});
test('unknown food and weight are recorded without invented nutrients',async()=>{
 const requests:any[]=[];
 vi.stubGlobal('fetch',vi.fn(async(url:string,options?:RequestInit)=>{
  if(options?.method==='POST'){requests.push(JSON.parse(String(options.body)));return {ok:true,json:async()=>({})};}
  const body=url.endsWith('/healthcheck')?{today:'2026-11-10'}:url.endsWith('/nutrition-summary')?{recorded_entries:0,recorded_days:0,unrecorded_days:7,nutrients:{energy_kcal:{known_subtotal:null,unknown_entries:0}},food_group_entry_counts:{},note:'未知不是0'}:[];
  return {ok:true,json:async()=>body};
 }));render(<ProductTools/>);fireEvent.click(screen.getByRole('button',{name:'饮食记录与趋势'}));await screen.findByText('unknown；未知条目 0');fireEvent.change(screen.getByLabelText('食物名称'),{target:{value:'合成家常菜'}});fireEvent.click(screen.getByRole('button',{name:'保存实际餐食'}));await waitFor(()=>expect(requests).toHaveLength(1));expect(requests[0].grams).toBeNull();expect(requests[0].food_id).toBeNull();
});
