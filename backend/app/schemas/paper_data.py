"""Local EX paper fields. These are not children of the customs XML tree."""
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator, field_validator
from datetime import date as calendar_date
from typing import Literal
from app.schemas.party_registry import PartySnapshot

class PaperModel(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)

class HeaderValues(PaperModel):
    total_packages: str = Field(default='', max_length=12)
    page_number: str = Field(default='', max_length=3)
    page_count: str = Field(default='', max_length=3)
    principal_place: str = Field(default='', max_length=100)
    principal_date: str = Field(default='', max_length=10)
    signature_place: str = Field(default='', max_length=100)
    signature_date: str = Field(default='', max_length=10)
    signature_name: str = Field(default='', max_length=200)
    signature_position: str = Field(default='', max_length=100)
    signature_other: str = Field(default='', max_length=200)

class GoodsValues(PaperModel):
    # Native D44LLEIDNR: signed Int32 editor, five total characters. Local EX
    # paper data; not SupportingDocument.documentLineItemNumber in modern XML.
    culture_license_item_number: str = Field(default='', pattern=r'^(?:-?[0-9]+)?$', max_length=5)
    # Native D311VS2/R2 are local inner packaging, not canonical Packaging[2].
    inner_package_count: str = Field(default='', pattern=r'^[0-9]{0,8}$', max_length=8)
    inner_package_type: str = Field(default='', pattern=r'^[A-Z0-9]{0,2}$', max_length=2)
    packaging_description: str = Field(default='', max_length=200)
    package_marks_second_line: str = Field(default='', max_length=512)
    quantity_description: str = Field(default='', max_length=200)
    invoice_amount: str = Field(default='', max_length=24)
    supplementary_unit: str = Field(default='', max_length=10)
    quantity: str = Field(default='', max_length=24)
    quantity_unit: str = Field(default='', max_length=10)

class AdditionalUnit(PaperModel):
    title: str = Field(default='', max_length=200)
    quantity: str = Field(default='', max_length=24)
    unit: str = Field(default='', max_length=10)

class CargoDescription(PaperModel):
    description: str = Field(default='', max_length=512)
    packages: str = Field(default='', max_length=12)
    package_type: str = Field(default='', max_length=10)
    country: str = Field(default='', max_length=2)
    gross_mass: str = Field(default='', max_length=24)
    service_mark: str = Field(default='', max_length=100)
    commodity_code: str = Field(default='', max_length=10)
    preference: str = Field(default='', max_length=10)
    tax_rate: str = Field(default='', max_length=24)
    tax_amount: str = Field(default='', max_length=24)

class ReturnCode(PaperModel):
    # Legacy free entries remain unchanged. Native code/value are explicit;
    # neither a title that resembles a code nor its quantity is auto-converted.
    title: str = Field(default='', max_length=200)
    quantity: str = Field(default='', max_length=24)
    code: str | None = Field(default=None, pattern=r'^(?:[A-Z0-9]{6})?$', max_length=6)
    value: str | None = Field(default=None, pattern=r'^(?:-?[0-9]+(?:\.[0-9]{1,5})?)?$', max_length=15)

    @model_validator(mode='after')
    def paired_native_fields(self):
        supplied=self.model_fields_set & {'code','value'}
        if supplied and (supplied != {'code','value'} or self.code is None or self.value is None):
            raise ValueError('BŽŪP kodas ir kiekis turi būti pateikti kartu kaip tekstas.')
        return self

class DeferredPaymentDetails(PaperModel):
    sequence: str = Field(pattern=r'^[1-9]\d{0,4}$')
    document_number: str = Field(min_length=1, max_length=35)
    guarantee_type: str = Field(default='', max_length=3)
    access_code: str = Field(default='', max_length=100)
    amount: str = Field(default='', max_length=24)

class MifRateQuote(PaperModel):
    currency: str = Field(pattern=r'^[A-Z]{3}$')
    rate: str = Field(pattern=r'^\d{1,16}(?:\.\d{1,12})?$')
    date: str = Field(pattern=r'^\d{4}-\d{2}-\d{2}$')
    source: Literal['EUR', '92LT']
    valid_from: str | None = None
    valid_to: str | None = None
    version: str | None = Field(default=None, max_length=20)
    sha256: str | None = Field(default=None, pattern=r'^[a-f0-9]{64}$')

class MifRow(PaperModel):
    code: Literal['01EK', '02EK']
    amount: str = Field(pattern=r'^\d{1,16}\.\d{2}$')
    allocated_eur: str | None = Field(default=None, pattern=r'^\d{1,16}\.\d{2}$')
    currency: str = Field(pattern=r'^[A-Z]{3}$')
    rate: str = Field(pattern=r'^\d{1,16}(?:\.\d{1,12})?$')
    quote: MifRateQuote | None = None
    review_state: Literal['known', 'confirmed_zero'] | None = None
    review_basis: str | None = Field(default=None, min_length=3, max_length=500)

    @model_validator(mode='after')
    def valid_rate(self):
        from decimal import Decimal
        if self.review_state is not None:
            if not self.review_basis or len(self.review_basis.strip())<3 or any(ord(c)<32 or ord(c)==127 for c in self.review_basis):
                raise ValueError('Trūksta MĮF išlaidų pagrindo.')
            if self.review_state != ('confirmed_zero' if Decimal(self.amount)==0 else 'known'):
                raise ValueError('MĮF išlaidų būsena neatitinka sumos.')
        if Decimal(self.rate)<=0 or self.currency=='EUR' and Decimal(self.rate)!=1:
            raise ValueError('Netinkamas MIF kursas.')
        if self.currency!='EUR' and (not self.quote or self.quote.currency!=self.currency or Decimal(self.quote.rate)!=Decimal(self.rate)):
            raise ValueError('Trūksta valiutos kurso šaltinio.')
        return self

class MifRows(PaperModel):
    rows: list[MifRow] = Field(min_length=2, max_length=2)

    @model_validator(mode='after')
    def distinct_codes(self):
        if {row.code for row in self.rows} != {'01EK', '02EK'}:
            raise ValueError('MIF kodai negali kartotis.')
        return self

class MifCalculationSource(PaperModel):
    gross: str = Field(max_length=24)
    invoice: str = Field(max_length=24)
    currency: str = Field(pattern=r'^[A-Z]{3}$')
    rate: str = Field(max_length=29)
    valuation_date: str = Field(default='', max_length=10)

class MifValuationDateSelection(PaperModel):
    # The saved user's choice, not a customs acceptance/debt date or XML field.
    source: Literal['signature_date', 'principal_date', 'today', 'manual']
    date: str = Field(pattern=r'^[0-9]{4}-[0-9]{2}-[0-9]{2}$', min_length=10, max_length=10)

    @model_validator(mode='after')
    def valid_calendar_date(self):
        if calendar_date.fromisoformat(self.date).isoformat() != self.date:
            raise ValueError('Netinkama MĮF datos pasirinkimo diena.')
        return self


class HeaderMif(MifRows):
    distribute: bool
    gross: str = Field(default='', pattern=r'^(?:\d{1,16}(?:\.\d{1,6})?)?$')
    net: str = Field(default='', pattern=r'^(?:\d{1,16}(?:\.\d{1,6})?)?$')
    valuation_date: str = Field(default='', max_length=10)
    valuation_date_selection: MifValuationDateSelection | None = None
    invoice_quote: MifRateQuote | None = None

    @model_validator(mode='after')
    def consistent_date_selection(self):
        # Blank dates may legitimately change after this calculation. Compare
        # only the saved selection against its own valuation date, never D54/D50.
        if self.valuation_date_selection is not None and self.valuation_date_selection.date != self.valuation_date:
            raise ValueError('MĮF datos pasirinkimas nesutampa su vertinimo data.')
        return self

class GoodsMif(MifRows):
    calculated_from: MifCalculationSource

from app.schemas.form_operator_binding import OperatorBinding

class HeaderPaper(PaperModel):
    version: Literal[1]
    profile: Literal['ex-ie515-3.10']
    agreed_location_mark: bool = False
    values: HeaderValues = Field(default_factory=HeaderValues)
    principal: PartySnapshot | None = None
    principal_linked: bool = False
    departure_list: bool = False
    operator_binding: OperatorBinding | None = None
    declarant_source: Literal['exporter', 'field14'] | None = None
    representation_status: Literal['', '2', '3'] = ''
    mif: HeaderMif | None = None
    deferred_payment_details: list[DeferredPaymentDetails] = Field(default_factory=list, max_length=1000)

class TaxReview(PaperModel):
    statistical_value: str = Field(default='', max_length=24)

class StatisticalValueSource(PaperModel):
    kind: Literal['direct_import']
    state: Literal['active', 'superseded_by_mif']
    input_mode: Literal['column', 'constant'] = 'column'
    value: str = Field(pattern=r'^\d{1,16}(?:\.\d{1,2})?$')
    currency: Literal['EUR']
    source_name: str | None = Field(default=None, min_length=1, max_length=255)
    source_sha256: str | None = Field(default=None, pattern=r'^[a-f0-9]{64}$')
    row: int | None = Field(default=None, strict=True, ge=1, le=1048576)
    column: int | None = Field(default=None, strict=True, ge=1, le=60)

class GoodsPaper(PaperModel):
    version: Literal[1]
    profile: Literal['ex-ie515-3.10']
    # Native D311SAR display choice only. Missing/null retains legacy automatic
    # projection; this is not a customs XML flag and never replaces shippingMarks.
    container_display_mode: Literal['marks', 'containers'] | None = None
    values: GoodsValues = Field(default_factory=GoodsValues)
    previous_documents_list: bool = False
    mif: GoodsMif | None = None
    statistical_value_source: StatisticalValueSource | None = None
    tax_review: TaxReview | None = None
    additional_units: list[AdditionalUnit] = Field(default_factory=list, max_length=1000)
    cargo_description: list[CargoDescription] = Field(default_factory=list, max_length=1000)
    additional_return_codes: list[ReturnCode] = Field(default_factory=list, max_length=1000)

class DocumentDateEvidence(PaperModel):
    logical_document_id: str = Field(min_length=36, max_length=36)
    document_id: int = Field(gt=0)
    sha256: str = Field(pattern=r'^[a-f0-9]{64}$')
    review_sha256: str = Field(pattern=r'^[a-f0-9]{64}$')
    registry_revision: int = Field(gt=0)
    page: int = Field(gt=0)
    start: int = Field(ge=0)
    end: int = Field(gt=0)
    raw_value: str = Field(min_length=1, max_length=300)

    @model_validator(mode='after')
    def valid_interval(self):
        if self.end-self.start != len(self.raw_value):
            raise ValueError('Netinkamas dokumento datos šaltinio intervalas.')
        return self

class DocumentReferenceDate(PaperModel):
    value: str = Field(pattern=r'^\d{4}-\d{2}-\d{2}$')
    role: Literal['issue','loading']
    reference_number: str = Field(min_length=1, max_length=70)
    type: str = Field(min_length=4, max_length=4)
    source: DocumentDateEvidence

    @model_validator(mode='after')
    def valid_date(self):
        if calendar_date.fromisoformat(self.value).isoformat()!=self.value:
            raise ValueError('Netinkama dokumento data.')
        return self

class ArchiveContractDate(PaperModel):
    value: str
    reference_number: str = Field(min_length=1, max_length=70)
    type: Literal['9L32']
    party_id: str = Field(min_length=1, max_length=36)
    party_version: int = Field(ge=0)

    @field_validator('value')
    @classmethod
    def valid_date(cls, value):
        if calendar_date.fromisoformat(value).isoformat()!=value:
            raise ValueError('Netinkama sutarties data.')
        return value

class DocumentPaper(PaperModel):
    version: Literal[1]
    profile: Literal['ex-ie515-3.10']
    document_reference_date: DocumentReferenceDate | None = None
    archive_contract_date: ArchiveContractDate | None = None

    @model_validator(mode='after')
    def one_source(self):
        if (self.document_reference_date is None)==(self.archive_contract_date is None):
            raise ValueError('Nurodykite vieną dokumento datos šaltinį.')
        return self

def validate_paper_data(tag, data, profile_id=None):
    if not isinstance(data,dict) or type(data.get('version')) is not int:
        raise ValueError('Netinkama EX blanko duomenų versija.')
    if profile_id is not None and profile_id!='ex-ie515-3.10':
        raise ValueError('Šio blanko duomenys leidžiami tik EX juodraštyje.')
    model={'Declaration':HeaderPaper,'GoodsItem':GoodsPaper,'SupportingDocument':DocumentPaper,'TransportDocument':DocumentPaper}.get(tag)
    if model is None:raise ValueError('Blanko duomenys negalimi šiame elemente.')
    try:
        value=model.model_validate(data)
    except (ValidationError,TypeError) as exc:
        raise ValueError('Netinkami vietiniai EX blanko duomenys.') from exc
    # Preserve absent fields so save/reopen does not introduce spurious dirty changes.
    return value.model_dump(exclude_unset=True)
