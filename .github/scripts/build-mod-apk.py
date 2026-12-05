import os, sys, struct, zipfile, hashlib, secrets, datetime, json
from cryptography import x509
from cryptography.x509.oid import NameOID
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa, padding
from cryptography.hazmat.primitives.serialization import pkcs12

SRC = os.environ.get('SRC_APK', 'cobalt-arm.apk')
OUT = os.environ.get('OUT_APK', 'TizenTube-2.0.4-SponsorBlock-Updated.apk')
KEY_OUT = os.environ.get('KEY_OUT', '/tmp/TizenTube-2.0.4-SigningKey.p12')
KEY_PASSWORD = os.environ.get('KEY_PASSWORD', 'CI-only-ephemeral-key')
OLD_PKG = 'io.gh.reisxd.tizentube.cobalt'
NEW_PKG = 'io.gh.reisxd.tizentube.cobalt.mod'
OLD_URL = b'https://cdn.jsdelivr.net/npm/@foxreis/tizentube/dist/userScript.js'
NEW_URL = b'https://cdn.jsdelivr.net/gh/sharkmantv/TizenTubeCobalt@mainxx/u.js'
ALIGN = 16384
PAD_BLOCK_ID = 0x42726577
V2_BLOCK_ID = 0x7109871A
SIG_ALG_RSA_PKCS1_SHA256 = 0x0103

assert len(OLD_URL) == len(NEW_URL), (len(OLD_URL), len(NEW_URL))

def u16(b, o): return struct.unpack_from('<H', b, o)[0]
def u32(b, o): return struct.unpack_from('<I', b, o)[0]
def lp(x): return struct.pack('<I', len(x)) + x

def decode_len16(b, off):
    n = u16(b, off)
    if n & 0x8000:
        return ((n & 0x7fff) << 16) | u16(b, off + 2), 4
    return n, 2

def parse_string_pool(chunk):
    typ, hsz, csz = struct.unpack_from('<HHI', chunk, 0)
    if typ != 1 or hsz != 28 or csz != len(chunk):
        raise ValueError('Unexpected string pool header')
    sc, stc, flags, strings_start, styles_start = struct.unpack_from('<IIIII', chunk, 8)
    if flags & 0x100:
        raise ValueError('Expected UTF-16 string pool')
    offsets = [u32(chunk, hsz + i * 4) for i in range(sc)]
    strings = []
    for rel in offsets:
        p = strings_start + rel
        n, nlen = decode_len16(chunk, p)
        p += nlen
        raw = chunk[p:p + n * 2]
        if len(raw) != n * 2:
            raise ValueError('Truncated UTF-16 string')
        strings.append(raw.decode('utf-16le'))
    return strings, sc, stc, flags

def encode_len16(n):
    if n < 0x8000:
        return struct.pack('<H', n)
    if n > 0x7fffffff:
        raise ValueError('String too long')
    return struct.pack('<HH', 0x8000 | (n >> 16), n & 0xffff)

def build_string_pool(strings):
    data = bytearray()
    offsets = []
    for s in strings:
        offsets.append(len(data))
        raw = s.encode('utf-16le')
        units = len(raw) // 2
        data += encode_len16(units)
        data += raw
        data += b'\x00\x00'
        while len(data) % 4:
            data.append(0)
    header_size = 28
    strings_start = header_size + 4 * len(strings)
    chunk_size = strings_start + len(data)
    header = struct.pack('<HHI', 1, header_size, chunk_size)
    header += struct.pack('<IIIII', len(strings), 0, 0, strings_start, 0)
    header += b''.join(struct.pack('<I', x) for x in offsets)
    out = header + data
    if len(out) != chunk_size:
        raise ValueError('String pool size mismatch')
    return out

def parse_axml(raw):
    if u16(raw, 0) != 3 or u32(raw, 4) != len(raw):
        raise ValueError('Invalid binary XML header')
    off = 8
    strings = None
    out = []
    while off < len(raw):
        typ, hsz, csz = struct.unpack_from('<HHI', raw, off)
        if csz < hsz or off + csz > len(raw):
            raise ValueError('Invalid XML chunk size')
        chunk = raw[off:off + csz]
        if typ == 1:
            strings, _, _, _ = parse_string_pool(chunk)
        elif typ == 0x0102:
            if strings is None:
                raise ValueError('XML element before string pool')
            line = u32(chunk, 8)
            name_idx = u32(chunk, 20)
            elem = strings[name_idx] if name_idx < len(strings) else None
            attr_start = u16(chunk, 24)
            attr_size = u16(chunk, 26)
            attr_count = u16(chunk, 28)
            base = 16 + attr_start
            attrs = []
            for j in range(attr_count):
                a = base + j * attr_size
                ns, aname, raw_value = struct.unpack_from('<III', chunk, a)
                vsize, vres0, vtype = struct.unpack_from('<HBB', chunk, a + 12)
                vdata = u32(chunk, a + 16)
                aname_s = strings[aname] if aname < len(strings) else None
                raw_s = strings[raw_value] if raw_value != 0xffffffff and raw_value < len(strings) else None
                value = strings[vdata] if vtype == 3 and vdata < len(strings) else vdata
                attrs.append((aname_s, raw_s, vtype, vdata, value))
            out.append((elem, attrs, line))
        off += csz
    if off != len(raw) or strings is None:
        raise ValueError('Malformed binary XML')
    return strings, out

def rebuild_manifest(raw):
    if u16(raw, 0) != 3:
        raise ValueError('Not binary Android XML')
    total = u32(raw, 4)
    if total != len(raw):
        raise ValueError('Manifest total size mismatch')
    off = 8
    chunks = []
    strings = None
    while off < len(raw):
        typ, hsz, csz = struct.unpack_from('<HHI', raw, off)
        chunk = bytearray(raw[off:off + csz])
        if typ == 1:
            strings, _, _, _ = parse_string_pool(chunk)
            repl = {
                OLD_PKG: NEW_PKG,
                OLD_PKG + '.fileprovider': NEW_PKG + '.fileprovider',
                '2.0.3': '2.0.4',
                'TizenTube': 'TizenTube Mod',
            }
            strings = [repl.get(s, s) for s in strings]
            chunk = bytearray(build_string_pool(strings))
        elif typ == 0x0102:
            if strings is None:
                raise ValueError('Start element before string pool')
            name_idx = u32(chunk, 20)
            elem_name = strings[name_idx] if name_idx < len(strings) else None
            if elem_name == 'manifest':
                attr_start = u16(chunk, 24)
                attr_size = u16(chunk, 26)
                attr_count = u16(chunk, 28)
                base = 16 + attr_start
                for i in range(attr_count):
                    a = base + i * attr_size
                    attr_name_idx = u32(chunk, a + 4)
                    attr_name = strings[attr_name_idx] if attr_name_idx < len(strings) else None
                    if attr_name == 'versionCode':
                        struct.pack_into('<I', chunk, a + 16, 204)
        chunks.append(bytes(chunk))
        off += csz
    if off != len(raw) or strings is None:
        raise ValueError('Malformed manifest chunks')
    out = bytearray(raw[:8] + b''.join(chunks))
    struct.pack_into('<I', out, 4, len(out))
    return bytes(out)

def patch_resources(raw):
    out = bytearray(raw)
    typ, hsz, total = struct.unpack_from('<HHI', out, 0)
    if typ != 2 or total != len(out):
        raise ValueError('Unexpected resources.arsc header')
    off = hsz
    found = 0
    while off < total:
        ctyp, chsz, csz = struct.unpack_from('<HHI', out, off)
        if ctyp == 0x0200:
            name_bytes = NEW_PKG.encode('utf-16le') + b'\x00\x00'
            if len(name_bytes) > 256:
                raise ValueError('Package name too long for ARSC header')
            out[off + 12:off + 12 + 256] = name_bytes.ljust(256, b'\x00')
            found += 1
        off += csz
    if off != total or found != 1:
        raise ValueError(f'Expected one resource package, found {found}')
    return bytes(out)

def make_align_extra(current_offset, filename, alignment):
    fn = filename.encode('utf-8')
    pad = (-(current_offset + 30 + len(fn) + 4)) % alignment
    if pad > 0xffff:
        raise ValueError('Alignment extra field too large')
    return struct.pack('<HH', 0xD935, pad) + (b'\x00' * pad)

def build_unsigned_zip():
    with zipfile.ZipFile(SRC, 'r') as zin:
        infos = zin.infolist()
        contents = {}
        for info in infos:
            data = zin.read(info.filename)
            if info.filename == 'AndroidManifest.xml':
                data = rebuild_manifest(data)
            elif info.filename == 'resources.arsc':
                data = patch_resources(data)
            elif info.filename == 'lib/armeabi-v7a/libchrobalt.so':
                count = data.count(OLD_URL)
                if count != 2:
                    raise ValueError(f'Expected two TizenTube userscript URL references, found {count}')
                data = data.replace(OLD_URL, NEW_URL)
            contents[info.filename] = data
        with zipfile.ZipFile(OUT + '.unsigned', 'w', allowZip64=True) as zout:
            zout.comment = b''
            for info in infos:
                data = contents[info.filename]
                zi = zipfile.ZipInfo(info.filename, info.date_time)
                zi.compress_type = info.compress_type
                zi.create_system = info.create_system
                zi.external_attr = info.external_attr
                zi.internal_attr = info.internal_attr
                zi.comment = info.comment
                zi.flag_bits = 0
                zi.extra = b''
                if zi.compress_type == zipfile.ZIP_STORED:
                    if zi.filename.startswith('lib/') and zi.filename.endswith('.so'):
                        zi.extra = make_align_extra(zout.fp.tell(), zi.filename, ALIGN)
                    elif zi.filename == 'resources.arsc':
                        zi.extra = make_align_extra(zout.fp.tell(), zi.filename, 4096)
                    else:
                        zi.extra = make_align_extra(zout.fp.tell(), zi.filename, 4)
                zout.writestr(zi, data, compress_type=zi.compress_type, compresslevel=9)
            pad_name = 'META-INF/.apk-align'
            before = zout.fp.tell()
            zi = zipfile.ZipInfo(pad_name, (2026, 12, 5, 0, 0, 0))
            zi.compress_type = zipfile.ZIP_STORED
            zi.create_system = 3
            zi.external_attr = 0o100644 << 16
            zi.flag_bits = 0
            zi.extra = make_align_extra(before, pad_name, 4)
            pad_len = (-(before + 30 + len(pad_name.encode('utf-8')) + len(zi.extra))) % ALIGN
            zout.writestr(zi, b'\x00' * pad_len, compress_type=zipfile.ZIP_STORED)
            pre_cd = zout.fp.tell()
            if pre_cd % ALIGN != 0:
                raise ValueError(f'Unsigned central directory offset not aligned: {pre_cd}')
    return pre_cd

def make_signing_key():
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([
        x509.NameAttribute(NameOID.COUNTRY_NAME, 'GB'),
        x509.NameAttribute(NameOID.ORGANIZATION_NAME, 'TizenTube Mod'),
        x509.NameAttribute(NameOID.COMMON_NAME, 'TizenTube Mod Local Signing'),
    ])
    now = datetime.datetime.now(datetime.timezone.utc)
    cert = (x509.CertificateBuilder()
        .subject_name(name).issuer_name(name).public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(minutes=5))
        .not_valid_after(now + datetime.timedelta(days=3650))
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .add_extension(x509.KeyUsage(digital_signature=True, content_commitment=False,
            key_encipherment=False, data_encipherment=False, key_agreement=False,
            key_cert_sign=False, crl_sign=False, encipher_only=None, decipher_only=None), critical=True)
        .sign(key, hashes.SHA256()))
    p12 = pkcs12.serialize_key_and_certificates(
        b'TizenTube Mod', key, cert, None,
        serialization.BestAvailableEncryption(KEY_PASSWORD.encode('utf-8')))
    with open(KEY_OUT, 'wb') as f:
        f.write(p12)
    return key, cert

def apk_v2_content_digest(unsigned, pre_cd, eocd_off):
    section1 = unsigned[:pre_cd]
    section2 = unsigned[pre_cd:eocd_off]
    section3 = bytearray(unsigned[eocd_off:])
    struct.pack_into('<I', section3, 16, pre_cd)
    chunks = []
    for section in (section1, section2, bytes(section3)):
        for i in range(0, len(section), 1024 * 1024):
            chunk = section[i:i + 1024 * 1024]
            chunks.append(hashlib.sha256(b'\xA5' + struct.pack('<I', len(chunk)) + chunk).digest())
    return hashlib.sha256(b'\x5A' + struct.pack('<I', len(chunks)) + b''.join(chunks)).digest()

def build_v2_signing_block(unsigned, pre_cd, key, cert, block_total=ALIGN):
    eocd_off = unsigned.rfind(b'PK\x05\x06')
    if eocd_off < 0:
        raise ValueError('EOCD not found')
    if struct.unpack_from('<I', unsigned, eocd_off + 16)[0] != pre_cd:
        raise ValueError('EOCD central directory offset does not match')
    if pre_cd % ALIGN != 0:
        raise ValueError('Signing block start is not page aligned')
    digest = apk_v2_content_digest(unsigned, pre_cd, eocd_off)
    cert_der = cert.public_bytes(serialization.Encoding.DER)
    public_key = key.public_key().public_bytes(
        serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
    digest_record = struct.pack('<I', SIG_ALG_RSA_PKCS1_SHA256) + lp(digest)
    digests = lp(digest_record)
    certificates = lp(cert_der)
    additional_attributes = b''
    signed_data = lp(digests) + lp(certificates) + lp(additional_attributes)
    signature = key.sign(signed_data, padding.PKCS1v15(), hashes.SHA256())
    signature_record = struct.pack('<I', SIG_ALG_RSA_PKCS1_SHA256) + lp(signature)
    signatures = lp(signature_record)
    signer = lp(signed_data) + lp(signatures) + lp(public_key)
    signers = lp(signer)
    v2_value = lp(signers)
    v2_pair_len = 4 + len(v2_value)
    pad_pair_len = block_total - 48 - v2_pair_len
    if pad_pair_len < 4:
        raise ValueError('Not enough room for alignment padding pair')
    pad_value = b'\x00' * (pad_pair_len - 4)
    v2_pair = struct.pack('<Q', v2_pair_len) + struct.pack('<I', V2_BLOCK_ID) + v2_value
    pad_pair = struct.pack('<Q', pad_pair_len) + struct.pack('<I', PAD_BLOCK_ID) + pad_value
    size_field = struct.pack('<Q', block_total - 8)
    block = size_field + v2_pair + pad_pair + size_field + b'APK Sig Block 42'
    if len(block) != block_total:
        raise ValueError(f'Signing block size mismatch: {len(block)} vs {block_total}')
    out = bytearray(unsigned[:pre_cd] + block + unsigned[pre_cd:])
    shifted_eocd = eocd_off + block_total
    struct.pack_into('<I', out, shifted_eocd + 16, pre_cd + block_total)
    return bytes(out)

def _lp(data, pos):
    n = struct.unpack_from('<I', data, pos)[0]
    return data[pos + 4:pos + 4 + n], pos + 4 + n

def verify_v2(path):
    data = open(path, 'rb').read()
    eocd = data.rfind(b'PK\x05\x06')
    if eocd < 0 or eocd + 22 > len(data):
        raise ValueError('Invalid EOCD')
    comment_len = struct.unpack_from('<H', data, eocd + 20)[0]
    if eocd + 22 + comment_len != len(data):
        raise ValueError('EOCD comment length does not reach EOF')
    cd_off = struct.unpack_from('<I', data, eocd + 16)[0]
    magic = b'APK Sig Block 42'
    magic_off = data.rfind(magic, 0, cd_off)
    if magic_off < 0:
        raise ValueError('APK signing block magic missing')
    trailing_size_off = magic_off - 8
    size = struct.unpack_from('<Q', data, trailing_size_off)[0]
    start = cd_off - size - 8
    if start < 0 or struct.unpack_from('<Q', data, start)[0] != size:
        raise ValueError('APK signing block size mismatch')
    p = start + 8
    pairs = {}
    while p < trailing_size_off:
        pair_len = struct.unpack_from('<Q', data, p)[0]
        pair_id = struct.unpack_from('<I', data, p + 8)[0]
        pairs[pair_id] = data[p + 12:p + 8 + pair_len]
        p += 8 + pair_len
    if p != trailing_size_off:
        raise ValueError('Malformed signing block pairs')
    if PAD_BLOCK_ID not in pairs or V2_BLOCK_ID not in pairs:
        raise ValueError('APK v2 or padding pair missing')
    v2 = pairs[V2_BLOCK_ID]
    signers, pos = _lp(v2, 0)
    signer, pos2 = _lp(signers, 0)
    signed, pos3 = _lp(signer, 0)
    sigs, pos4 = _lp(signer, pos3)
    pub, pos5 = _lp(signer, pos4)
    digests, p1 = _lp(signed, 0)
    certs, p2 = _lp(signed, p1)
    attrs, p3 = _lp(signed, p2)
    drec, dp = _lp(digests, 0)
    alg = struct.unpack_from('<I', drec, 0)[0]
    expected_digest, dp2 = _lp(drec, 4)
    cert_der, cp = _lp(certs, 0)
    sigrec, sp = _lp(sigs, 0)
    sig_alg = struct.unpack_from('<I', sigrec, 0)[0]
    sig, sp2 = _lp(sigrec, 4)
    cert_obj = x509.load_der_x509_certificate(cert_der)
    if alg != SIG_ALG_RSA_PKCS1_SHA256 or sig_alg != SIG_ALG_RSA_PKCS1_SHA256:
        raise ValueError('Unexpected APK signature algorithm')
    sec1 = data[:start]
    sec2 = data[cd_off:eocd]
    sec3 = bytearray(data[eocd:])
    struct.pack_into('<I', sec3, 16, start)
    chunks = []
    for section in (sec1, sec2, bytes(sec3)):
        for i in range(0, len(section), 1024 * 1024):
            chunk = section[i:i + 1024 * 1024]
            chunks.append(hashlib.sha256(b'\xA5' + struct.pack('<I', len(chunk)) + chunk).digest())
    actual_digest = hashlib.sha256(b'\x5A' + struct.pack('<I', len(chunks)) + b''.join(chunks)).digest()
    if actual_digest != expected_digest:
        raise ValueError('APK v2 content digest mismatch')
    cert_obj.public_key().verify(sig, signed, padding.PKCS1v15(), hashes.SHA256())
    if start % ALIGN != 0 or (cd_off - start) % 4096 != 0:
        raise ValueError('APK signing block alignment invalid')
    return {'signing_block_start': start, 'central_directory_offset': cd_off,
            'block_size': cd_off - start, 'pairs': [hex(x) for x in pairs],
            'digest_ok': True, 'signature_ok': True}

def main():
    if not os.path.exists(SRC):
        raise FileNotFoundError(SRC)
    key, cert = make_signing_key()
    pre_cd = build_unsigned_zip()
    unsigned = open(OUT + '.unsigned', 'rb').read()
    signed = build_v2_signing_block(unsigned, pre_cd, key, cert, ALIGN)
    with open(OUT, 'wb') as f:
        f.write(signed)
    os.remove(OUT + '.unsigned')
    with zipfile.ZipFile(OUT, 'r') as z:
        bad = z.testzip()
        if bad:
            raise ValueError(f'ZIP CRC failure: {bad}')
        names = set(z.namelist())
        if 'META-INF/.apk-align' not in names:
            raise ValueError('Alignment entry missing')
        manifest = z.read('AndroidManifest.xml')
        strings, elems = parse_axml(manifest)
        manifest_attrs = next({a[0]: a[4] for a in attrs} for name, attrs, line in elems if name == 'manifest')
        if manifest_attrs.get('package') != NEW_PKG or manifest_attrs.get('versionCode') != 204:
            raise ValueError('Manifest package/version mismatch')
        res_packages = []
        arsc = z.read('resources.arsc')
        typ, hsz, total = struct.unpack_from('<HHI', arsc, 0)
        off = hsz
        while off < total:
            ctyp, chsz, csz = struct.unpack_from('<HHI', arsc, off)
            if ctyp == 0x0200:
                res_packages.append(arsc[off + 12:off + 12 + 256].decode('utf-16le').split('\x00')[0])
            off += csz
        if res_packages != [NEW_PKG]:
            raise ValueError(f'Resource package mismatch: {res_packages}')
        lib = z.read('lib/armeabi-v7a/libchrobalt.so')
        if lib.count(NEW_URL) != 2 or OLD_URL in lib:
            raise ValueError('TizenTube userscript URL was not patched')
        raw = open(OUT, 'rb').read()
        for i in z.infolist():
            if i.compress_type == zipfile.ZIP_STORED:
                fnl, exl = struct.unpack_from('<HH', raw, i.header_offset + 26)
                data_off = i.header_offset + 30 + fnl + exl
                if data_off % 4:
                    raise ValueError(f'Unaligned stored entry: {i.filename}')
                if i.filename.startswith('lib/') and i.filename.endswith('.so') and data_off % ALIGN:
                    raise ValueError(f'Native library not {ALIGN}-byte aligned: {i.filename}')
    signature_report = verify_v2(OUT)
    report = {
        'apk': OUT,
        'size_bytes': os.path.getsize(OUT),
        'sha256': hashlib.sha256(open(OUT, 'rb').read()).hexdigest(),
        'package': NEW_PKG,
        'version': '2.0.4',
        'userscript_url': NEW_URL.decode(),
        'native_libraries_aligned': ALIGN,
        'signature': signature_report,
    }
    print(json.dumps(report, indent=2))

if __name__ == '__main__':
    main()
