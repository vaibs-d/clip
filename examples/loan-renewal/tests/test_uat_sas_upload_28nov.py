"""UAT 16-18 Nov: an SAS Excel file "is not getting uploaded". A protected workbook (a
password to open it, or a sensitivity label that encrypts it) is a compound file, not a
zip, whatever its .xlsx name says; it was read as an Outlook .msg and came back untyped
with a reason naming the wrong thing. An Excel Binary (.xlsb) workbook was "a zip this
reader does not recognise". Both now say what the file is and what to do. Made-up bytes."""
import io, os, struct, sys, zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "src"))
import docprep  # noqa: E402

ENDC, FREE = 0xFFFFFFFE, 0xFFFFFFFF


def _cfb(streams):
    """A minimal MS-CFB file: 512-byte sectors, one FAT sector, one directory
    sector, every stream in regular sectors (mini-stream cutoff 0)."""
    names = list(streams)
    assert len(names) <= 3
    data_secs, fat = [], [0xFFFFFFFD, ENDC]          # sector 0 FAT, sector 1 directory
    starts = []
    for n in names:
        b = streams[n] + b"\0" * (-len(streams[n]) % 512)
        k = max(1, len(b) // 512)
        first = 2 + len(data_secs)
        starts.append(first)
        for i in range(k):
            data_secs.append(b[i * 512:(i + 1) * 512] or b"\0" * 512)
            fat.append(first + i + 1 if i < k - 1 else ENDC)
    fat += [FREE] * (128 - len(fat))

    def entry(name, typ, child=FREE, left=FREE, right=FREE, start=ENDC, size=0):
        nm = (name.encode("utf-16-le") + b"\0\0") if name else b""
        e = nm.ljust(64, b"\0") + struct.pack("<HBB", len(nm), typ, 1)
        e += struct.pack("<III", left, right, child) + b"\0" * 36
        return e + struct.pack("<IQ", start, size)
    ents = [entry("Root Entry", 5, child=1)]
    for i, n in enumerate(names):
        ents.append(entry(n, 2, right=(i + 2 if i + 1 < len(names) else FREE),
                          start=starts[i], size=len(streams[n])))
    dirsec = b"".join(ents).ljust(512, b"\0")
    hdr = (b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\0" * 16 + struct.pack("<HHHHH", 0x3E, 3, 0xFFFE, 9, 6)
           + b"\0" * 6 + struct.pack("<IIIIIIIII", 0, 1, 1, 0, 0, ENDC, 0, ENDC, 0))
    hdr += struct.pack("<109I", 0, *([FREE] * 108))
    return hdr.ljust(512, b"\0") + struct.pack("<128I", *fat) + dirsec + b"".join(data_secs)


def test_protected_xlsx_is_named_as_protected():
    blob = _cfb({"EncryptionInfo": b"\x04\x00\x04\x00" + b"x" * 200,
                 "EncryptedPackage": b"\x10\x00" + os.urandom(900)})
    assert docprep.office_encrypted(blob)
    doc, imgs, note = docprep.prepare("BANK STATEMENT ANALYSIS Format - 12M.xlsx", "xlsx", blob)
    assert doc is None and not imgs
    assert "protected Excel" in note and "NOT" in note.upper() and "Outlook" not in note


def test_plain_compound_file_is_not_called_protected():
    assert not docprep.office_encrypted(_cfb({"Workbook": b"\x09\x08" + b"y" * 600}))


def test_xlsb_is_named_as_excel_binary():
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("[Content_Types].xml", '<Types><Override PartName="/xl/workbook.bin" '
                   'ContentType="application/vnd.ms-excel.sheet.binary.macroEnabled.main"/></Types>')
        z.writestr("xl/workbook.bin", b"\x83\x01\x00")
    doc, _imgs, note = docprep.prepare("SAS 6M.xlsb", "xlsx", buf.getvalue())
    assert doc is None and ".xlsb" in note and ".xlsx" in note


def test_plain_xlsx_still_passes():
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("[Content_Types].xml", '<Types><Override ContentType="application/'
                   'vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/></Types>')
        z.writestr("xl/workbook.xml", "<workbook/>")
    doc, _imgs, note = docprep.prepare("SAS 6M.xlsx", "xlsx", buf.getvalue())
    assert doc and doc["format"] == "xlsx" and note == ""
