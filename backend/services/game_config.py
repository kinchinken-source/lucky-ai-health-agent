"""Validated game numbers. The YAML formula is parsed, never evaluated as code."""
from functools import lru_cache
from pathlib import Path
import re
import math
import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator

class Goals(BaseModel):
    model_config = ConfigDict(extra='ignore')
    daily_steps: int = Field(gt=0, le=1000000, strict=True)
    daily_active_kcal: float = Field(gt=0, le=100000, allow_inf_nan=False)

class Reward(BaseModel):
    amount: int = Field(ge=0, strict=True)
    cadence: str
    max_claims_per_period: int = Field(gt=0, strict=True)

class Balance(BaseModel):
    version: str
    xp: dict
    pet: dict
    goals: Goals
    rewards: dict[str, Reward]
    daily_max: int = Field(ge=0, strict=True)
    steps_achievements: dict[int, int]
    kcal_achievements: dict[int, int]
    growth_rewards: dict[str, int]
    base: int
    increment: int
    offset: int

    @model_validator(mode='after')
    def validate_rules(self):
        xp = self.xp
        stages = xp['stages']
        start = xp['adult_xp_to_next_level']['starts_at_level']
        closeness = self.pet['closeness']
        ids = ['daily_login','daily_steps_goal','daily_active_kcal_goal','daily_pet_interaction']
        checks = [
            math.isfinite(xp['active_kcal_to_xp']) and xp['active_kcal_to_xp'] > 0,
            all(type(stages[s]['min_total_xp']) is int for s in ('baby','youth','adult')),
            type(xp['pre_adult_xp_per_level']) is int and xp['pre_adult_xp_per_level'] > 0,
            xp['starting_level'] == 1,
            stages['baby']['min_total_xp'] == 0 < stages['youth']['min_total_xp'] < stages['adult']['min_total_xp'],
            type(start) is int and start > 1 and start == self.offset + 1,
            (start-1)*xp['pre_adult_xp_per_level'] == stages['adult']['min_total_xp'],
            self.base > 0 and self.increment > 0,
            set(self.growth_rewards) == {'youth','adult'},
            all(type(v) is int and v >= 0 for v in self.growth_rewards.values()),
            all(self.rewards[k].cadence == 'daily' and self.rewards[k].max_claims_per_period == 1 for k in ids),
            sum(self.rewards[k].amount for k in ids) <= self.daily_max,
            closeness['min'] == 0 and closeness['max'] == 100,
            type(closeness['first_daily_interaction_increase']) is int and closeness['first_daily_interaction_increase'] >= 0,
            closeness['inactivity_penalty'] == 0,
        ]
        for entries in (self.steps_achievements, self.kcal_achievements):
            checks.append(bool(entries) and all(k > 0 and type(v) is int and v >= 0 for k,v in entries.items()))
        if not all(checks):
            raise ValueError('Game configuration violates XP, reward, stage, or schema invariants')
        return self

    def next_cost(self, level):
        return self.base + self.increment * (level-self.offset)


def read_config(path: Path):
    data = yaml.safe_load(path.read_text())
    match = re.fullmatch(r'(\d+) \+ (\d+) \* \(current_level - (\d+)\)',data['xp']['adult_xp_to_next_level']['formula'])
    if not match:
        raise ValueError('Unsupported XP formula; configure the documented linear formula, not executable code')
    return Balance(version=data['version'],xp=data['xp'],pet=data['pet'],
        goals=data['personal_goals_demo_defaults'],rewards=data['coins']['rewards'],
        daily_max=data['coins']['daily_regular_max'],
        steps_achievements=data['coins']['achievements']['steps_total'],
        kcal_achievements=data['coins']['achievements']['active_kcal_total'],
        growth_rewards=data['phase2']['growth_badge_rewards'],
        base=int(match[1]),increment=int(match[2]),offset=int(match[3]))

@lru_cache(maxsize=1)
def game_config():
    return read_config(Path(__file__).resolve().parents[2]/'config/game.yaml')
