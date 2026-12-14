from __future__ import annotations


SOAP_ENV_NS = "http://schemas.xmlsoap.org/soap/envelope/"


def build_soap_envelope(body_xml: str) -> str:
    payload = str(body_xml or "").strip()
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        f'<soapenv:Envelope xmlns:soapenv="{SOAP_ENV_NS}">'
        "<soapenv:Header/>"
        f"<soapenv:Body>{payload}</soapenv:Body>"
        "</soapenv:Envelope>"
    )

