"""A form-entry provenance receipt, never an authorization credential."""
from typing import Literal
from pydantic import BaseModel,ConfigDict,Field

class OperatorBinding(BaseModel):
    model_config=ConfigDict(extra='forbid',strict=True)
    environment:Literal['test','prod']
    profile_id:str=Field(pattern=r'^[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}$')
    profile_version:int=Field(gt=0)
    profile_sha256:str=Field(pattern=r'^[a-f0-9]{64}$')
    target_role:Literal['Declarant','Representative']
