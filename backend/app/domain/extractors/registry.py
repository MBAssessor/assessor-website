from app.domain.documents.doc_codes import DocCode
from app.domain.extractors.base import Extractor
from app.domain.extractors.certificates import CertificateExtractor
from app.domain.extractors.invoice import InvoiceExtractor
from app.domain.extractors.packing import PackingExtractor
from app.domain.extractors.payment_proof import PaymentProofExtractor
from app.domain.extractors.transport import TransportExtractor

_EXTRACTORS: dict[DocCode, Extractor] = {
    DocCode.INV: InvoiceExtractor(),
    DocCode.PROFORMA: InvoiceExtractor(),
    DocCode.PACKING: PackingExtractor(),
    DocCode.CMR: TransportExtractor(),
    DocCode.AWB: TransportExtractor(),
    DocCode.N760: TransportExtractor(),
    DocCode.PAYMENT_PROOF: PaymentProofExtractor(),
    DocCode.PHYTOSANITARY_CERT: CertificateExtractor(DocCode.PHYTOSANITARY_CERT),
    DocCode.VETERINARY_CERT: CertificateExtractor(DocCode.VETERINARY_CERT),
    DocCode.CHEDPP: CertificateExtractor(DocCode.CHEDPP),
    DocCode.EUR1: CertificateExtractor(DocCode.EUR1),
    DocCode.ARRIVAL_DECL: CertificateExtractor(DocCode.ARRIVAL_DECL),
    DocCode.EU001: CertificateExtractor(DocCode.EU001),
    DocCode.X061: CertificateExtractor(DocCode.X061),
    DocCode.SHIPPER_LETTER: CertificateExtractor(DocCode.SHIPPER_LETTER),
    DocCode.WEIGHING_ACT: CertificateExtractor(DocCode.WEIGHING_ACT),
    DocCode.CARGO_ACCEPTANCE_ACT: CertificateExtractor(DocCode.CARGO_ACCEPTANCE_ACT),
}


def get_extractor(doc_code: str) -> Extractor | None:
    normalized = (doc_code or "").strip().upper()
    if not normalized:
        return None
    try:
        code = DocCode(normalized)
    except ValueError:
        return None
    return _EXTRACTORS.get(code)
