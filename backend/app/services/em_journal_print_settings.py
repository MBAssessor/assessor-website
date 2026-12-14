"""Bounded personal print layout; no external data or customs actions."""
from typing import Literal
from pydantic import BaseModel,ConfigDict,Field,StrictBool,StrictStr,field_validator,model_validator,model_serializer

class PrintSettings(BaseModel):
    model_config=ConfigDict(extra='forbid')
    paper: Literal['A4','A3']='A4'
    orientation: Literal['portrait','landscape']='landscape'
    lines: StrictBool=True
    header_size: int=Field(default=8,strict=True,ge=6,le=24)
    body_size: int=Field(default=8,strict=True,ge=6,le=24)
    header_bold: StrictBool=False
    header_italic: StrictBool=False
    header_underline: StrictBool=False
    header_align: Literal['left','center','right']='left'
    body_bold: StrictBool=False
    body_italic: StrictBool=False
    body_underline: StrictBool=False
    body_align: Literal['left','center','right']='left'
    margin_top: int=Field(default=10,strict=True,ge=0,le=50)
    margin_bottom: int=Field(default=10,strict=True,ge=0,le=50)
    margin_left: int=Field(default=10,strict=True,ge=0,le=50)
    margin_right: int=Field(default=10,strict=True,ge=0,le=50)
    show_datetime: StrictBool=True
    show_title: StrictBool=False
    title: StrictStr=Field(default='',max_length=160)
    page_numbers: StrictBool=False
    repeat_headers: StrictBool=False
    @model_serializer(mode='wrap')
    def preserve_legacy_keys(self,handler):
        value=handler(self)
        for key in ('page_numbers','repeat_headers'):
            if key not in self.model_fields_set:value.pop(key,None)
        return value
    @model_validator(mode='after')
    def footer_space(self):
        if self.page_numbers and self.margin_bottom<10:raise ValueError('Page numbers require bottom margin >=10 mm')
        return self
    @field_validator('title')
    @classmethod
    def single_line(cls,value):
        if any(ord(c)<32 for c in value):raise ValueError('Single-line title required')
        return value

def print_styles(p:PrintSettings):
    def font(prefix):
        return f'font-family:"Times New Roman",serif;font-size:{getattr(p,prefix+"_size")}pt;font-weight:{"bold" if getattr(p,prefix+"_bold") else "normal"};font-style:{"italic" if getattr(p,prefix+"_italic") else "normal"};text-decoration:{"underline" if getattr(p,prefix+"_underline") else "none"};text-align:{getattr(p,prefix+"_align")};'
    width=(420 if p.orientation=='landscape' else 297) if p.paper=='A3' else (297 if p.orientation=='landscape' else 210)
    footer='@bottom-center{content:counter(page) " / " counter(pages);font-family:"Times New Roman",serif;font-size:8pt;vertical-align:middle;}' if p.page_numbers else ''
    return f'@page{{size:{p.paper} {p.orientation};margin:{p.margin_top}mm {p.margin_right}mm {p.margin_bottom}mm {p.margin_left}mm;{footer}}}body{{margin:0;{font("body")}}}table{{border-collapse:collapse;width:100%;table-layout:fixed}}thead{{display:table-header-group;break-inside:avoid}}th{{{font("header")}}}td,th{{padding:3px;overflow-wrap:anywhere;white-space:pre-wrap;border:{"0.5pt solid #444" if p.lines else "0"}}}tr{{break-inside:avoid}}h1{{font-size:12pt}}aside{{font-size:8pt;margin-bottom:8px}}.em-print-running-header>th{{border:0;padding:0 0 8px}}.em-print-running-header h1{{margin:0 0 5px}}.em-print-running-header aside{{font-weight:normal;font-style:normal;text-decoration:none}}@media screen{{body{{box-sizing:border-box;width:{width}mm;padding:{p.margin_top}mm {p.margin_right}mm {p.margin_bottom}mm {p.margin_left}mm;background:white}}}}'
