"""Local collection preference, not an exemption or a customs readiness decision."""
from copy import deepcopy
from datetime import date
from hashlib import sha256
import sqlite3
from app.services.customs_code_validation import BASE

POLICY = {
    'id': 'export_combined_security_preferred', 'version': 1,
    'default': '2', 'scope': 'ex-ie515-3.10',
    'basis': 'Prefer collecting pre-departure data in the export declaration; not proof that all security fields are complete.',
    'source_url': 'https://muitine.lrv.lt/lt/naujienos/informacija-ekonomines-veiklos-vykdytojams-del-isankstines-isvezimo-deklaracijos-pateikimo-crQ/',
    'source_date': '2026-10-13', 'automatic_zero': False,
}

def reference():
    path=BASE/'imdas-20260925.sqlite'
    if not path.is_file():return None
    day=date.today().isoformat()
    with sqlite3.connect(path.as_uri()+'?mode=ro',uri=True) as db:
        found=db.execute("SELECT 1 FROM entries WHERE list_id='428COM' AND code='2' AND (valid_from='' OR valid_from<=?) AND (valid_to='' OR valid_to>=?) LIMIT 1",(day,day)).fetchone()
    return {'list_id':'428COM','code':'2','on':day,'snapshot_sha256':sha256(path.read_bytes()).hexdigest()} if found else None

def evaluate(profile_id,tree,catalog,*,proposal_mode=False):
    result={'policy':deepcopy(POLICY),'status':'todo','value':None,'fields':[],
            'reason':'Reikia patikslinti deklaracijos apimtį.',
            'ready_for_submission':False,'external_coverage_verified':False}
    if profile_id!=POLICY['scope'] or not isinstance(tree,dict) or tree.get('tag')!='Declaration':
        return {**result,'status':'not_applicable','reason':'Kitam profiliui automatinė taisyklė netaikoma.'}
    def rows(tag):return [n for n in tree.get('children',[]) if n.get('tag')==tag]
    kinds=rows('declarationType');security=rows('security')
    if len(kinds)>1 or len(security)>1:return {**result,'reason':'Dviprasmė deklaracijos arba saugos požymio struktūra.'}
    kind=kinds[0].get('text','') if kinds else ''
    if kind=='CO':return {**result,'status':'not_applicable','reason':'CO atveju saugos požymis pagal R724LT nenaudojamas; esami duomenys nešalinami.'}
    if kind not in ('','EX'):return {**result,'reason':'Deklaracijos tipas šiai taisyklei nepatvirtintas.'}
    current=security[0].get('text','') if security else ''
    if current:
        if current=='0':return {**result,'status':'preserved','value':'0','reason':'Esamas 0 išsaugotas. Reikia patvirtinto saugos duomenų pateikimo kitu būdu arba išimties pagrindo; vien šio kodo nepakanka.'}
        if current=='2':return {**result,'status':'preserved','value':'2','reason':'Esamas 2 išsaugotas. Patikrinti visų saugos duomenų pilnumą ir susitarimą, kas juos teikia.'}
        return {**result,'reason':'Esamas nežinomas kodas neperrašomas; reikia patikros.'}
    if not kind and not proposal_mode:return result
    if not catalog or catalog.get('list_id')!='428COM' or catalog.get('code')!='2':
        return {**result,'reason':'Galiojantis 428COM kodas nepasiekiamas; numatytojo kodo nepildyti.'}
    return {**result,'status':'proposed','value':'2','catalog':deepcopy(catalog),
            'fields':[{'field':'security','path':'Declaration/security','value':'2'}],
            'reason':'Numatytasis eksporto ruošinio pasiūlymas — teikti saugos duomenis kartu (2). Tai darbo politika pagal muitinės rekomendaciją, ne teisinės prievolės ar pilnumo patvirtinimas. Prieš siuntimą patikrinti duomenis ir pateikimo atsakomybę.'}
