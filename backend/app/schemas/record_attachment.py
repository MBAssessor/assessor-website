from pydantic import BaseModel, ConfigDict, Field


class AttachmentMetadataIn(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    version: int = Field(gt=0)
    document_type_code: str = Field(default='', max_length=20, pattern=r'^[A-Za-z0-9._-]*$')
    description: str = Field(default='', max_length=2000)


class AttachmentVersionIn(BaseModel):
    model_config = ConfigDict(extra='forbid')
    version: int = Field(gt=0)
