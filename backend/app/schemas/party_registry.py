"""Tenant registry metadata, separate from customs declaration payloads."""
from typing import Literal
from datetime import date as iso_date
from pydantic import BaseModel, ConfigDict, Field, field_validator

class RegistryDocument(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    code: str = Field(default='', max_length=35)
    number: str = Field(default='', max_length=200)
    date: str = Field(default='', max_length=10)
    note: str = Field(default='', max_length=500)

    @field_validator('date')
    @classmethod
    def document_date(cls, value):
        if value and iso_date.fromisoformat(value).isoformat() != value:
            raise ValueError('Dokumento datą nurodykite YYYY-MM-DD formatu.')
        return value

class RegistryGuarantee(RegistryDocument):
    # Native orgagar.ckodas is distinct from its free-text note.
    access_code: str = Field(default='', max_length=100)
    declaration_type: Literal['', 'IM', 'TR'] = ''
    policy_number: str = Field(default='', max_length=200)

class PartyDetails(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    company_code: str = Field(default='', max_length=35)
    legal_status: str = Field(default='', max_length=35)
    vat_number: str = Field(default='', max_length=35)
    tir_holder_id: str = Field(default='', max_length=35)
    aeo_type: str = Field(default='', max_length=35)
    aeo_number: str = Field(default='', max_length=70)
    trusted: bool = False
    name2: str = Field(default='', max_length=200)
    contact_name: str = Field(default='', max_length=200)
    phone: str = Field(default='', max_length=50)
    email: str = Field(default='', max_length=256)
    manager: str = Field(default='', max_length=200)
    manager_phone: str = Field(default='', max_length=50)
    bank_account: str = Field(default='', max_length=70)
    bank_code: str = Field(default='', max_length=35)
    bank_name: str = Field(default='', max_length=200)
    bank_name2: str = Field(default='', max_length=200)
    representative_name: str = Field(default='', max_length=200)
    representative_position: str = Field(default='', max_length=100)
    personal_code: str = Field(default='', max_length=35)
    passport_number: str = Field(default='', max_length=35)
    certificate_number: str = Field(default='', max_length=70)
    pm_user_code: str = Field(default='', max_length=35)
    representative_phone: str = Field(default='', max_length=50)
    representative_email: str = Field(default='', max_length=256)
    notes: str = Field(default='', max_length=10000)
    control_note: str = Field(default='', max_length=4000)
    documents: list[RegistryDocument] = Field(default_factory=list, max_length=100)
    guarantees: list[RegistryGuarantee] = Field(default_factory=list, max_length=100)

RegistryKind = Literal['lt', 'foreign', 'representative', 'unclassified']

PARTY_TAGS = {'Consignor','Consignee','Importer','Exporter','Declarant','Representative','Carrier','Seller','Buyer','HolderOfTheTransitProcedure'}

class PartySnapshot(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    id: str = Field(default='', max_length=36)
    version: int = Field(default=0, ge=0)
    registry_kind: RegistryKind = 'unclassified'
    name: str = Field(default='', max_length=200)
    eori: str = Field(default='', max_length=35)
    country: str = Field(default='', max_length=2)
    city: str = Field(default='', max_length=100)
    street: str = Field(default='', max_length=200)
    postcode: str = Field(default='', max_length=35)
    details: PartyDetails = Field(default_factory=PartyDetails)

def validate_snapshot(tag, value):
    if tag not in PARTY_TAGS:
        raise ValueError('Registro kopija leidžiama tik deklaracijos dalyvio grupėje.')
    return PartySnapshot.model_validate(value).model_dump()
