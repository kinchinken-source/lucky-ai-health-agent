import {describe,it,expect,vi,beforeEach} from 'vitest';
import {render,screen,fireEvent,waitFor,cleanup} from '@testing-library/react';
import MealComposer from './MealComposer';
import ProductTools from './ProductTools';
import HealthInsights from './HealthInsights';
import PlanEvidenceDetails from './PlanEvidenceDetails';
import {api,post} from './api';
vi.mock('./api',()=>({api:vi.fn(),post:vi.fn()}));
beforeEach(()=>{cleanup();vi.resetAllMocks();});

describe('V2.6 product flows',()=>{
 it('edits a stored meal without sending server-only nutrient audit fields back',async()=>{
  vi.mocked(post).mockResolvedValue({});const saved=vi.fn().mockResolvedValue(undefined);
  const part={food_name:'实际燕麦',food_id:null,grams:40,portion_text:'',food_group:'grains',nutrition:{protein_g:null},food_source:{id:'reference'},observation_kind:'user_record'};
  render(<MealComposer foods={[]} today="2026-11-14" record={{record_id:'synthetic-id',revision:1,date:'2026-11-14',meal:'lunch',food_name:'实际午餐',components:[part]}} onSaved={saved} onCancel={()=>{}}/>);
  fireEvent.change(screen.getByLabelText('组成克数 1（未知留空）'),{target:{value:'50'}});fireEvent.click(screen.getByRole('button',{name:'保存组合餐食'}));
  await waitFor(()=>expect(saved).toHaveBeenCalledOnce());
  const body=vi.mocked(post).mock.calls[0][1] as {expected_revision:number;components:unknown[]};
  expect(body.expected_revision).toBe(1);expect(body.components).toEqual([{food_name:'实际燕麦',food_id:null,grams:50,portion_text:'',food_group:'grains'}]);
 });
 it('keeps unknown composition and the same key after a lost response',async()=>{
  vi.mocked(post).mockRejectedValueOnce(new Error('连接中断')).mockResolvedValueOnce({});
  const saved=vi.fn().mockResolvedValue(undefined);
  render(<MealComposer foods={[{id:'FDC:168878',name:'熟米饭参照',description:'Rice cooked',source_url:'https://fdc.nal.usda.gov/food-details/168878/nutrients',food_group:'grains'}]} today="2026-11-14" onSaved={saved} onCancel={()=>{}}/>);
  fireEvent.change(screen.getByLabelText('这餐的名称'),{target:{value:'实际组合午餐'}});
  fireEvent.change(screen.getByLabelText('组成食品参照 1'),{target:{value:'FDC:168878'}});
  fireEvent.change(screen.getByLabelText('组成克数 1（未知留空）'),{target:{value:'100'}});
  fireEvent.click(screen.getByRole('button',{name:'添加食物组成'}));
  fireEvent.change(screen.getByLabelText('组成食物 2'),{target:{value:'未称重配菜'}});
  fireEvent.click(screen.getByRole('button',{name:'保存组合餐食'}));
  await screen.findByRole('alert');fireEvent.click(screen.getByRole('button',{name:'保存组合餐食'}));
  await waitFor(()=>expect(saved).toHaveBeenCalledOnce());
  const a=vi.mocked(post).mock.calls[0][1] as {idempotency_key:string;components:{grams:number|null}[]};
  const b=vi.mocked(post).mock.calls[1][1] as typeof a;
  expect(a.idempotency_key).toBe(b.idempotency_key);expect(a.components[0].grams).toBe(100);expect(a.components[1].grams).toBeNull();
 });
 it('waits for the server date before opening a composition form',async()=>{
  let resolveDate!:(v:{today:string})=>void;
  const delayed=new Promise<{today:string}>(r=>{resolveDate=r;});
  vi.mocked(api).mockImplementation((path:string)=>path==='/healthcheck'?delayed:Promise.resolve(path.includes('nutrition-summary')?{nutrients:{},recorded_days:0,recorded_entries:0,unrecorded_days:7,food_group_entry_counts:{},note:''}:[]) as never);
  render(<ProductTools/>);fireEvent.click(screen.getByRole('button',{name:'饮食记录与趋势'}));
  const add=screen.getByRole('button',{name:'添加组合餐食'});expect(add).toBeDisabled();
  resolveDate({today:'2026-11-14'});await waitFor(()=>expect(add).toBeEnabled());fireEvent.click(add);
  expect(screen.getByLabelText('组合餐食日期')).toHaveValue('2026-11-14');
 });
 it('shows missing days and means as observations without filling zero',async()=>{
  const metrics={steps:{mean:null,observed_days:0,missing_days:7},active_kcal:{mean:null,observed_days:0,missing_days:7},sleep_hours:{mean:null,observed_days:0,missing_days:7}};
  vi.mocked(api).mockResolvedValue({health_7d:{metrics},health_30d:{metrics,days:[]},training_records:[],training_reason_counts:{},confirmed_memories:[],nutrition_30d:{recorded_entries:0,unrecorded_days:30},previous_periods:[]});
  render(<HealthInsights/>);await screen.findAllByText(/7日：均值 unknown/);
  expect(screen.getAllByText(/均值 unknown/)).toHaveLength(6);
  expect(screen.getByText(/不能推断没有训练/)).toBeTruthy();
 });
 it('does not display a scope match as medical approval',()=>{
  render(<PlanEvidenceDetails support={{slot_id:'2026-11-14:warmup',suggestion:'一般热身习惯',source_ids:['nhs-warmup-v23'],within_curated_task_scope:true,beyond_evidence:null,human_review_status:'pending',sources:[{id:'nhs-warmup-v23',title:'NHS warmup',url:'https://www.nhs.uk/live-well/exercise/how-to-warm-up-before-exercising/',population:{min_age:18,max_age:null},source_updated_on:'2026-06-24',checked_on:'2026-11-14',supporting_scope:'热身形式',content_scope:'curated_guideline_note',scope_issues:[]}]}}/>);
  expect(screen.getByText(/个人剂量与医学适宜性：待人工审核/)).toBeTruthy();
  expect(screen.getByText(/个体适用性尚不能确定/)).toBeTruthy();
 });
});
