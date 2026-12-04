"""Versioned instruction assets, not executable plugins or permission grants."""
import json
from typing import Literal
from pydantic import BaseModel, ConfigDict
from backend.config import ROOT


class Skill(BaseModel):
    model_config=ConfigDict(extra='forbid')
    id: Literal['training','diet','evidence','review']
    version: Literal['1.0']
    title: str
    input_schema: str
    output_schema: str
    instructions: str
    permissions: list[Literal['read_profile','read_health','read_evidence','read_execution']]


class SkillRegistry:
    def metadata(self):
        return [{k:v for k,v in self.load(s).model_dump().items() if k!='instructions'} for s in ('training','diet','evidence','review')]

    def load(self,name):
        if name not in ('training','diet','evidence','review'):raise ValueError('Unknown skill')
        return Skill.model_validate_json((ROOT/f'config/skills/{name}.json').read_text())

    def select(self,focus,review=False):
        ids=['review'] if review else (['training','evidence'] if focus in ('strength','endurance','regular_activity') else ['training','diet','evidence'])
        return [self.load(name).model_dump() for name in ids]
