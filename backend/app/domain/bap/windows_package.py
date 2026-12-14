"""Offline Windows helper: no credentials, private keys, or automatic BAP submission."""
import hashlib
import json
from pathlib import Path


def add_windows_helper(archive, cert_req, inf_bytes, csr_bytes=None, certificate_bytes=None):
    subject = f'CN={cert_req.full_name}, G={cert_req.first_name}, SN={cert_req.last_name}'
    manifest = {
        'request_id': cert_req.id, 'full_name': cert_req.full_name,
        'email': cert_req.email, 'subject': subject,
        'inf_sha256': hashlib.sha256(inf_bytes).hexdigest(),
        'csr_sha256': hashlib.sha256(csr_bytes).hexdigest() if csr_bytes else None,
        'certificate_sha256': hashlib.sha256(certificate_bytes).hexdigest() if certificate_bytes else None,
    }
    archive.writestr('request.inf', inf_bytes)
    archive.writestr('request.json', json.dumps(manifest, ensure_ascii=False, indent=2).encode('utf-8'))
    script = Path(__file__).with_name('windows_helper.ps1').read_text(encoding='utf-8-sig')
    archive.writestr('WebAssessor.ps1', script.replace('\r\n', '\n').replace('\n', '\r\n').encode('utf-8-sig'))
    for filename, action in [('1_PARUOSTI.cmd', 'Prepare'), ('2_IDIEGTI.cmd', 'Install'), ('3_PATIKRINTI.cmd', 'Check')]:
        archive.writestr(filename, f'@echo off\r\npowershell.exe -NoProfile -File "%~dp0WebAssessor.ps1" -Action {action}\r\nset "result=%errorlevel%"\r\npause\r\nexit /b %result%\r\n')
    if csr_bytes:
        archive.writestr('request.csr', csr_bytes)
    if certificate_bytes:
        archive.writestr('certificate.cer', certificate_bytes)
    archive.writestr('README.txt', f'''WEB ASSESSOR — WINDOWS VARTOTOJO VEDLYS
Prašymas Nr. {cert_req.id}: {cert_req.full_name}

1. Išskleiskite VISĄ ZIP į atskirą aplanką. Nepaleiskite tiesiai ZIP viduje.
2. Naudokite savo įprastą Windows vartotoją. Nepaleiskite kaip kitas administratorius.
3. Jei CSR dar nėra, paleiskite 1_PARUOSTI.cmd. Jis naudoja request.inf ir sukuria request.csr.
   Jei CSR jau yra pakete, naujas raktas nekuriamas. Patikrinkite rodomą asmenį.
4. Pateikite request.csr muitinės BAP ir įkelkite tą patį CSR į Web Assessor.
   BAP: Profilis → Sertifikatai → Pridėti naują. Naujas nuolatinis sertifikatas panaikina senojo galiojimą.
5. BAP išduotą CRT / CER išsaugokite. Paleiskite 2_IDIEGTI.cmd ir pasirinkite failą, jei jo nėra pakete.
6. 3_PATIKRINTI.cmd pakartoja patikrą. Rezultatas: patikros-rezultatas.json.

Diegiama tik į CurrentUser\\My, per certreq -accept -user. Tikrinamas CSR parašas,
tapatybė, viešasis raktas, datos, Client Authentication paskirtis ir Windows grandinė / atšaukimas.
Jau įdiegtas sertifikatas atpažįstamas. Privatus raktas neeksportuojamas ir niekur nesiunčiamas.
PFX, slaptažodžiai, serverio prisijungimai ir CA šakniniai sertifikatai į paketą neįtraukiami.
Grandinei nepatvirtinus naujas diegimas sustabdomas; jau įdiegtas sertifikatas nekeičiamas.
Sėkminga vietinė patikra nėra muitinės paskyros teisių ar prisijungimo patvirtinimas.

Jei Windows blokuoja atsisiųstą scenarijų: patikrinkite, kad ZIP atsisiųstas iš jūsų Web Assessor.
ZIP Properties → Unblock → Apply, tada išskleiskite iš naujo. Įmonės AllSigned / grupės politikos
neapeikite: kreipkitės į administratorių dėl pasirašyto scenarijaus. Vedlys nekeičia ExecutionPolicy.
Kai įmonėje neleidžiami scenarijai, administratorius gali peržiūrėti WebAssessor.ps1.
Oficiali Microsoft komanda: certreq -accept -user "pilnas-kelias\\sertifikatas.crt".
Ją naudokite tik patikrinę, kad sertifikatas atitinka CSR tame pačiame kompiuteryje.
'''.encode('utf-8-sig'))
