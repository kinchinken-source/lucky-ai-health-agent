"""Explicit source scope; membership and topical relevance are separate checks."""
from datetime import date
import json
from backend.config import ROOT


def source_scope(source):
    if source.get('population'):
        return source
    sid = source.get('id', '')
    if sid == 'who-activity-older-1':
        population = dict(min_age=65, max_age=None, label='65岁及以上')
    elif sid.startswith('who-activity-'):
        population = dict(min_age=18, max_age=None, label='一般成年人；非临床处方')
    elif sid.startswith('who-diet-'):
        population = dict(min_age=18, max_age=None, label='一般成年人饮食原则')
    else:
        population = dict(min_age=None, max_age=None, label='未提取，需复核')
    return source | dict(population=population, evidence_type=source.get('evidence_type','guideline_note'),
        supported_claims=source.get('supported_claims', [source.get('section','一般原则')]),
        limitations=source.get('limitations',['来源不证明个人安排适宜性；未读取全文。']))


def applicability(source, profile):
    population = source_scope(source)['population']
    lower, upper = population.get('min_age'), population.get('max_age')
    age = profile.get('age_years')
    if lower is None:
        return 'population_unknown'
    if age is None:
        return None if lower <= 18 and upper is None and profile.get('adult_confirmed') else 'age_confirmation_required'
    if age < lower or (upper is not None and age > upper):
        return 'population_mismatch'
    return None


def eligible(sources, profile):
    return [source_scope(s) for s in sources if applicability(s, profile) is None]
