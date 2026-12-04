"""Tools added to the existing Lucky loop; confirmation/approval are not tools."""
from datetime import timedelta
from typing import Literal
from pydantic import Field
from backend.models.schemas import Schema
from backend.agent.tools import NoArguments
from backend.planning.intake import IntakeService,PlanProposal
from backend.planning.nutrition import NutritionService


class ResearchArguments(Schema):
    query: str=Field(min_length=2,max_length=300)
    source: Literal['europe_pmc','pubmed']='europe_pmc'
    obtain_open_fulltext: bool=False


MODELS=dict(get_planning_context=NoArguments,propose_plan=PlanProposal,
    get_nutrition_summary=NoArguments,get_health_insights=NoArguments,research_literature=ResearchArguments)
DESCRIPTIONS={
 'get_planning_context':'读取当前确认画像、有效偏好Memory、长期目标、周期历史和当前对话需求。创建/修改计划前先查询，不重复创建已有计划。',
 'propose_plan':'把用户健康规划需求提取为待确认提案，或补齐当前对话提案。补齐卡片仍使用create、target_plan_id=null，通过当前对话自动更新，不传intake_id作为周期ID。只填用户明确提供的信息，缺失留空。不会批准或发布。mode=amend用于同周期未来安排；next须前周期已明确关闭。',
 'get_nutrition_summary':'读取最近七日实际餐食及可计算营养小计、覆盖度。未知不是零，不诊断营养缺口。',
 'get_health_insights':'读取近7/30日活动睡眠统计、训练原因、饮食覆盖和历史周期。区分实际记录与确认偏好；未记录不等于0，不据此诊断。',
 'research_literature':'真实检索Europe PMC/PubMed索引与已有指南，返回摘要/全文获得状态、人群、不确定性。query仅使用一般研究问题，不传完整私人档案。'}
TOOLS=[dict(type='function',function=dict(name=n,description=DESCRIPTIONS[n],parameters=m.model_json_schema())) for n,m in MODELS.items()]
PROMPT='''
当前提供Lucky 2.3产品工具。用户表达规划、修改或接续任务时，先get_planning_context，再propose_plan。
get_planning_context包含最近7/30日记录覆盖、原因汇总、历史周期状态及全部相关已确认Memory；逐条记录未展开不代表没有限制，按需get_health_insights或get_nutrition_summary，未知保留未知。
只调用当前任务需要的工具；健康规划无需查询背包、旅行、金币或宠物状态。工具预算有限，优先一次查询档案与规划状态，再按需补充。
七日可用时间按周期开始日计算，不是默认周一起；需要说明周几时使用工具的Python日期映射，不能自行假定。
遇到不喜欢的具体活动，在用户明确说明后使用profile.excluded_activity_ids；喜欢的使用preferred_activity_ids。不能靠关键词自行诊断或更改医学限制。
强度和有氧结合可使用strength_endurance重点；已确认排除与设备/时间是硬边界，Memory不覆盖它们。
信息不足也可保存缺失需求提案。优先只问工具questions中的两项，不在后面追加一串问题。
合成环境标记针对个人档案、健康与执行记录；公开指南和外部索引实际获取的文献是真实来源，不能称为模拟文献。
每次只提取本轮用户明确提供的信息，不能从没有提到推断无疼痛、无过敏、成年人或空闲时间。
profile.available_minutes严格七项，training_days为周期开始日算起0到6；缺少日期或分钟就提问，不替用户选四天。
一次优先问至多两个明确问题，用户继续对话时补充同一提案；查询已有状态不重复创建。
补齐尚未生成计划的需求仍是mode=create、target_plan_id=null。intake_id只标识确认卡片，不是周期plan_id，不能作为修改/接续目标。
用户要求研究支持的具体计划时，propose_plan须保留evidence_requirement=research和research_question（仅一般研究问题）。生成工作流会先检索并记录研究，但pending论文不获得行动证据资格。不要在简短title中丢失研究需求。
提案不是确认画像。用户必须通过需求卡片确认适用范围和内容后才生成草稿；完成后返回plan_id并引导打开草稿。
没有approve/publish、金币或执行写入工具，不得声称聊天已批准或发布。
膝盖不适、疼痛或其他症状不能由一般确认消除；保留需要复核，不给疾病诊断或自选负荷处方。
饮食分析先get_nutrition_summary；文献研究问题用research_literature。全文未获取不能说读过全文。
引用必须区分本次检索的来源元数据、摘要或来源笔记，研究人群和局限；不将检索ID当作具体建议已证实。
用户明确要求系统综述、论文或最新研究时必须调用research_literature；不能以本地一般指南假装已完成在线检索。
在线结果默认pending，只能解读实际获得的摘要或授权文字；不得将结果自动升级为计划已审证据。
'''


def execute(planning,name,args,turn):
    intake=IntakeService(planning)
    if name=='get_planning_context':return intake.context(turn.get('cid'),turn.get('question',''))
    if name=='propose_plan':return intake.propose(turn.get('cid'),turn.get('question',''),args)
    if name=='get_nutrition_summary':
        end=planning.store.today()
        return NutritionService(planning).summary(end-timedelta(days=6),end)
    if name=='get_health_insights':
        from backend.planning.personalization import observations,for_agent
        with planning.store.connect() as db:
            db.execute('BEGIN');return for_agent(observations(planning,db,planning.repo.profile()))
    if name=='research_literature':return planning.evidence.research(args.query,args.source,args.obtain_open_fulltext,turn.get('hybrid'))
    raise ValueError('Unknown product tool')
