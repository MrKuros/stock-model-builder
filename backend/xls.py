"""The first sheet of an old binary Excel file (.xls: Excel 97-2003, BIFF8 records in an OLE2 compound file) as rows of
text and numbers, with the standard library only. Enough for the small fixed files exchanges still publish this way
(NSE's daily FII derivatives statistics, fii_stats_DD-Mon-YYYY.xls): text cells (shared strings and inline labels),
numbers (NUMBER, RK and MULRK) and formulas' number results. Not read: formatting, dates as dates, merged cells,
other sheets, encrypted files. Anything that isn't such a file raises ValueError.

The two layers, as Microsoft documents them ([MS-CFB] and [MS-XLS]):
- OLE2 (compound file): a 512-byte header, then sectors. A FAT (file allocation table) chains each stream's sectors;
  the directory names the streams. Streams under 4096 bytes live in a "mini stream" with its own 64-byte sectors.
- BIFF8 (the Workbook stream): records of [type: 2 bytes][length: 2 bytes][data]. The first part (workbook globals)
  holds the shared string table (SST) and where each sheet starts (BOUNDSHEET); each sheet then lists its cells."""
import struct

MAGIC = bytes.fromhex("d0cf11e0a1b11ae1")
END = 0xFFFFFFFA  # sector numbers from here up mean "end of chain", "free" and the like
BOF, EOF, BOUNDSHEET, SST, CONTINUE = 0x0809, 0x000A, 0x0085, 0x00FC, 0x003C
LABELSST, LABEL, NUMBER, RK, MULRK, FORMULA = 0x00FD, 0x0204, 0x0203, 0x027E, 0x00BD, 0x0006


def _workbook(d):
    """The Workbook stream's bytes from an OLE2 compound file."""
    if len(d) < 512 or d[:8] != MAGIC:
        raise ValueError("not an Excel 97-2003 (.xls) file")
    ss, ms = 1 << struct.unpack_from("<H", d, 30)[0], 1 << struct.unpack_from("<H", d, 32)[0]
    nfat, first_dir, _, cutoff, first_mini, _, first_difat, ndifat = struct.unpack_from("<8I", d, 44)
    sector = lambda s: d[512 + s * ss:512 + (s + 1) * ss]  # noqa: E731
    fat_at, s = list(struct.unpack_from("<109I", d, 76)), first_difat  # the FAT's own sectors (DIFAT)
    for _ in range(ndifat):  # only files over about 7 MB need more than the 109 in the header
        more = struct.unpack(f"<{ss // 4}I", sector(s))
        fat_at, s = fat_at + list(more[:-1]), more[-1]
    fat = []
    for s in fat_at[:nfat]:
        fat += struct.unpack(f"<{ss // 4}I", sector(s))

    def chain(s, table):
        out = []
        while s < END:
            if s >= len(table) or len(out) > len(table):
                raise ValueError("a damaged .xls file (broken sector chain)")
            out.append(s)
            s = table[s]
        return out

    dirs = b"".join(sector(s) for s in chain(first_dir, fat))
    entries = {}
    for i in range(0, len(dirs) - 127, 128):
        n = struct.unpack_from("<H", dirs, i + 64)[0]
        name = dirs[i:i + max(n - 2, 0)].decode("utf-16-le", "replace")
        entries.setdefault(name, struct.unpack_from("<II", dirs, i + 116))  # (first sector, size)
    if "Workbook" not in entries:
        raise ValueError("no Workbook stream: not an Excel 97-2003 file (Excel 5 and older aren't read)")
    start, size = entries["Workbook"]
    if size >= cutoff:
        return b"".join(sector(s) for s in chain(start, fat))[:size]
    root_start = entries.get("Root Entry", (END, 0))[0]  # a small stream: 64-byte pieces of the root's mini stream
    mini = b"".join(sector(s) for s in chain(root_start, fat))
    minifat = []
    for s in chain(first_mini, fat):
        minifat += struct.unpack(f"<{ss // 4}I", sector(s))
    return b"".join(mini[s * ms:(s + 1) * ms] for s in chain(start, minifat))[:size]


def _records(wb, at=0):
    """(type, data) for each BIFF record from `at` to the end of the stream."""
    while at + 4 <= len(wb):
        kind, n = struct.unpack_from("<HH", wb, at)
        yield kind, wb[at + 4:at + 4 + n]
        at += 4 + n


def _strings(parts):
    """The shared string table: the SST record and its CONTINUE records. A string's characters may run on into the next
    record, which then starts with one byte saying whether they are 1 or 2 bytes each."""
    out, i, p = [], 0, 8  # part, position (after the total and unique counts)

    def take(n):
        nonlocal i, p
        b = b""
        while n:
            if p >= len(parts[i]):
                i, p = i + 1, 0
            c = parts[i][p:p + n]
            b, p, n = b + c, p + len(c), n - len(c)
        return b

    try:
        for _ in range(struct.unpack_from("<I", parts[0], 4)[0]):
            cch, flags = struct.unpack("<HB", take(3))
            runs = struct.unpack("<H", take(2))[0] if flags & 8 else 0  # rich-text formatting runs
            ext = struct.unpack("<I", take(4))[0] if flags & 4 else 0  # East Asian phonetic data
            wide, s = flags & 1, []
            while cch:
                if p >= len(parts[i]):
                    i, wide, p = i + 1, parts[i + 1][0] & 1, 1
                n = min(cch, (len(parts[i]) - p) >> wide)
                if not n:
                    raise ValueError
                s.append(parts[i][p:p + (n << wide)].decode("utf-16-le" if wide else "latin-1"))
                p, cch = p + (n << wide), cch - n
            take(4 * runs + ext)
            out.append("".join(s))
    except (IndexError, ValueError, struct.error):
        raise ValueError("a damaged .xls file (its table of text)") from None
    return out


def _rk(v):
    """An RK number: a shortened double, or a 30-bit integer; either may be divided by 100."""
    x = struct.unpack("<i", struct.pack("<I", v))[0] >> 2 if v & 2 else struct.unpack("<d", struct.pack("<Q", (v & ~3 & 0xFFFFFFFF) << 32))[0]
    return x / 100 if v & 1 else x


def rows(data):
    """The first sheet of a .xls file -> [[cell, ...], ...]: text, float or int (an RK whole number), None where empty;
    rows from the first one, each as long as its last filled cell."""
    try:
        wb = _workbook(data)
    except (struct.error, IndexError):  # a header or directory cut short
        raise ValueError("a damaged .xls file") from None
    recs = _records(wb)
    kind, bof = next(recs, (None, b""))
    if kind != BOF or len(bof) < 2 or struct.unpack_from("<H", bof)[0] != 0x0600:
        raise ValueError("not a BIFF8 workbook (Excel 97-2003)")
    sst, sheet, parts = [], None, None
    for kind, r in recs:  # the workbook globals, to their EOF
        if parts is not None and kind != CONTINUE:
            sst, parts = _strings(parts), None
        if kind == SST:
            parts = [r]
        elif kind == CONTINUE and parts is not None:
            parts.append(r)
        elif kind == BOUNDSHEET and sheet is None and len(r) >= 6 and r[5] == 0:  # the first worksheet
            sheet = struct.unpack_from("<I", r)[0]
        elif kind == EOF:
            break
    if sheet is None:
        raise ValueError("the .xls file has no worksheet")
    cells = {}
    for kind, r in _records(wb, sheet):
        if kind == EOF:
            break
        if len(r) < 6:
            continue
        row, col = struct.unpack_from("<HH", r)
        if kind == LABELSST and len(r) >= 10 and (k := struct.unpack_from("<I", r, 6)[0]) < len(sst):
            cells[row, col] = sst[k]
        elif kind == NUMBER and len(r) >= 14:
            cells[row, col] = struct.unpack_from("<d", r, 6)[0]
        elif kind == RK and len(r) >= 10:
            cells[row, col] = _rk(struct.unpack_from("<I", r, 6)[0])
        elif kind == MULRK:
            for j in range((len(r) - 6) // 6):
                cells[row, col + j] = _rk(struct.unpack_from("<I", r, 6 + 6 * j)[0])
        elif kind == FORMULA and len(r) >= 14 and r[12:14] != b"\xff\xff":  # its last result, when a number
            cells[row, col] = struct.unpack_from("<d", r, 6)[0]
        elif kind == LABEL and len(r) >= 9:  # inline text (older writers)
            n, wide = struct.unpack_from("<H", r, 6)[0], r[8] & 1
            cells[row, col] = r[9:9 + (n << wide)].decode("utf-16-le" if wide else "latin-1")
    out = [[] for _ in range(max((r for r, _ in cells), default=-1) + 1)]
    for (row, col), v in sorted(cells.items()):
        out[row] += [None] * (col - len(out[row])) + [v]
    return out
