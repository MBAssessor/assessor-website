"""Read-only goods-row observations from verified bounded Office extraction.

No arithmetic, grouping, classification code selection or declaration writes.
"""
import hashlib
import json
from pathlib import Path
from app.domain.declarations import attachment_packager as packages
from app.domain.preparation.evidence import inspect_sources_in_session
from app.services.document_pipeline import clean_job_for_path
from app.domain.drafts.text_extract import validate_structured_rows
from app.domain.preparation.line_values import propose_line_values

ALIASES = {
    "description": {"description", "description of goods", "product description", "aprašymas", "prekės aprašymas", "pavadinimas"},
    "quantity": {"quantity", "qty", "qty.", "kiekis"},
    "unit": {"unit", "uom", "vienetas", "matavimo vienetas"},
    "line_amount": {"line amount", "line total", "amount", "eilutės suma", "suma"},
    "currency": {"currency", "valiuta"},
    "net_weight": {"net weight", "net mass", "neto masė", "neto svoris"},
    "gross_weight": {"gross weight", "gross mass", "bruto masė", "bruto svoris"},
    "mass_unit": {"mass unit", "weight unit", "masės vienetas", "svorio vienetas"},
}
HEADERS = {label: field for field, labels in ALIASES.items() for label in labels}
TOTALS = {"total", "subtotal", "grand total", "iš viso", "viso", "bendra suma", "tarpinė suma"}
METHODS = {".xlsx": ("xlsx_cells", "xlsx"), ".xls": ("xls_cells", "xls"), ".docx": ("docx_xml", "docx")}
MAX_LINES = 200


def _digest(value):
    data=json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode("utf-8")
    if len(data)>2_000_000:raise ValueError("artifact_size")
    return hashlib.sha256(data).hexdigest()


def _header(cells):
    mapped={}
    for cell in cells:
        field=HEADERS.get(cell["text"].strip().casefold()) if cell["kind"]!="formula_unresolved" else None
        if field:
            if field in mapped:return None,True
            mapped[field]=cell["column"]
    valid="description" in mapped and "quantity" in mapped and "line_amount" in mapped
    return (mapped if valid else None),False


def row_observations(rows):
    """Use exact adjacent physical rows under explicit unambiguous headers."""
    answer,issues=[],set()
    header=None;previous_key=None;previous_row=None
    for row in rows:
        location=row["source"]
        key=tuple((k,location.get(k)) for k in ("kind","sheet","part","table"))
        if key!=previous_key or previous_row is None or location["row"]!=previous_row+1:header=None
        previous_key,previous_row=key,location["row"]
        cells=row["cells"]
        if row["structure_uncertain"]:
            header=None;issues.add("table_structure_uncertain");continue
        mapped,duplicate=_header(cells)
        if duplicate:
            header=None;issues.add("table_headers_ambiguous");continue
        if mapped:
            header=mapped;continue
        if not any(cell["text"].strip() for cell in cells):header=None;continue
        if header is None:continue
        by_column={cell["column"]:cell for cell in cells}
        description=by_column.get(header["description"])
        if not description or description["kind"]=="formula_unresolved" or not description["text"].strip():
            header=None;issues.add("line_description_unavailable");continue
        if description["text"].strip().casefold() in TOTALS:header=None;continue
        quantity=by_column.get(header["quantity"])
        if not quantity or quantity["kind"]!="formula_unresolved" and not quantity["text"].strip():
            header=None;issues.add("line_quantity_unavailable");continue
        observations=[];row_issues=set()
        for field,column in header.items():
            cell=by_column.get(column)
            if cell is None:
                row_issues.add("line_cell_missing");continue
            value=None if cell["kind"]=="formula_unresolved" else cell["text"]
            if value is None:row_issues.add("formula_value_unresolved")
            if cell["kind"]=="cached_or_literal":row_issues.add("legacy_cached_value")
            if field in {"quantity","line_amount","net_weight","gross_weight"}:
                # Preserve the literal cell. No locale or precision assumptions.
                row_issues.add("numeric_value_unparsed")
            observations.append({"field":field,"value":value,"column":column,
                "cell_kind":cell["kind"],**({"coordinate":cell["coordinate"]} if "coordinate" in cell else {})})
        answer.append({"location":dict(location),"observations":observations,"issues":sorted(row_issues),
                       "requires_review":True,"eligible_for_mapping":False})
    return answer,sorted(issues)


def inspect_invoice_lines_in_session(db,draft,docs,client_id):
        """Inspect the same draft and DB transaction used by a proposal or save."""
        evidence=inspect_sources_in_session(db,draft,docs,client_id)
        available={item["document_id"]:item["available"] for item in evidence["documents"]}
        candidates=[];documents=[];proofs=[];issues=set()
        for doc in docs:
            descriptor={"document_id":doc.id,"filename":doc.filename,"available":False}
            if not available.get(doc.id):
                documents.append({**descriptor,"issue":"line_source_unavailable"});proofs.append({"id":doc.id,"available":False});continue
            if (doc.doc_code or "").upper() not in {"INV","PROFORMA","OTHER"}:
                documents.append({**descriptor,"available":True,"issue":"not_invoice_source"});continue
            expected=METHODS.get(Path(doc.filename or "").suffix.lower())
            if not expected:
                documents.append({**descriptor,"available":True,"issue":"structured_rows_unavailable"});continue
            try:
                job=clean_job_for_path(db,packages.get_imap_storage_dir()/(doc.storage_key or ""),doc.sha256)
                if (job.client_id!=client_id or job.work_status!="COMPLETE" or not (job.draft_document_id==doc.id or
                    doc.inbound_message_attachment_id and job.inbound_attachment_id==doc.inbound_message_attachment_id)):
                    raise ValueError("owner")
                artifact=job.extraction
                if not isinstance(artifact,dict) or artifact.get("method")!=expected[0]:raise ValueError("method")
                artifact_sha=_digest(artifact)
                rows,limited=validate_structured_rows(artifact.get("structured_rows",[]),artifact.get("structured_rows_limited",False))
                if any(row["source"]["kind"]!=expected[1] for row in rows):raise ValueError("kind")
            except (ValueError,TypeError,OverflowError,OSError):
                documents.append({**descriptor,"issue":"structured_rows_invalid"});issues.add("structured_rows_invalid");continue
            proof={"document_id":doc.id,"ingest_id":job.id,"original_sha256":doc.sha256,"artifact_sha256":artifact_sha}
            proofs.append(proof)
            if limited:
                documents.append({**descriptor,"available":True,"issue":"structured_rows_limited"});issues.add("structured_rows_limited");continue
            lines,line_issues=row_observations(rows);issues.update(line_issues)
            if (doc.doc_code or "").upper()=="OTHER" and lines:issues.add("logical_document_boundaries_unverified")
            for line in lines:
                item={**line,"source":proof,"document_id":doc.id,"filename":doc.filename}
                description=next((cell for cell in line["observations"] if cell["field"]=="description"),None)
                item["description_transfer_available"]=(
                    (doc.doc_code or "").upper() in {"INV","PROFORMA"}
                    and description is not None and description["cell_kind"]=="literal"
                    and isinstance(description["value"],str)
                    and bool(description["value"].strip()) and len(description["value"])<=512
                )
                item["value_proposals"]=propose_line_values(item)
                item["candidate_id"]=_digest(item);candidates.append(item)
            documents.append({**descriptor,"available":True,"line_count":len(lines),"issue":None if rows else "structured_rows_unavailable"})
        if len(candidates)>MAX_LINES:
            candidates=[];issues.add("invoice_line_limit")
        return {"evidence_fingerprint":evidence["evidence_fingerprint"],
            "line_evidence_fingerprint":_digest({"evidence":evidence["evidence_fingerprint"],"proofs":proofs,"candidates":candidates,"documents":documents}),
            "candidates":candidates,"documents":documents,"issues":sorted(issues),"complete":False,
            "changed":False,"ready_for_submission":False}


def inspect_invoice_lines(draft_id,actor_id):
    with packages.SessionLocal() as db:
        draft,docs,client_id=packages._context(db,draft_id,actor_id)
        return inspect_invoice_lines_in_session(db,draft,docs,client_id)
