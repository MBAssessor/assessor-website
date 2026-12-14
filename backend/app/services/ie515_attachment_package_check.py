"""Local full-package diagnostic. Does not expand ordinary XML or sending limits."""
import base64
import binascii
from functools import lru_cache
from hashlib import sha256
import re
from threading import Lock
from app.services import ex_xsd_check

MAX_XML_BYTES=32_000_000
MAX_ATTACHMENT_BYTES=2_500_000
MAX_ATTACHMENTS=9
PDF_MIME_TYPE="APPLICATION/PDF"  # Canonical dated Lithuanian 89LT v1 code.
MIME_CODELIST="89LT_v1"


@lru_cache(maxsize=1)
def _schema(sources):
    from lxml import etree
    resources=dict(sources);prefix='file:///assessor-package-pinned/'
    class Resolver(etree.Resolver):
        def resolve(self,url,public_id,context):
            name=url.removeprefix(prefix)
            if not url.startswith(prefix) or name not in resources:raise OSError('Unpinned XSD')
            return self.resolve_string(resources[name],context,base_url=prefix+name)
    parser=etree.XMLParser(no_network=True,resolve_entities=False,load_dtd=False,huge_tree=False)
    parser.resolvers.add(Resolver())
    return etree.XMLSchema(etree.fromstring(resources['IE515.xsd'],parser,base_url=prefix+'IE515.xsd')),Lock()


def check_attachment_package(xml_bytes, *, require_canonical_mime=True):
    """Pinned XSD plus conservative local PDF part/count/size/base64 checks.

    No AV, tariff applicability, legal approval, declaration writes or transport.
    The 32MB envelope covers 9 x 2.5MB canonical base64 plus bounded XML overhead.
    """
    result={'checked':False,'xsd_valid':False,'attachment_checks_pass':False,'valid':False,
        'scope':'local_IE515_attachment_package','schema_version':'3.10','mime_codelist':MIME_CODELIST,'canonical_mime_required':require_canonical_mime,'xml_limit_bytes':MAX_XML_BYTES,
        'attachment_limit_bytes':MAX_ATTACHMENT_BYTES,'items':[],'issues':[],
        'business_rules_checked':False,'AV_checked':False,'ready_for_submission':False,'can_send':False}
    if type(xml_bytes) is not bytes or not 0<len(xml_bytes)<=MAX_XML_BYTES:
        result['issues']=['package_XML_size_or_type'];return result
    if re.search(br'<!DOCTYPE|<!ENTITY',xml_bytes,re.I):
        result['issues']=['package_DTD_or_entity_forbidden'];return result
    try:
        from lxml import etree
        sources=[]
        for name,pin in ex_xsd_check.PINS.items():
            path=ex_xsd_check.BASE/name
            if path.is_symlink() or not path.is_file():raise OSError('Schema absent')
            data=path.read_bytes()
            if sha256(data).hexdigest()!=pin:raise OSError('Schema differs')
            sources.append((name,data))
        parser=etree.XMLParser(no_network=True,resolve_entities=False,load_dtd=False,huge_tree=False)
        document=etree.fromstring(xml_bytes,parser)
        if document.tag!='{http://lrmuitine.lt/mdas/IE515.xsd}IE515':
            result['issues']=['package_not_IE515'];return result
        if sum(1 for _ in document.iter())>50_000:
            result['issues']=['package_node_budget'];return result
        schema,lock=_schema(tuple(sources))
        with lock:
            valid=schema.validate(document)
            messages=[{'path':entry.path,'message':entry.message} for entry in schema.error_log][:50]
        result.update(checked=True,xsd_valid=bool(valid),schema_sha256=dict(ex_xsd_check.PINS),xml_sha256=sha256(xml_bytes).hexdigest())
        if not valid:
            result['issues']=messages or ['XSD_invalid'];return result
        attachments=document.findall('Attachment')
        if not 1<=len(attachments)<=MAX_ATTACHMENTS:
            result['issues']=['package_attachment_count'];return result
        names=set()
        for number,node in enumerate(attachments,1):
            name=node.findtext('name');content=node.findtext('content') or '';mime=node.findtext('mimeType')
            if node.findtext('sequenceNumber')!=str(number) or name in names:
                raise ValueError('part_sequence_or_duplicate_name')
            names.add(name)
            if len(content)>3_333_336:raise ValueError('part_base64_size_limit')
            compact=re.sub(r'[ \t\r\n]','',content)
            raw=base64.b64decode(compact,validate=True)
            if base64.b64encode(raw).decode('ascii')!=compact:raise ValueError('part_noncanonical_base64')
            if not 0<len(raw)<=MAX_ATTACHMENT_BYTES:raise ValueError('part_exceeds_2500000')
            if not isinstance(mime,str) or mime.upper()!=PDF_MIME_TYPE or not raw.startswith(b'%PDF-'):
                raise ValueError('part_PDF_MIME_conflict')
            if require_canonical_mime and mime!=PDF_MIME_TYPE:
                raise ValueError('part_MIME_not_canonical_89LT')
            result['items'].append({'sequence':number,'name':name,'bytes':len(raw),'sha256':sha256(raw).hexdigest()})
        result.update(attachment_checks_pass=True,valid=True)
    except (ValueError,binascii.Error) as exc:
        result['issues']=[str(exc)[:160]]
    except (OSError,ImportError):
        result['issues']=['package_schema_unavailable']
    except Exception as exc:
        if not exc.__class__.__module__.startswith('lxml.'):raise
        result['issues']=['package_XML_or_schema_invalid']
    return result
