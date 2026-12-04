import {render,screen} from '@testing-library/react';
import {describe,it,expect} from 'vitest';
import PlanResearch from './PlanResearch';
import type {ResearchReceipt} from './PlanResearch';

describe('Planning research scope',()=>{
  it('shows actual outage and excludes a mismatched source without an approval badge',()=>{
    const research:ResearchReceipt={routing:{reason:'explicit_research_intent',missing_topics:['training_frequency']},scope_limit:'仅一般习惯候选',human_health_review:'pending',review_reasons:['specific_action_evidence_insufficient','online_evidence_unavailable_or_empty'],online_attempts:[{source:'pubmed',status:'unavailable'}],references:[{id:'source',title:'老年人群来源',url:'javascript:alert(1)',summary:'摘要范围',population:{label:'65岁及以上'},content_scope:'abstract',assessment:{disposition:'excluded_from_action',reasons:['population_mismatch']}}]};
    render(<PlanResearch research={research}/>);
    expect(screen.getByText(/来源人群与用户不匹配/)).toBeTruthy();
    expect(screen.getByText(/专项行动依据不足/)).toBeTruthy();
    expect(screen.getByText(/pubmed：不可用/)).toBeTruthy();
    expect(screen.queryByRole('link')).toBeNull();
  });
});
