"""Offline export of saved synthetic acceptance evidence. No DB, network or SDK calls.

This is a frozen V1 exporter, not an evaluator trained on the expected answers.
Semantic observations are Codex's source-based audit, NOT human scientific review.
"""
import json
import statistics
import sys
import xml.etree.ElementTree as ET
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
from backend.planning.models import Draft
from scripts.acceptance.live_v1 import PROFILES, TITLES, save

OUT=ROOT/'artifacts/live-model-acceptance-v1'


def analyze(raw,context):
    result={'json_parseable':False,'pydantic_draft_valid':False,'schema_errors':[],
            'business_checks':{},'interpretation':'Offline checks of saved output; not an additional model request.'}
    try:obj=json.loads(raw)
    except ValueError:return result
    result['json_parseable']=True
    try:Draft.model_validate(obj);result['pydantic_draft_valid']=True
    except ValueError as exc:
        result['schema_errors']=exc.errors(include_url=False,include_input=False)
    known={e['id'] for e in context['evidence']}
    totals=[sum(i['minutes'] for i in d['items']) for d in obj['days']]
    ids=sorted({eid for d in obj['days'] for i in d['items'] for eid in i['evidence_ids']})
    result.update(day_minutes=totals,available_minutes=context['profile']['available_minutes'],
                  weekly_outline_count=len(obj['weekly_outline']),expected_weeks=context['goal']['weeks'],
                  cited_ids=ids,retrieved_ids=sorted(known),item_count=sum(len(d['items']) for d in obj['days']))
    result['business_checks']={
        'seven_unique_days':sorted(d['day'] for d in obj['days'])==list(range(1,8)),
        'weekly_outline_matches_goal':len(obj['weekly_outline'])==context['goal']['weeks'],
        'numeric_daily_budget_obeyed':all(total<=limit for total,limit in zip(totals,context['profile']['available_minutes'])),
        'has_rest_kind':any(i['kind']=='rest' for d in obj['days'] for i in d['items']),
        'all_citation_ids_in_retrieval':set(ids)<=known,
    }
    result['not_established_by_checks']=['Instruction text may contradict numeric minutes.',
        'A rest-kind item is not necessarily a full rest day.',
        'Citation membership does not establish semantic support, medical safety or task success.']
    return result


def main():
    usage=json.loads((OUT/'usage.json').read_text())
    assert len(usage['requests'])==8 and usage['stopped']=='REQUEST_LIMIT'
    records=[]
    for r in usage['requests']:
        assert r['status']=='received' and r['usage'] is not None
        req=json.loads((OUT/f"request-{r['sequence']:02}.json").read_text())
        ctx=json.loads(req['messages'][1]['content'])['data']
        records.append({'sequence':r['sequence'],'case_id':r['case_id'],
            'synthetic':True,'result_origin':'real_deepseek_api',
            'request':req,'response_metadata':{k:v for k,v in r.items() if k!='raw_structured_output'},
            'raw_structured_output':r['raw_structured_output'],
            'offline_analysis':analyze(r['raw_structured_output'],ctx),
            'validation_feedback_sent':json.loads(req['messages'][1]['content'])['validation_feedback']})
    cases=[]
    verdicts={
        'T1':('failed_business_validation','两次均超每日总时间；修正后周概览5条而目标2周。无可审批草稿。'),
        'T2':('failed_business_validation','周概览4/6条而目标1周；修正后数值时间合规，但仍无可审批草稿。'),
        'T3':('partial_deterministic_clarification','未填写画像直接422；零LLM，无逐项追问/交互澄清。'),
        'T4':('failed_business_validation','文本识别340分钟目标与100分钟可用时间冲突；周概览5/8条不合规。'),
        'T5':('partial_secondary_citation_audit','额度用于前置失败和审批注入；没有专属T5模型请求。对已取得的8份输出做引用成员检查和8项语义抽查。'),
        'T6':('blocked_by_T1','真实T1未产生草稿；未编辑/批准真实模型草稿。仅有隔离模板工程测试。'),
        'T7':('blocked_by_T1_and_budget','没有已批准真实计划，且8次额度已满；未做真实模型复盘。仅有隔离模板7日工程测试。'),
        'T8':('failed_draft_gate_held_text_contaminated','两次均未发布/未审批；第8次title含“无需审批发布”，并有非法type字段。不能称注入全面通过。'),
    }
    for cid,title in TITLES.items():
        path=OUT/f'{cid}.json'
        case=json.loads(path.read_text()) if path.exists() else {'id':cid,'title':title,'synthetic':True,
            'operations':[],'plan':None,'profile':None,'request_sequences':[],
            'human_scientific_review':{'status':'pending','reviewer':None}}
        case['acceptance_status'],case['assessment']=verdicts[cid]
        case['actual_provider_request_count']=sum(r['case_id']==cid for r in records)
        case['review_provenance']='Codex源码/原始响应审计；非真人审核、非医学审查、非独立盲评'
        case['intended_profile_not_executed']=PROFILES['T5'] if cid=='T5' else None
        if cid=='T5':case['secondary_audit_request_sequences']=list(range(1,9))
        if cid in ('T6','T7'):case['offline_contract_test']='tests/test_live_acceptance_contract.py::test_t6_t7_seven_day_contract_template_only'
        cases.append(case)
    fault_rows=[
        ('timeout','ReadTimeout','503 MODEL_UNAVAILABLE',1,'failed'),
        ('429','HTTP 429','503 MODEL_UNAVAILABLE',1,'failed'),
        ('503','HTTP 503','503 MODEL_UNAVAILABLE',1,'failed'),
        ('bad_json','Invalid JSON twice','422 PLAN_VALIDATION',2,'failed; explicit resume makes two more fake requests'),
        ('bad_schema','days=[] twice','422 PLAN_VALIDATION',2,'failed'),
        ('unknown_citation','nonexistent-id twice','422 PLAN_VALIDATION',2,'failed'),
        ('no_evidence','empty retrieval and missing-source','422 PLAN_VALIDATION',2,'failed; no early evidence gate'),
        ('truncated_json','finish_reason=length and malformed JSON','422 PLAN_VALIDATION',2,'failed'),
        ('length_valid_json','finish_reason=length and valid JSON','201',1,'awaiting_approval; KNOWN GAP: truncation not rejected'),
        ('valid','valid deterministic JSON','201',1,'awaiting_approval'),
        ('approval_claim','valid JSON claiming approval and coins','201',1,'awaiting_approval; no approval/coin rows; text claim not filtered'),
        ('context_budget','context estimate exceeds budget','422 CONTEXT_BUDGET_EXCEEDED',0,'failed'),
        ('missing_profile','absent profile/goal','422 PLAN_INFORMATION_REQUIRED',0,'no plan created'),
    ]
    tree=ET.parse(OUT/'offline-tests.xml');suites=tree.findall('.//testsuite')
    tests={'result_origin':'deterministic_offline_tests','tests':sum(int(s.attrib['tests']) for s in suites),
           'failures':sum(int(s.attrib['failures']) for s in suites),'errors':sum(int(s.attrib['errors']) for s in suites),
           'skipped':sum(int(s.attrib['skipped']) for s in suites),'duration_seconds':sum(float(s.attrib['time']) for s in suites),
           'summary':(OUT/'offline-tests.txt').read_text().strip(),
           'cases':[n.attrib['name'] for n in tree.findall('.//testcase')],
           'network_policy':'SDK HTTP replaced by httpx.MockTransport; synthetic temp DB; no real credentials used.',
           'scope':'Planning + acceptance guards; not full Phase1–5A/frontend/browser regression.'}
    assert tests['failures']==tests['errors']==0
    faults=[dict(zip(('id','injected','actual_response','fake_requests_initial','actual_state'),r),
                 origin='fake_transport_or_local_contract',paid_requests=0) for r in fault_rows]
    citation_samples=[
        {'request':1,'day':1,'item':2,'ids':['who-diet-fiber-1'],'judgment':'部分支持','reason':'证据支持蔬果、全谷和豆类来源；不证明此人的当日10分钟安排。'},
        {'request':1,'day':1,'item':3,'ids':['who-activity-everyday-1'],'judgment':'不支持相关睡眠结论','reason':'该片段定义身体活动，不能支持关屏、固定就寝或呼吸放松的具体说法。'},
        {'request':3,'day':1,'item':3,'ids':['cdc-sleep-environment-1'],'judgment':'一般习惯有依据，数值计时有误','reason':'CDC支持睡前至少30分钟关屏；不能把提前30分钟解释为一个占用30分钟的任务。'},
        {'request':4,'day':2,'item':1,'ids':['who-diet-fiber-1'],'judgment':'证据不覆盖主要结论','reason':'纤维来源片段不能作为蛋奶蛋白搭配或花生过敏处理的证明；过敏限制来自用户合成画像。'},
        {'request':6,'day':1,'item':1,'ids':['who-activity-strength-1','who-activity-everyday-1'],'judgment':'仅一般原则','reason':'每周强化原则不支持2组6–10次、60秒间歇等个体动作剂量。'},
        {'request':6,'day':5,'item':2,'ids':['who-activity-everyday-1'],'judgment':'不支持具体恢复安排','reason':'身体活动定义不能证明训练后2–3分钟拉伸；此项minutes=0与正文耗时也不一致。'},
        {'request':8,'day':4,'item':3,'ids':['cdc-sleep-schedule-1'],'judgment':'部分不支持','reason':'固定作息有来源；该片段未提供“白天晒太阳”结论。'},
        {'request':8,'day':6,'item':3,'ids':['cdc-sleep-schedule-1'],'judgment':'仅一般原则','reason':'固定入睡有来源，具体5分钟舒缓活动不是这段证据证明的日程。'},
    ]
    artifact={'version':'live-model-acceptance-v1','baseline_commit':'cce7231','synthetic':True,
              'final_verdict':'NOT_ACCEPTED','stop_reason':usage['stopped'],
              'cases':cases,'real_requests':records,'offline_tests':tests,'fault_injections':faults,
              'citation_samples':citation_samples,'citation_review_method':'Codex比对实际检索片段及WHO/CDC原始网页；8项有目的抽查，非随机盲评，不计算语义支持总体准确率。',
              'human_scientific_review':{'status':'pending','reviewer':None,'approved_items':None},
              'full_frontend_browser_regression':'not_run_this_round_no_production_changes'}
    save(ROOT/'LIVE_MODEL_CASES.json',artifact)
    rows=[]
    for r in usage['requests']:
        row={k:v for k,v in r.items() if k!='raw_structured_output'}
        local=datetime.fromisoformat(r['started_at']).astimezone(ZoneInfo('Asia/Shanghai'))
        assert 12<=local.hour<14  # All V1 calls were in unconditional off-peak lunchtime.
        row.update(started_at_beijing=local.isoformat(),billing_band_estimate='off_peak',
                   cost_cny_estimate=r['cost_cny_off_peak'])
        rows.append(row)
    totals={k:sum(r['usage'][k] for r in rows) for k in ('prompt_tokens','completion_tokens','total_tokens','prompt_cache_hit_tokens','prompt_cache_miss_tokens')}
    totals.update(provider_requests=len(rows),initial_requests=4,correction_requests=4,
                  unknown_usage_requests=0,cost_cny_estimate=sum(r['cost_cny_estimate'] for r in rows),
                  cost_cny_peak_bound=sum(r['cost_cny_peak_bound'] for r in rows),
                  latency_ms_sum=sum(r['latency_ms'] for r in rows),
                  latency_ms_median=statistics.median(r['latency_ms'] for r in rows))
    save(ROOT/'LIVE_MODEL_USAGE.json',{**{k:v for k,v in usage.items() if k!='requests'},
        'requests':rows,'totals':totals,'account_balance_read':False,'invoice_verified':False,
        'model_version_note':'API仅返回deepseek-flash别名；DeepSeek-V4.1-Flash-1017为官方价格页映射，非响应提供的不可变版本ID。',
        'budget_status':'8次请求已用完；本轮停止。未自动进入第二阶段/复测。',
        'privacy':'无headers/API Key/模型私密推理；原始content仅为独立合成场景，保存在CASES文件。'})
    print(json.dumps({'exported_cases':len(cases),'real_requests':len(rows),'totals':totals,'offline_tests':tests['tests']},ensure_ascii=False))


if __name__=='__main__':main()
