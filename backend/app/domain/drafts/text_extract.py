from pathlib import Path
import hashlib
import json
import os
import re
import subprocess
import sys
from threading import BoundedSemaphore

from app.core.config import settings

_PDF_SLOTS = BoundedSemaphore(2)
PDF_TIMEOUT_SECONDS = 5
# PDF OCR can require multiple rendered pages. Keep this below the existing
# 120-second claim lease, allowing scanner/I/O/publication time (45 + 60 < 120).
DOCUMENT_PDF_TIMEOUT_SECONDS = 60
DOCUMENT_TIMEOUT_SECONDS = 30

_COORDINATE = re.compile(r"[A-Z]{1,3}[1-9][0-9]{0,6}\Z")
_WORD_PART = re.compile(r"word/(?:document\.xml|(?:header|footer)[^/]*\.xml)\Z")


def _positive_int(value: object, maximum: int) -> bool:
    return type(value) is int and 1 <= value <= maximum


def _column_letters(number: int) -> str:
    letters = ""
    while number:
        number, digit = divmod(number - 1, 26)
        letters = chr(65 + digit) + letters
    return letters


def validate_structured_rows(rows: object, limited: object) -> tuple[list[dict], bool]:
    """Validate the complete untrusted worker sidecar before persisting or reading it."""
    if type(limited) is not bool or type(rows) is not list or len(rows) > 200:
        raise ValueError("invalid_structured_rows")
    cell_count = char_count = 0
    for item in rows:
        if type(item) is not dict or set(item) != {"source", "cells", "structure_uncertain"}:
            raise ValueError("invalid_structured_row")
        source, cells = item["source"], item["cells"]
        if type(source) is not dict or type(cells) is not list or len(cells) > 40 or type(item["structure_uncertain"]) is not bool:
            raise ValueError("invalid_structured_row")
        kind = source.get("kind")
        if type(kind) is not str:
            raise ValueError("invalid_structured_source")
        if kind in {"xlsx", "xls"}:
            if set(source) != {"kind", "sheet", "row"} or item["structure_uncertain"]:
                raise ValueError("invalid_structured_source")
            if (type(source["sheet"]) is not str or not 0 < len(source["sheet"]) <= 255 or
                    not _positive_int(source["row"], 1_048_576 if kind == "xlsx" else 65_536)):
                raise ValueError("invalid_structured_source")
        elif kind == "docx":
            if set(source) != {"kind", "part", "table", "row"}:
                raise ValueError("invalid_structured_source")
            if (type(source["part"]) is not str or len(source["part"]) > 256 or
                    not _WORD_PART.fullmatch(source["part"]) or
                    not _positive_int(source["table"], 20_000) or not _positive_int(source["row"], 20_000)):
                raise ValueError("invalid_structured_source")
        else:
            raise ValueError("invalid_structured_source")
        cell_count += len(cells)
        if cell_count > 2_000:
            raise ValueError("invalid_structured_rows")
        for column, cell in enumerate(cells, 1):
            expected_keys = {"column", "text", "kind", "coordinate"} if kind == "xlsx" else {"column", "text", "kind"}
            if type(cell) is not dict or set(cell) != expected_keys or type(cell["column"]) is not int or cell["column"] != column:
                raise ValueError("invalid_structured_cell")
            if type(cell["text"]) is not str or len(cell["text"]) > 1_000:
                raise ValueError("invalid_structured_cell")
            if type(cell["kind"]) is not str:
                raise ValueError("invalid_structured_cell")
            if kind == "xlsx":
                if cell["kind"] not in {"literal", "formula_unresolved"}:
                    raise ValueError("invalid_structured_cell")
                coordinate = cell["coordinate"]
                if (type(coordinate) is not str or not _COORDINATE.fullmatch(coordinate) or
                        coordinate != f"{_column_letters(column)}{source['row']}"):
                    raise ValueError("invalid_structured_cell")
                if cell["kind"] == "formula_unresolved" and cell["text"]:
                    raise ValueError("invalid_structured_cell")
            elif cell["kind"] != ("cached_or_literal" if kind == "xls" else "literal"):
                raise ValueError("invalid_structured_cell")
            char_count += len(cell["text"])
            if char_count > 40_000:
                raise ValueError("invalid_structured_rows")
    return rows, limited


def validate_ocr_review(review: object, *, source_sha256: str, trusted_text: str) -> dict:
    """Review text is display-only and must never substitute trusted extraction."""
    if (type(trusted_text) is not str or type(review) is not dict or set(review) != {
            "version", "source_sha256", "text", "pages", "complete", "requires_review"}
            or type(review["version"]) is not int or review["version"] != 1
            or review["requires_review"] is not True or type(review["complete"]) is not bool
            or type(source_sha256) is not str or not re.fullmatch(r"[0-9a-f]{64}", source_sha256)
            or review["source_sha256"] != source_sha256
            or type(review["text"]) is not str or len(review["text"]) > 100_000
            or type(review["pages"]) is not list or not 1 <= len(review["pages"]) <= 20):
        raise ValueError("invalid_ocr_review")
    previous_end = -1
    all_available = True
    uncertain = False
    for number, page in enumerate(review["pages"], 1):
        if (type(page) is not dict or set(page) != {"page", "start", "end", "method",
                "mean_confidence", "minimum_confidence", "uncertain", "text_available"}
                or type(page["page"]) is not int or page["page"] != number
                or type(page["start"]) is not int or type(page["end"]) is not int
                or page["start"] != previous_end + 1
                or not page["start"] <= page["end"] <= len(review["text"])
                or type(page["method"]) is not str or page["method"] not in {"pdf_text", "tesseract_local"}
                or type(page["uncertain"]) is not bool or type(page["text_available"]) is not bool):
            raise ValueError("invalid_ocr_review_page")
        if number > 1 and review["text"][previous_end:page["start"]] != "\n":
            raise ValueError("invalid_ocr_review_separator")
        available = bool(review["text"][page["start"]:page["end"]].strip())
        if available != page["text_available"] or not available and not page["uncertain"]:
            raise ValueError("invalid_ocr_review_page")
        for field in ("mean_confidence", "minimum_confidence"):
            confidence = page[field]
            if confidence is not None and (type(confidence) is not int or not 0 <= confidence <= 100):
                raise ValueError("invalid_ocr_review_confidence")
        mean, minimum = page["mean_confidence"], page["minimum_confidence"]
        if page["method"] == "pdf_text":
            if mean is not None or minimum is not None or page["uncertain"]:
                raise ValueError("invalid_ocr_review_confidence")
        elif not page["uncertain"] and (mean is None or minimum is None or mean < 85 or minimum < 70):
            raise ValueError("invalid_ocr_review_confidence")
        previous_end = page["end"]
        all_available = all_available and available
        uncertain = uncertain or page["uncertain"]
    if (previous_end != len(review["text"]) or review["complete"] != all_available
            or (uncertain or not all_available) and trusted_text
            or trusted_text and trusted_text != review["text"]):
        raise ValueError("invalid_ocr_review_trust")
    return review


OCR_OPTION_KEYS = frozenset({'DOCUMENT_TESSDATA', 'DOCUMENT_OCR_LANG'})


def recheck_clean_layout(data, review, layout, *, ocr_options=None):
    """Independent crop evidence over verified bytes; immutable primary receipt."""
    from app.domain.document_register.layout_tables import validate_layout
    digest = hashlib.sha256(data).hexdigest()
    validate_layout(review, layout, source_sha256=digest)
    seed = json.dumps({'review': review, 'layout': layout}, ensure_ascii=True, allow_nan=False).encode('ascii')
    if len(seed) > 800_000 or len(seed) + len(data) + 4 > 25 * 1024 * 1024:
        raise ValueError('document_crop_seed_limit')
    options = {'env': {**os.environ, **validate_ocr_options(ocr_options)}} if ocr_options is not None else {}
    try:
        with _PDF_SLOTS:
            result = subprocess.run([sys.executable, str(Path(__file__).with_name('document_text_worker.py')), '.pdf-layout-crops'],
                input=len(seed).to_bytes(4, 'big') + seed + data, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                timeout=DOCUMENT_PDF_TIMEOUT_SECONDS, check=False,
                creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == 'win32' else 0, **options)
    except subprocess.TimeoutExpired:
        raise TimeoutError('document_crop_worker_timeout') from None
    if result.returncode or len(result.stdout) > 2_000_000:
        raise ValueError('document_crop_worker_unavailable')
    response = json.loads(result.stdout)
    if type(response) is not dict:
        raise ValueError('document_crop_receipt_invalid')
    candidate = response.get('layout_v1')
    if response.get('method') != 'exact_layout_crop_checks' or type(candidate) is not dict or 'crop_checks' not in candidate:
        raise ValueError('document_crop_receipt_unavailable')
    if {k:v for k,v in candidate.items() if k != 'crop_checks'} != {k:v for k,v in layout.items() if k != 'crop_checks'}:
        raise ValueError('document_crop_primary_changed')
    validate_layout(review, candidate, source_sha256=digest)
    return candidate


def validate_ocr_options(options):
    """Only public OCR settings; never accept arbitrary child environment keys."""
    if type(options) is not dict or not options or set(options) - OCR_OPTION_KEYS:
        raise ValueError('document_ocr_options_invalid')
    for key, value in options.items():
        if (type(value) is not str or not value or value != value.strip()
                or any(ord(char) < 32 or 127 <= ord(char) <= 159 for char in value)):
            raise ValueError('document_ocr_options_invalid')
        if key == 'DOCUMENT_TESSDATA':
            path = Path(value)
            if len(value) > 4096 or not path.is_absolute() or '..' in path.parts:
                raise ValueError('document_ocr_options_invalid')
        elif (len(value) > 128 or re.fullmatch(r'[a-z][a-z0-9_]{0,31}(?:\+[a-z][a-z0-9_]{0,31}){0,7}', value, re.ASCII) is None
              or len(set(value.split('+'))) != len(value.split('+'))):
            raise ValueError('document_ocr_options_invalid')
    return dict(options)



def _bounded_ocr_dependency_output(command):
    """Linux pipe capture:8192+1 bytes, one8s deadline, separate2s own cleanup."""
    import selectors
    import time
    if sys.platform != 'linux':
        return None, 'NEVER_STARTED_PLATFORM_UNSUPPORTED', 'PLATFORM_UNSUPPORTED'
    process = selector = None
    output = bytearray()
    cause = 'WORKER_PROTOCOL_UNAVAILABLE'
    closed = False
    deadline = time.monotonic() + 8
    try:
        process = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                   stderr=subprocess.DEVNULL, bufsize=0, close_fds=True)
        os.set_blocking(process.stdout.fileno(), False)
        selector = selectors.DefaultSelector()
        selector.register(process.stdout, selectors.EVENT_READ)
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                cause = 'WORKER_TIMEOUT'
                break
            if not selector.select(remaining):
                cause = 'WORKER_TIMEOUT'
                break
            try:
                chunk = os.read(process.stdout.fileno(), 8193 - len(output))
            except BlockingIOError:
                continue
            if chunk:
                output.extend(chunk)
                if len(output) > 8192:
                    cause = 'WORKER_STDOUT_LIMIT'
                    break
            else:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    cause = 'WORKER_TIMEOUT'
                    break
                try:
                    code = process.wait(timeout=remaining)
                except subprocess.TimeoutExpired:
                    cause = 'WORKER_TIMEOUT'
                    break
                cause = None if code == 0 else 'WORKER_EXIT_HOLD'
                break
    except Exception:
        cause = 'WORKER_PROTOCOL_UNAVAILABLE'
    finally:
        cleanup_deadline = time.monotonic() + 2
        if process is not None:
            try:
                if process.poll() is None:
                    process.kill()
                process.wait(timeout=max(0.001, cleanup_deadline - time.monotonic()))
                closed = process.poll() is not None
            except Exception:
                closed = False
        if selector is not None:
            try:
                selector.close()
            except Exception:
                closed = False
        if process is not None and process.stdout is not None:
            try:
                process.stdout.close()
            except Exception:
                closed = False
    if not closed:
        return None, 'OWN_CAPTURE_CLOSURE_UNPROVEN', 'WORKER_CAPTURE_CLOSURE_UNPROVEN'
    if cause is not None:
        state = 'TIMED_OUT_REAPED' if cause == 'WORKER_TIMEOUT' else 'OUTPUT_LIMIT_REAPED' if cause == 'WORKER_STDOUT_LIMIT' else 'FAILED_CAPTURE_REAPED'
        return None, state, cause
    return bytes(output), 'FINISHED_REAPED', None


# Explicit normal-API dependency inspection; no worker is started by default.
def inspect_ocr_dependencies():
    """Bounded normal worker/config context, without a document, env dump or OCR."""
    import re
    state = 'UNKNOWN_UNTIL_RUN_RETURNS'
    result = None
    reason = 'WORKER_PROTOCOL_UNAVAILABLE'
    try:
        worker = Path(__file__).with_name('document_text_worker.py')
        raw, state, capture_reason = _bounded_ocr_dependency_output([sys.executable, str(worker), '--dependency-metadata'])
        if capture_reason is not None:
            return {'schema':'DOCUMENT_OCR_DEPENDENCY_READ_V1','status':'HOLD','reason':capture_reason,
                    'metadata':None,'worker_state':state,
                    'own_child_closed':state in {'TIMED_OUT_REAPED','OUTPUT_LIMIT_REAPED','FAILED_CAPTURE_REAPED','NEVER_STARTED_PLATFORM_UNSUPPORTED'},
                    'document_IO':False,'model_initialization':False}
        if type(raw) is not bytes or len(raw) > 8192:
            raise ValueError('metadata_protocol')
        def unique(pairs):
            value = {}
            for key, item in pairs:
                if key in value:
                    raise ValueError('metadata_protocol')
                value[key] = item
            return value
        value = json.loads(raw, object_pairs_hook=unique)
        keys = {'schema','status','reason','configured_public_path','configured_languages','engine',
                'models','model_directory_CAS','fd_cleanup_complete','document_IO','model_initialization'}
        if type(value) is not dict or set(value) != keys:
            raise ValueError('metadata_protocol')
        reasons = {'DOCUMENTED_REFERENCE_MATCH','UNAVAILABLE','ENGINE_MODULE_UNAVAILABLE',
                   'ENGINE_VERSION_UNAVAILABLE','FD_CLEANUP_UNPROVEN','CONFIGURED_PATH_OUTSIDE_PUBLIC_RELEASE_ROOT',
                   'CONFIGURED_PATH_INVALID','PUBLIC_ROOT_OWNER_OR_MODE_HOLD','MODEL_IDENTITY_OR_SIZE_HOLD',
                   'MODEL_SIZE_HOLD','MODEL_CURRENT_CAS_HOLD','CONFIGURED_PATH_MISSING_OR_INVALID',
                   'CONFIGURED_LANGUAGE_INVALID','CONFIGURED_LANGUAGE_PROFILE_UNREVIEWED','PLATFORM_UNSUPPORTED',
                   'MODEL_DIRECTORY_CURRENT_CAS_HOLD','DOCUMENTED_MODEL_REFERENCE_DIFFERS',
                   'EXACT_CONFIGURED_MODEL_PATH_UNAVAILABLE','EXACT_CONFIGURED_MODEL_ACCESS_DENIED',
                   'DEPENDENCY_METADATA_UNAVAILABLE'}
        if (value['schema'] != 'DOCUMENT_OCR_DEPENDENCY_METADATA_V1'
                or value['status'] not in {'HOLD','MATCHES_DOCUMENTED_DEPENDENCIES_METADATA_ONLY'}
                or value['reason'] not in reasons
                or value['document_IO'] is not False or value['model_initialization'] is not False
                or value['fd_cleanup_complete'] is not True or type(value['model_directory_CAS']) is not bool):
            raise ValueError('metadata_protocol')
        if value['configured_public_path'] is not None and (type(value['configured_public_path']) is not str or re.fullmatch(
                r'/srv/assessor/(?:test-releases|preparation-releases)/[A-Za-z0-9][A-Za-z0-9._-]{0,127}/tessdata', value['configured_public_path']) is None):
            raise ValueError('metadata_protocol')
        if value['configured_languages'] is not None and (type(value['configured_languages']) is not str or re.fullmatch(
                r'[a-z][a-z0-9_]{0,31}(?:\+[a-z][a-z0-9_]{0,31}){0,7}', value['configured_languages']) is None):
            raise ValueError('metadata_protocol')
        engine = value['engine']
        if engine is not None and (type(engine) is not dict or set(engine) != {'module_present','package_version','native_version'}
                or engine['module_present'] is not True
                or type(engine['package_version']) is not str or re.fullmatch(r'[0-9][0-9A-Za-z.+_-]{0,63}', engine['package_version']) is None
                or type(engine['native_version']) is not str or re.fullmatch(r'[0-9]+(?:\.[0-9]+){1,3}', engine['native_version']) is None):
            raise ValueError('metadata_protocol')
        models = value['models']
        if type(models) is not list or len(models) not in (0, 2):
            raise ValueError('metadata_protocol')
        for index, item in enumerate(models):
            if (type(item) is not dict or set(item) != {'language','bytes','sha256','reference_match','current_CAS'}
                    or item['language'] != ('eng','lit')[index]
                    or type(item['bytes']) is not int or not 0 < item['bytes'] <= 64*1024*1024
                    or type(item['sha256']) is not str or re.fullmatch('[0-9a-f]{64}', item['sha256']) is None
                    or type(item['reference_match']) is not bool or item['current_CAS'] is not True):
                raise ValueError('metadata_protocol')
            reference = {'eng':'7d4322bd2a7749724879683fc3912cb542f19906c83bcc1a52132556427170b2',
                         'lit':'1e383df5b055583bc01cb5764ecdf74c540753f2cb3f8205e7105361da4bc989'}
            if item['reference_match'] is not (item['sha256'] == reference[item['language']]):
                raise ValueError('metadata_protocol')
        if value['status'] == 'MATCHES_DOCUMENTED_DEPENDENCIES_METADATA_ONLY' and (
                value['reason'] != 'DOCUMENTED_REFERENCE_MATCH' or value['configured_languages'] != 'eng+lit'
                or value['configured_public_path'] is None or engine is None or len(models) != 2
                or value['model_directory_CAS'] is not True or not all(item['reference_match'] is True for item in models)):
            raise ValueError('metadata_protocol')
        result, reason = value, value['reason']
    except subprocess.TimeoutExpired:
        # subprocess.run kills and communicates/waits its own child before raising.
        state, reason = 'TIMED_OUT_REAPED', 'WORKER_TIMEOUT'
    except Exception:
        # Never echo exception, stderr, other config or unvalidated worker bytes.
        pass
    return {'schema':'DOCUMENT_OCR_DEPENDENCY_READ_V1','status':result['status'] if result else 'HOLD',
            'reason':reason,'metadata':result,'worker_state':state,
            'own_child_closed':state in {'FINISHED_REAPED','TIMED_OUT_REAPED'},
            'document_IO':False,'model_initialization':False}


def extract_clean_document(data: bytes, filename: str, mime: str, *, artifact_directory: Path | None = None,
                           ocr_options: dict | None = None, execution_receipt: dict | None = None) -> dict:
    """Worker-only adapter. Caller must have scanned this exact byte snapshot."""
    try:
        command = [sys.executable, str(Path(__file__).with_name("document_text_worker.py")), Path(filename).suffix.lower()]
        timeout = (DOCUMENT_PDF_TIMEOUT_SECONDS if Path(filename).suffix.lower() == ".pdf"
                   else DOCUMENT_TIMEOUT_SECONDS)
        if artifact_directory is not None:
            artifact_directory.mkdir(parents=True, exist_ok=True, mode=0o700)
            command.append(str(artifact_directory))
        subprocess_options = {}
        if ocr_options is not None and execution_receipt is None:
            # A private per-call copy avoids cross-request races. None leaves
            # the existing producer's implicit environment inheritance intact.
            subprocess_options['env'] = {**os.environ, **validate_ocr_options(ocr_options)}
        if execution_receipt is None:
            result = subprocess.run(command,
                                    input=data, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                    timeout=timeout, check=False,
                                    creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0,
                                    **subprocess_options)
        else:
            from app.domain.drafts.working_text_transport import run_owned
            public_options=validate_ocr_options(ocr_options)
            command=[sys.executable,'-I','-B',*command[1:]]
            result=run_owned(command,data,timeout,public_options,execution_receipt)
        if result.returncode or len(result.stdout) > 2_000_000:
            raise ValueError("document_worker_failed")
        payload = json.loads(result.stdout)
        if type(payload) is not dict or not isinstance(payload.get("text"), str) or len(payload["text"]) > 100_000:
            raise ValueError("invalid_document_result")
        rows, limited = validate_structured_rows(payload.get("structured_rows", []),
                                                 payload.get("structured_rows_limited", False))
        suffix = Path(filename).suffix.lower()
        if any(row["source"]["kind"] != suffix.lstrip(".") for row in rows):
            raise ValueError("invalid_document_result")
        payload["structured_rows"] = rows
        payload["structured_rows_limited"] = limited
        if "review" in payload:
            payload["review"] = validate_ocr_review(payload["review"],
                source_sha256=hashlib.sha256(data).hexdigest(), trusted_text=payload["text"])
        return payload
    except subprocess.TimeoutExpired:
        # Only an actual subprocess timeout is retryable. Malformed results,
        # unavailable executables or model/config errors must not create loops.
        return {"text": "", "warnings": ["document_worker_failed: Dokumento saugiai nuskaityti nepavyko arba viršyta laiko riba."],
                "method": "unavailable", "locations": [], "structured_rows": [], "structured_rows_limited": False,
                "failure_code": "document_worker_timeout"}
    except (OSError, ValueError):
        return {"text": "", "warnings": ["document_worker_failed: Dokumento saugiai nuskaityti nepavyko arba viršyta laiko riba."],
                "method": "unavailable", "locations": [], "structured_rows": [], "structured_rows_limited": False}


def is_pdf_file(path: Path, mime_type: str | None) -> bool:
    return _normalize_mime(mime_type).split(";")[0] == "application/pdf" or path.suffix.lower() == ".pdf"


def _clean_pdf_digest(path: Path) -> str | None:
    """Fail closed: no trusted antivirus verdict store exists yet.

    A future scanner adapter must return the CLEAN verdict's SHA256 for these
    exact bytes. Never take a verdict from request data, filename or metadata.
    Synthetic tests replace this adapter; there is deliberately no runtime flag.
    """
    return None


def _extract_pdf(path: Path, max_bytes: int) -> tuple[str, list[str]]:
    clean_digest = _clean_pdf_digest(path)
    if not clean_digest:
        return "", ["pdf_scan_required: Reikalingas antivirusinis CLEAN patvirtinimas; PDF nenuskaitytas."]
    if not _PDF_SLOTS.acquire(blocking=False):
        return "", ["pdf_busy: PDF apdorojimas užimtas; bandykite vėliau."]
    try:
        # Read once, bounded, then send the verified snapshot (never reopen in worker).
        with path.open("rb") as source:
            data = source.read(max_bytes + 1)
        if len(data) > max_bytes:
            return "", ["text_extraction_skipped_size_limit"]
        if hashlib.sha256(data).hexdigest() != clean_digest:
            return "", ["pdf_scan_digest_mismatch: Failas neatitinka CLEAN patikros."]
        worker = Path(__file__).with_name("pdf_text_worker.py")
        result = subprocess.run(
            [sys.executable, str(worker)], input=data, stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL, timeout=PDF_TIMEOUT_SECONDS,
            creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0,
            check=False,
        )
        if result.returncode or len(result.stdout) > 700_000:
            return "", ["pdf_worker_failed: PDF apdorojimas nutrauktas dėl klaidos arba resursų ribos."]
        payload = json.loads(result.stdout)
        if not isinstance(payload, dict) or not isinstance(payload.get("text"), str) or not isinstance(payload.get("warnings"), list):
            raise ValueError("invalid_pdf_worker_result")
        if len(payload["text"]) > 100_000 or not all(isinstance(warning, str) for warning in payload["warnings"]):
            raise ValueError("invalid_pdf_worker_result")
        return payload["text"], payload["warnings"]
    except subprocess.TimeoutExpired:
        return "", ["pdf_timeout: Viršyta PDF apdorojimo laiko riba."]
    except (OSError, ValueError, KeyError):
        return "", ["pdf_worker_failed: PDF nuskaityti nepavyko."]
    finally:
        _PDF_SLOTS.release()


def _normalize_mime(value: str | None) -> str:
    return (value or "").strip().lower()


def _read_utf8_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return ""


def extract_text_from_file(
    *,
    absolute_path: Path,
    mime_type: str | None,
    size_bytes: int | None = None,
) -> tuple[str, list[str]]:
    warnings: list[str] = []

    if not absolute_path.exists() or not absolute_path.is_file():
        return "", ["text_file_missing"]

    max_bytes = int(settings.DRAFT_TEXT_EXTRACT_MAX_BYTES)
    # Stored size is informational; never let stale/untrusted metadata bypass a limit.
    effective_size = absolute_path.stat().st_size
    if effective_size > max_bytes:
        return "", ["text_extraction_skipped_size_limit"]

    normalized_mime = _normalize_mime(mime_type)
    suffix = absolute_path.suffix.lower()

    is_text_plain = normalized_mime.startswith("text/plain") or suffix == ".txt"
    is_json = normalized_mime.startswith("application/json") or suffix == ".json"
    is_csv = normalized_mime.startswith("text/csv") or suffix == ".csv"
    is_pdf = is_pdf_file(absolute_path, mime_type)

    if is_pdf:
        return _extract_pdf(absolute_path, max_bytes)
    if is_text_plain or is_json or is_csv:
        text = _read_utf8_text(absolute_path)
        return text, warnings
    return "", ["text_extraction_unsupported_mime"]
