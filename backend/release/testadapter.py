"""Declared synthetic infrastructure fixtures. Never a production fallback."""
import json
class ChatFixture:
    synthetic=True
    async def complete(self,messages,allow_tools):
        if allow_tools and messages[-1]['role']!='tool':
            return {'role':'assistant','tool_calls':[{'id':'fixture-health','type':'function','function':{'name':'get_today_health','arguments':'{}'}}]},{'prompt_tokens':10,'completion_tokens':10,'total_tokens':20}
        return {'role':'assistant','content':'合成基础设施测试：已查询实际记录，未知不补零。'}, {'prompt_tokens':10,'completion_tokens':10,'total_tokens':20}
    async def close(self):pass
class PlannerFixture:
    synthetic=True
    def generate(self,ctx,correction=None):
        from backend.planning.structured import request_data
        from backend.planning.rich import RichOutput
        data=request_data(ctx,correction);choices=[];habits=['balanced_plate','fruit_variety','whole_grain','protein_variety']
        for s in data['slots']:
            role=s['role'].rstrip('12');options=[(k,v) for k,v in data['catalog'].items() if role in v['roles'] and v['review_status']=='source_note_checked']
            if role=='habit':k=habits[(s['day']-1)%4];e=data['catalog'][k]
            else:k,e=options[0]
            choices.append(dict(slot_id=s['slot_id'],catalog_id=k,action_type=e['action_type'],evidence_ids=e['evidence_ids_allowed']))
        return RichOutput(selections=choices),{}
    def explain_review(self,data):
        return {'observations':['仅合成基础设施回复；实际统计由Python计算。'],'limitations':['未验证医学适宜性。'],'proposed_adjustments':[]},{}
