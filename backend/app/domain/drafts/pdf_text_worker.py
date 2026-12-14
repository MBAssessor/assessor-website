"""Bounded, disposable PDF reader. stdin bytes are data, never instructions.

No database, application settings, network, OCR, scripts or embedded files.
Called only after the parent verifies the trusted CLEAN digest.
"""
import io
import json
import logging
import os
import sys

MAX_BYTES = 5 * 1024 * 1024
MAX_PAGES = 20
MAX_STREAM_BYTES = 1024 * 1024
MAX_TOTAL_STREAM_BYTES = 4 * 1024 * 1024
MAX_TEXT_CHARS = 100_000
MEMORY_BYTES = 256 * 1024 * 1024


def _limit_memory(memory_bytes=MEMORY_BYTES):
    if os.name != "nt":
        import resource
        resource.setrlimit(resource.RLIMIT_AS, (memory_bytes, memory_bytes))
        return None
    # Apply a Windows Job process-memory limit before importing/parsing pypdf.
    import ctypes as c
    from ctypes import wintypes as w

    class Basic(c.Structure):
        _fields_ = [("per_process", c.c_int64), ("per_job", c.c_int64),
                    ("flags", w.DWORD), ("minimum", c.c_size_t), ("maximum", c.c_size_t),
                    ("active", w.DWORD), ("affinity", c.c_size_t),
                    ("priority", w.DWORD), ("scheduling", w.DWORD)]

    class IO(c.Structure):
        _fields_ = [(name, c.c_uint64) for name in ("read_ops", "write_ops", "other_ops", "read", "write", "other")]

    class Extended(c.Structure):
        _fields_ = [("basic", Basic), ("io", IO), ("process_memory", c.c_size_t),
                    ("job_memory", c.c_size_t), ("peak_process", c.c_size_t), ("peak_job", c.c_size_t)]

    kernel = c.WinDLL("kernel32", use_last_error=True)
    kernel.CreateJobObjectW.argtypes = [c.c_void_p, w.LPCWSTR]
    kernel.CreateJobObjectW.restype = w.HANDLE
    kernel.SetInformationJobObject.argtypes = [w.HANDLE, c.c_int, c.c_void_p, w.DWORD]
    kernel.AssignProcessToJobObject.argtypes = [w.HANDLE, w.HANDLE]
    kernel.GetCurrentProcess.restype = w.HANDLE
    job = kernel.CreateJobObjectW(None, None)
    limits = Extended()
    limits.basic.flags = 0x100  # JOB_OBJECT_LIMIT_PROCESS_MEMORY
    limits.process_memory = memory_bytes
    if not job or not kernel.SetInformationJobObject(job, 9, c.byref(limits), c.sizeof(limits)):
        raise OSError("memory_limit_unavailable")
    if not kernel.AssignProcessToJobObject(job, kernel.GetCurrentProcess()):
        raise OSError("memory_limit_unavailable")
    return job  # keep handle alive until process exit


def extract(data: bytes, *, include_pages=False) -> dict:
    from pypdf import PdfReader
    if len(data) > MAX_BYTES:
        return _failure("pdf_size_limit", "Viršyta PDF dydžio riba.")
    reader = PdfReader(io.BytesIO(data), strict=True)
    if reader.is_encrypted:
        return _failure("pdf_encrypted", "Užšifruotas PDF nepalaikomas; reikia nešifruoto originalo.")
    if len(reader.pages) > MAX_PAGES:
        return _failure("pdf_page_limit", "PDF turi daugiau nei 20 puslapių.")
    chunks = []
    stream_bytes = 0
    text_chars = 0
    blank_pages = False
    for page in reader.pages:
        content = page.get_contents()
        length = len(content.get_data()) if content is not None else 0
        stream_bytes += length
        if length > MAX_STREAM_BYTES or stream_bytes > MAX_TOTAL_STREAM_BYTES:
            return _failure("pdf_stream_limit", "Viršyta PDF išskleisto turinio riba.")
        text = page.extract_text() or ""
        text_chars += len(text)
        if text_chars > MAX_TEXT_CHARS:
            return _failure("pdf_text_limit", "Viršyta PDF teksto riba.")
        blank_pages |= not bool(text.strip())
        chunks.append(text)
    # Never offer a partial invoice from a mixed text/image document.
    if not chunks or blank_pages:
        result = _failure("pdf_no_text_layer", "PDF puslapyje nėra tekstinio sluoksnio; reikalingas OCR.")
    else:
        result = {"text": "\n".join(chunks), "warnings": []}
    if include_pages:
        result["pages"] = chunks
    return result


def _failure(code, message):
    return {"text": "", "warnings": [f"{code}: {message}"]}


if __name__ == "__main__":
    logging.disable(logging.CRITICAL)
    try:
        job = _limit_memory()
        result = extract(sys.stdin.buffer.read(MAX_BYTES + 1))
    except ImportError:
        result = _failure("pdf_dependency_missing", "PDF biblioteka neįdiegta.")
    except MemoryError:
        result = _failure("pdf_memory_limit", "Viršyta PDF atminties riba.")
    except Exception:
        result = _failure("pdf_invalid", "PDF sugadintas, nepalaikomas arba saugios aplinkos paruošti nepavyko.")
    sys.stdout.buffer.write(json.dumps(result, ensure_ascii=True).encode("ascii"))
