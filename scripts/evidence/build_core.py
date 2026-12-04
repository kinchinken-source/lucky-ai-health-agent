"""Offline deterministic source-note build. Never imports a DB or fetches papers.

Metadata comes from saved primary-index lookups. Notes are authored paraphrases,
not redistributed article full text or independent clinical reviews.
"""
from pathlib import Path
import copy,hashlib,json,sys
ROOT=Path(__file__).resolve().parents[2]
DATE='2026-11-17'
LIMITS=['来源范围核对不等于独立医学审核。','一般原则不证明个人负荷、剂量或临床适宜性。']


def section(sid,locator,text,topics,**extra):
    return dict(id=sid,locator=locator,text=text,support_topics=topics,**extra)


def document(sid,title,url,topic,updated,sections,**extra):
    return dict(id=sid,title=title,url=url,topic=topic,published=updated,source_updated_on=updated,
        organization='NHS' if 'nhs.uk' in url else 'World Health Organization',
        reviewed_on=DATE,population=dict(min_age=18,max_age=None,label='仅一般成人范围；不是临床处方',verified=False),
        content_scope='curated_guideline_note',review_status='source_note',source_check='primary_page_scope_checked',
        human_health_review='pending',full_text_obtained=False,full_text_read=False,planning_eligible=True,
        license='Authored Chinese paraphrase; linked source retains its copyright',limitations=LIMITS,sections=sections,**extra)


def build():
    docs=copy.deepcopy(json.loads((ROOT/'knowledge/v1/documents.json').read_text()))
    tags={'variety':['diet_diversity'],'produce':['diet_diversity'],'fiber':['fiber','whole_grains'],
        'sugar':['sugars'],'salt':['sodium'],'everyday':['aerobic'],'aerobic':['aerobic'],
        'strength':['strength'],'older':['strength'],'duration':['sleep'],'schedule':['sleep'],
        'environment':['sleep'],'stimulants':['sleep'],'quality':['sleep']}
    for d in docs:
        d.update(content_scope='curated_guideline_note',review_status='source_note',human_health_review='pending',
            planning_eligible=True,full_text_obtained=False,full_text_read=False,source_updated_on=d['published'],
            source_check='legacy_source_note_retained',license='Authored Chinese paraphrase; source copyright retained',limitations=LIMITS,
            population=dict(min_age=18,max_age=None,label='一般成人；适用年龄细节见片段',verified=False))
        for sec in d['sections']:
            sec['support_topics']=tags[sec['id']]
            if d['id']=='who-activity' and sec['id']=='older':sec['population']=dict(min_age=65,max_age=None,label='65岁及以上',verified=False)
            if d['id']=='cdc-sleep' and sec['id']=='duration':sec['population']=dict(min_age=18,max_age=None,label='不同成人年龄段的睡眠参考，不能混用',verified=False)
    diet=next(d for d in docs if d['id']=='who-diet')
    diet['sections'] += [
        section('fat-quality','Fats','脂肪的种类也影响饮食质量。WHO介绍以不饱和脂肪替代饱和脂肪和反式脂肪的一般原则；这不等于给个人设置热量或脂肪克数处方。',['diet_diversity']),
        section('protein-sources','Protein / Foods','一般饮食可组合动物与植物蛋白来源。食物选择仍应服从过敏、偏好和可获得性；来源原则不能证明个人需要蛋白粉或精确补充剂量。',['protein','diet_diversity'])]
    legacy=json.loads((ROOT/'knowledge/v23/guidelines.json').read_text())
    extra_sections={
        'cdc-adult-activity-v23':[
            section('intensity','How do you know if you are doing moderate activity','CDC用说话测试解释活动强度：中等强度时通常能说话但不能唱歌。相同动作对不同人的相对强度可能不同，不能仅按动作名称推断个人负荷。',['aerobic']),
            section('major-groups','Muscle strengthening','肌肉强化应关注主要肌群，形式可包括器械、弹力带或自重。指南列出的组次不是当前用户已获适宜性确认的处方。',['strength'])],
        'nhs-strength-v23':[
            section('chair','Chair preparation / Sit-to-stand','NHS居家力量示例强调稳固、不带轮且不易滑动的椅子。坐站是示例之一；这不是针对膝痛或术后人群的治疗方案。',['strength']),
            section('wall','Wall press-up','靠墙推起可作为一般力量动作示例，动作缓慢受控。不能据网页示例推定个人可以完成指定负荷。',['strength']),
            section('curl','Biceps curls','NHS轻重量弯举示例可站立或坐位进行。器材与姿势需要用户确认，示例不支持任意加重或用完成率自动进阶。',['strength'])],
        'nhs-warmup-v23':[section('safety','Exercise video safety information','NHS提示运动不用于治疗特定疼痛；有症状、受伤或不确定适宜性时先咨询专业人员，出现疼痛或不适立即停止。',['warmup'])],
        'nhs-cooldown-v23':[section('calf','Calf stretch / Modifications','小腿伸展可利用墙面或稳固椅子支撑。伤病、医学情况或孕期可能需要调整；不能根据一般伸展网页给出个人康复结论。',['cooldown'])]}
    dates={'cdc-adult-activity-v23':'2023-12-06','nhs-strength-v23':'2024-02-28','nhs-warmup-v23':'2026-06-24','nhs-cooldown-v23':'2026-03-16'}
    for old in legacy:
        topics={'cdc-adult-activity-v23':['strength','aerobic'],'nhs-strength-v23':['strength'],
            'nhs-warmup-v23':['warmup'],'nhs-cooldown-v23':['cooldown']}[old['id']]
        sec=section('principle',old['section'],old['text'],topics,chunk_id=old['id'])
        d=document(old['id'],old['title'],old['url'],old['topic'],dates[old['id']],[sec]+extra_sections[old['id']])
        # Keep the original note's population/content digest for catalog compatibility.
        d['population']=old['population'];d['organization']=old['organization'];docs.append(d)
    docs += [
        document('who-pa-current','Physical activity', 'https://www.who.int/news-room/fact-sheets/detail/physical-activity','activity','2026-11-04',[
            section('sedentary','Benefits / sedentary behaviour','WHO区分身体活动与清醒时的低能量久坐行为；减少久坐和增加活动是一般方向，不能由此规定每个人的固定起身间隔。',['aerobic']),
            section('start-small','How much physical activity is recommended','任何量的身体活动都可计入，初始安排可以逐步建立；这不是把低于一般周参考量的计划自动宣称已经达标。',['aerobic'])]),
        document('who-carbohydrate-2023','Carbohydrate intake for adults and children: WHO guideline','https://www.who.int/publications/i/item/9789240073593','nutrition','2023-07-17',[
            section('quality','Overview','WHO碳水化合物指南关注质量，包括来源、糖与膳食纤维，而非仅凭碳水总克数评价整餐。这里只核对官方概述，未声称读完100页指南。',['fiber','whole_grains']),
            section('sources','Overview / preferred food sources','碳水指南提供优先食物来源、蔬果和纤维的公共卫生建议。个人食物克数和成分未知时仍应显示unknown，不能从漏记推断缺乏。',['whole_grains','fiber'])]),
        document('nhs-eating-tips','8 tips for healthy eating','https://www.nhs.uk/live-well/eat-well/how-to-eat-a-balanced-diet/eight-tips-for-healthy-eating/','nutrition','2022-11-22',[
            section('wholegrain','Base meals on higher fibre starchy carbohydrates','NHS介绍选择全谷或高纤维淀粉类食物，例如糙米和全麦制品；选择仍须核对个体过敏和限制。',['whole_grains','fiber']),
            section('variety','Introduction / Eat fruit and vegetables','食物种类应多样，不能把反复推荐同一种蔬菜包装成完整均衡饮食。建议应转成可编辑的实际习惯任务。',['diet_diversity']),
            section('hydration','Do not get thirsty','饮水和其他非酒精饮料也是饮食记录的一部分。炎热天气或运动时需求可能变化；不能据这条一般提示给个人固定饮水处方。',['hydration']),
            section('labels','Cut down on saturated fat and sugar / Food labels','食品标签可帮助比较糖等成分。只有用户提供标签、具体食品与重量时才计算有依据的营养小计；信息缺失不补零。',['sugars'])],planning_eligible_override=False)
    ]
    last=docs[-1];last.pop('planning_eligible_override');last['planning_eligible']=False
    last['limitations']=LIMITS+['页面标注下次审阅2025-11-22，已过期；2026-11-17仍可获取，不等于已更新。']
    notes={
        '28698222':('nutrition',['protein','hypertrophy','strength'],'摘要报告健康成年人抗阻训练结合蛋白补充的研究，效果受年龄与经验等影响。不能把群体结果直接变成个人蛋白粉或精确摄入处方。'),
        '34757594':('activity',['concurrent_training','hypertrophy','strength','aerobic'],'健康成人并行有氧与力量训练的系统综述区分最大力量、肌肥大与爆发力；摘要提示这些结局不能混为一谈。不应承诺对所有用户完全没有干扰。'),
        '30558493':('activity',['training_frequency','hypertrophy','strength'],'训练频率与肌肥大综述强调等训练量比较：频率差异不能脱离总训练量解释。摘要不能确定每位初学者最合适的每周次数。')}
    for r in json.loads((ROOT/'knowledge/v27/core/paper_metadata.json').read_text()):
        sid=r['id'];topic,topics,text=notes[sid]
        docs.append(dict(id='paper-'+sid,title=r['title'],organization='PubMed / Europe PMC indexing',
            url='https://pubmed.ncbi.nlm.nih.gov/'+sid+'/',topic=topic,published=r['pubYear'],
            reviewed_on=DATE,source_updated_on=r.get('dateOfRevision'),pmid=sid,pmcid=r.get('pmcid'),doi=r['doi'],
            study_types=r.get('pubTypeList',{}).get('pubType',[]),
            population=dict(min_age=18,max_age=None,label='摘要中的成人研究；纳入标准及亚组需核对',verified=False),
            content_scope='authored_abstract_note',review_status='pending',source_check='primary_index_metadata_and_abstract_checked',
            human_health_review='pending',full_text_obtained=False,full_text_read=False,planning_eligible=False,
            license='Bibliographic facts and short authored paraphrase; article rights retained',limitations=LIMITS+['仅取得索引摘要，未取得或阅读论文全文。'],
            sections=[section('abstract-note','Abstract (author paraphrase, not full text)',text,topics)]))
    target=ROOT/'knowledge/v27/core/documents.json';target.write_text(json.dumps(docs,ensure_ascii=False,indent=2)+'\n')
    return docs

if __name__=='__main__':
    docs=build();print(json.dumps(dict(documents=len(docs),sections=sum(len(d['sections']) for d in docs),human_health_review='pending')))
