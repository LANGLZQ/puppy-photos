"""小狗相册核心：本地索引(SQLite)、EXIF/尺寸解析、时间线、相册、去重、搜索/标签/收藏、缩略图。
纯标准库。不移动/不修改原图（学 PhotoPrism/Immich 外部库、digiKam 目录式索引思路）。
"""
import hashlib, json, os, re, sqlite3, struct, time, zipfile, zlib
from xml.sax.saxutils import escape as _xml_escape
from dataclasses import dataclass, field, asdict
from datetime import datetime, date, timedelta
from pathlib import Path

EXTS = {".jpg", ".jpeg", ".png", ".gif", ".bmp", ".webp", ".tif", ".tiff", ".ppm", ".pgm", ".heic", ".heif"}

def default_home():
    return Path(os.environ.get("PUPPY_PHOTOS_HOME") or (Path.home() / ".puppy-photos"))

# ---------- 尺寸 / EXIF 解析（只读文件头） ----------
def parse_dimensions(path):
    """返回 (width,height,format) 或 (None,None,ext)。PNG/JPEG/GIF/BMP/WebP/PPM/PGM。"""
    p = Path(path); ext = p.suffix.lower().lstrip(".")
    try:
        with open(p, "rb") as f: head = f.read(262144)
    except OSError:
        return None, None, ext
    try:
        if head[:8] == b"\x89PNG\r\n\x1a\n" and head[12:16] == b"IHDR":
            w, h = struct.unpack(">II", head[16:24]); return w, h, "png"
        if head[:6] in (b"GIF87a", b"GIF89a"):
            w, h = struct.unpack("<HH", head[6:10]); return w, h, "gif"
        if head[:2] == b"BM" and len(head) >= 26:
            w, h = struct.unpack("<ii", head[18:26]); return abs(w), abs(h), "bmp"
        if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
            if head[12:16] == b"VP8X" and len(head) >= 30:
                w = 1 + int.from_bytes(head[24:27], "little"); h = 1 + int.from_bytes(head[27:30], "little")
                return w, h, "webp"
            if head[12:16] == b"VP8 " and len(head) >= 30:
                w = struct.unpack("<H", head[26:28])[0] & 0x3FFF; h = struct.unpack("<H", head[28:30])[0] & 0x3FFF
                return w, h, "webp"
            if head[12:16] == b"VP8L" and len(head) >= 25:
                b = int.from_bytes(head[21:25], "little")
                return (b & 0x3FFF) + 1, ((b >> 14) & 0x3FFF) + 1, "webp"
            return None, None, "webp"
        if head[:2] in (b"P6", b"P5", b"P3", b"P2"):
            toks = _ppm_tokens(head)
            if len(toks) >= 3: return int(toks[1]), int(toks[2]), ext
        if head[:2] == b"\xff\xd8":  # JPEG 扫 SOF
            i = 2
            while i + 9 < len(head):
                if head[i] != 0xFF: i += 1; continue
                marker = head[i+1]
                if marker in (0xD8, 0x01) or 0xD0 <= marker <= 0xD7: i += 2; continue
                if marker == 0xDA: break
                seglen = struct.unpack(">H", head[i+2:i+4])[0]
                if marker in (0xC0,0xC1,0xC2,0xC3,0xC5,0xC6,0xC7,0xC9,0xCA,0xCB,0xCD,0xCE,0xCF):
                    h, w = struct.unpack(">HH", head[i+5:i+9]); return w, h, "jpeg"
                i += 2 + seglen
            return None, None, "jpeg"
    except Exception:
        pass
    return None, None, ext

def _ppm_tokens(data):
    toks, i = [], 0
    while len(toks) < 4 and i < len(data):
        c = data[i:i+1]
        if c == b"#":
            while i < len(data) and data[i:i+1] not in b"\r\n": i += 1
        elif c.isspace(): i += 1
        else:
            j = i
            while j < len(data) and not data[j:j+1].isspace(): j += 1
            toks.append(data[i:j].decode("ascii", "ignore")); i = j
    return toks

def _read_pnm(path):
    """读 PPM/PGM(P6/P5/P3/P2) -> (w,h,灰度bytes)。失败 None。"""
    data = Path(path).read_bytes()
    magic = data[:2]
    if magic not in (b"P6", b"P5", b"P3", b"P2"): return None
    # tokenize header, 记录数据偏移
    toks, i = [], 0
    while len(toks) < 4:
        while i < len(data) and data[i:i+1].isspace(): i += 1
        if data[i:i+1] == b"#":
            while i < len(data) and data[i:i+1] not in b"\r\n": i += 1
            continue
        j = i
        while j < len(data) and not data[j:j+1].isspace(): j += 1
        toks.append(data[i:j]); i = j
    i += 1  # 单个空白分隔
    w, h, maxv = int(toks[1]), int(toks[2]), int(toks[3]) or 255
    n = w * h
    if magic in (b"P3", b"P2"):
        vals = [int(x) for x in data[i:].split()]
    else:
        vals = list(data[i:i + n * (3 if magic == b"P6" else 1)])
    gray = bytearray()
    if magic in (b"P6", b"P3"):
        for k in range(0, min(len(vals), n*3), 3):
            r, g, b = vals[k], vals[k+1] if k+1 < len(vals) else vals[k], vals[k+2] if k+2 < len(vals) else vals[k]
            gray.append(int((r*299 + g*587 + b*114) / 1000 * 255 / maxv))
    else:
        for v in vals[:n]: gray.append(int(v * 255 / maxv))
    if len(gray) < n: gray.extend(b"\x80" * (n - len(gray)))
    return w, h, bytes(gray)

def _read_png_gray(path):
    """纯标准库 PNG 解码(8bit 灰度/RGB/RGBA/调色板常见情形) -> (w,h,gray) 或 None。"""
    try:
        data = Path(path).read_bytes()
        if data[:8] != b"\x89PNG\r\n\x1a\n": return None
        i, idat, plte, w, h, depth, ctype = 8, b"", b"", 0, 0, 8, 2
        while i + 8 <= len(data):
            ln = struct.unpack(">I", data[i:i+4])[0]; typ = data[i+4:i+8]; chunk = data[i+8:i+8+ln]
            if typ == b"IHDR": w, h, depth, ctype = struct.unpack(">IIBB", chunk[:10])
            elif typ == b"PLTE": plte = chunk
            elif typ == b"IDAT": idat += chunk
            elif typ == b"IEND": break
            i += 12 + ln
        if depth != 8 or w == 0 or w * h > 60_000_000: return None
        ch = {0:1, 2:3, 3:1, 4:2, 6:4}.get(ctype)
        if not ch: return None
        raw = zlib.decompress(idat); stride = w * ch
        out, prev, pos = bytearray(), bytearray(stride), 0
        for _y in range(h):
            ft = raw[pos]; pos += 1; line = bytearray(raw[pos:pos+stride]); pos += stride
            for x in range(stride):
                a = line[x-ch] if x >= ch else 0; b = prev[x]; c = prev[x-ch] if x >= ch else 0
                if ft == 1: line[x] = (line[x] + a) & 255
                elif ft == 2: line[x] = (line[x] + b) & 255
                elif ft == 3: line[x] = (line[x] + (a+b)//2) & 255
                elif ft == 4:
                    p_ = a + b - c; pa, pb, pc = abs(p_-a), abs(p_-b), abs(p_-c)
                    pr = a if (pa <= pb and pa <= pc) else (b if pb <= pc else c)
                    line[x] = (line[x] + pr) & 255
            out.extend(line); prev = line
        gray = bytearray(w*h)
        for px in range(w*h):
            o = px*ch
            if ctype == 0: gray[px] = out[o]
            elif ctype == 3:
                idx = out[o]*3; gray[px] = int((plte[idx]*299+plte[idx+1]*587+plte[idx+2]*114)/1000) if idx+2 < len(plte) else out[o]
            else: gray[px] = int((out[o]*299+out[o+1]*587+out[o+2]*114)/1000)
        return w, h, bytes(gray)
    except Exception:
        return None

def average_hash(path):
    """感知哈希(aHash 64bit hex)：PPM/PGM/PNG 可真算；JPEG 等无解码器返回 None(诚实短板)。"""
    ext = Path(path).suffix.lower()
    img = _read_pnm(path) if ext in (".ppm", ".pgm") else (_read_png_gray(path) if ext == ".png" else None)
    if not img: return None
    w, h, gray = img
    cells = []
    for cy in range(8):
        for cx in range(8):
            x0, x1 = cx*w//8, max(cx*w//8+1, (cx+1)*w//8)
            y0, y1 = cy*h//8, max(cy*h//8+1, (cy+1)*h//8)
            s = n = 0
            for y in range(y0, min(y1, h)):
                row = gray[y*w+x0:y*w+x1]; s += sum(row); n += len(row)
            cells.append(s/n if n else 0)
    avg = sum(cells)/64; bits = 0
    for v in cells: bits = (bits << 1) | (1 if v >= avg else 0)
    return f"{bits:016x}"

def hamming(a, b):
    return bin(int(a, 16) ^ int(b, 16)).count("1")

def parse_exif(path):
    """JPEG APP1 EXIF 基础解析：Make/Model/DateTimeOriginal/DateTime/GPS。失败返回 {}。"""
    try:
        data = Path(path).read_bytes()[:1_048_576]
        if data[:2] != b"\xff\xd8": return {}
        i = 2
        while i + 4 < len(data):
            if data[i] != 0xFF: break
            marker = data[i+1]; seglen = struct.unpack(">H", data[i+2:i+4])[0]
            seg = data[i+4:i+2+seglen]
            if marker == 0xE1 and seg[:6] == b"Exif\x00\x00":
                return _parse_tiff(seg[6:])
            if marker == 0xDA: break
            i += 2 + seglen
    except Exception:
        pass
    return {}

def _parse_tiff(t):
    out = {}
    if len(t) < 8: return out
    en = "<" if t[:2] == b"II" else ">"
    def u16(o): return struct.unpack(en+"H", t[o:o+2])[0]
    def u32(o): return struct.unpack(en+"I", t[o:o+4])[0]
    def val(typ, cnt, off_field, entry_off):
        sizes = {1:1,2:1,3:2,4:4,5:8,7:1,9:4,10:8}
        total = sizes.get(typ, 1) * cnt
        raw = t[entry_off+8:entry_off+8+total] if total <= 4 else t[off_field:off_field+total]
        if typ == 2: return raw.split(b"\x00")[0].decode("utf-8", "ignore").strip()
        if typ == 3 and cnt >= 1: return struct.unpack(en+"H", raw[:2])[0]
        if typ == 4 and cnt >= 1: return struct.unpack(en+"I", raw[:4])[0]
        if typ == 5:
            vals = []
            for k in range(cnt):
                num, den = struct.unpack(en+"II", raw[k*8:k*8+8]); vals.append(num/den if den else 0)
            return vals
        return raw
    def read_ifd(off, wanted):
        res = {}
        if off <= 0 or off + 2 > len(t): return res
        for k in range(u16(off)):
            e = off + 2 + k*12
            if e + 12 > len(t): break
            tag, typ, cnt = u16(e), u16(e+2), u32(e+4)
            if tag in wanted: res[tag] = val(typ, cnt, u32(e+8), e)
        return res
    ifd0 = read_ifd(u32(4), {0x010F, 0x0110, 0x0132, 0x8769, 0x8825})
    if ifd0.get(0x010F): out["make"] = str(ifd0[0x010F])
    if ifd0.get(0x0110): out["model"] = str(ifd0[0x0110])
    if ifd0.get(0x0132): out["datetime"] = str(ifd0[0x0132])
    ex = read_ifd(ifd0.get(0x8769, 0), {0x9003, 0xA002, 0xA003}) if isinstance(ifd0.get(0x8769), int) else {}
    if ex.get(0x9003): out["datetime_original"] = str(ex[0x9003])
    gps = read_ifd(ifd0.get(0x8825, 0), {1,2,3,4}) if isinstance(ifd0.get(0x8825), int) else {}
    if isinstance(gps.get(2), list) and len(gps[2]) == 3:
        lat = gps[2][0] + gps[2][1]/60 + gps[2][2]/3600
        out["gps_lat"] = -lat if gps.get(1) == "S" else lat
    if isinstance(gps.get(4), list) and len(gps[4]) == 3:
        lon = gps[4][0] + gps[4][1]/60 + gps[4][2]/3600
        out["gps_lon"] = -lon if gps.get(3) == "W" else lon
    return out

def _taken_at(path, exif, mtime):
    for key in ("datetime_original", "datetime"):
        v = exif.get(key)
        if v:
            try: return datetime.strptime(v, "%Y:%m:%d %H:%M:%S").isoformat(sep=" ")
            except ValueError: pass
    m = re.search(r"(20\d{2})[-_]?(\d{2})[-_]?(\d{2})", Path(path).name)  # 文件名日期兜底
    if m:
        try: return datetime(int(m[1]), int(m[2]), int(m[3])).isoformat(sep=" ")
        except ValueError: pass
    return datetime.fromtimestamp(mtime).isoformat(sep=" ")

@dataclass
class Photo:
    id: int = 0; path: str = ""; name: str = ""; ext: str = ""; size: int = 0
    mtime: float = 0; taken_at: str = ""; width: object = None; height: object = None
    sha256: str = ""; ahash: object = None; favorite: bool = False
    tags: list = field(default_factory=list); camera: str = ""; exif: dict = field(default_factory=dict)
    rating: int = 0  # 0-5 星（学 digiKam 评分；v1.1）
    trashed_at: object = None  # 回收站标记时间戳（学 Google/Apple/Immich；只标记不删原图）
    people: list = field(default_factory=list)  # 手动人物标注（不冒充人脸识别）
    place: str = ''; caption: str = ''
    def to_dict(self): return asdict(self)

class PhotoLibrary:
    def __init__(self, home=None):
        self.home = Path(home) if home else default_home()
        self.home.mkdir(parents=True, exist_ok=True)
        (self.home / "thumbs").mkdir(exist_ok=True)
        self.db = sqlite3.connect(str(self.home / "library.db")); self.db.row_factory = sqlite3.Row
        self.db.executescript("""
        CREATE TABLE IF NOT EXISTS photos(id INTEGER PRIMARY KEY,path TEXT UNIQUE,name TEXT,ext TEXT,
          size INTEGER,mtime REAL,taken_at TEXT,width INTEGER,height INTEGER,sha256 TEXT,ahash TEXT,
          favorite INTEGER DEFAULT 0,tags TEXT DEFAULT '[]',camera TEXT DEFAULT '',exif TEXT DEFAULT '{}',
          imported_at REAL);
        CREATE TABLE IF NOT EXISTS albums(id INTEGER PRIMARY KEY,name TEXT UNIQUE,created_at REAL);
        CREATE TABLE IF NOT EXISTS album_photos(album_id INTEGER,photo_id INTEGER,PRIMARY KEY(album_id,photo_id));
        CREATE INDEX IF NOT EXISTS idx_sha ON photos(sha256);
        CREATE INDEX IF NOT EXISTS idx_taken ON photos(taken_at);""")
        # v1.1 迁移：评分列 + 条件相册(kind/rule)，旧库无痛升级、保留原数据
        cols = {r[1] for r in self.db.execute("PRAGMA table_info(photos)")}
        if "rating" not in cols:
            self.db.execute("ALTER TABLE photos ADD COLUMN rating INTEGER DEFAULT 0")
        acols = {r[1] for r in self.db.execute("PRAGMA table_info(albums)")}
        if "kind" not in acols:
            self.db.execute("ALTER TABLE albums ADD COLUMN kind TEXT DEFAULT 'manual'")
        if "rule" not in acols:
            self.db.execute("ALTER TABLE albums ADD COLUMN rule TEXT DEFAULT '{}'")
        # 2026-12-23 晚轮迁移：回收站标记 + 人物/地点/说明，旧库无痛升级
        for col, ddl in (("trashed_at", "REAL"), ("people", "TEXT DEFAULT '[]'"),
                         ("place", "TEXT DEFAULT ''"), ("caption", "TEXT DEFAULT ''")):
            if col not in cols:
                self.db.execute(f"ALTER TABLE photos ADD COLUMN {col} {ddl}")
        self.db.commit()
    def close(self): self.db.close()

    # 导入/索引：只登记不复制不改原图；同路径重扫更新元数据但保留收藏/标签
    def import_path(self, path, recursive=True):
        p = Path(path).expanduser()
        if not p.exists(): raise ValueError(f"路径不存在：{p}")
        files = [p] if p.is_file() else sorted(
            (q for q in (p.rglob("*") if recursive else p.glob("*")) if q.is_file() and q.suffix.lower() in EXTS),
            key=lambda q: str(q).lower())
        added = updated = skipped = 0
        for f in files:
            if f.suffix.lower() not in EXTS: skipped += 1; continue
            st = f.stat(); exif = parse_exif(f) if f.suffix.lower() in (".jpg", ".jpeg") else {}
            w, h, fmt = parse_dimensions(f)
            _h = hashlib.sha256()  # 分块哈希，大图不整读入内存
            with open(f, "rb") as _fh:
                for _chunk in iter(lambda: _fh.read(1 << 20), b""): _h.update(_chunk)
            sha = _h.hexdigest()
            ah = average_hash(f)
            camera = " ".join(x for x in (exif.get("make",""), exif.get("model","")) if x).strip()
            taken = _taken_at(f, exif, st.st_mtime)
            cur = self.db.execute("SELECT id FROM photos WHERE path=?", (str(f.resolve()),)).fetchone()
            if cur:
                self.db.execute("UPDATE photos SET name=?,ext=?,size=?,mtime=?,taken_at=?,width=?,height=?,"
                    "sha256=?,ahash=?,camera=?,exif=? WHERE id=?",
                    (f.name, fmt, st.st_size, st.st_mtime, taken, w, h, sha, ah, camera,
                     json.dumps(exif, ensure_ascii=False), cur["id"])); updated += 1
            else:
                self.db.execute("INSERT INTO photos(path,name,ext,size,mtime,taken_at,width,height,sha256,ahash,"
                    "camera,exif,imported_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (str(f.resolve()), f.name, fmt, st.st_size, st.st_mtime, taken, w, h, sha, ah,
                     camera, json.dumps(exif, ensure_ascii=False), time.time())); added += 1
        self.db.commit()
        return {"added": added, "updated": updated, "skipped": skipped, "total_files": len(files)}

    def _row(self, r):
        keys = r.keys()
        return Photo(r["id"], r["path"], r["name"], r["ext"], r["size"], r["mtime"], r["taken_at"],
                     r["width"], r["height"], r["sha256"], r["ahash"], bool(r["favorite"]),
                     json.loads(r["tags"] or "[]"), r["camera"] or "", json.loads(r["exif"] or "{}"),
                     int(r["rating"] or 0) if "rating" in keys else 0,
                     r["trashed_at"] if "trashed_at" in keys else None,
                     json.loads(r["people"] or "[]") if "people" in keys else [],
                     (r["place"] or "") if "place" in keys else "",
                     (r["caption"] or "") if "caption" in keys else "")
    def list_photos(self, order="taken_at DESC, id DESC", include_trashed=False, only_trashed=False):
        # 默认只看未进回收站的（学 Google/Apple/Immich：回收站不进时间线/搜索/相册）
        where = "" if include_trashed else ("WHERE trashed_at IS NOT NULL" if only_trashed
                                           else "WHERE trashed_at IS NULL")
        return [self._row(r) for r in self.db.execute(f"SELECT * FROM photos {where} ORDER BY {order}")]
    def get(self, photo_id):
        r = self.db.execute("SELECT * FROM photos WHERE id=?", (int(photo_id),)).fetchone()
        if not r: raise KeyError(f"没有照片 id={photo_id}")
        return self._row(r)
    def count(self, include_trashed=False):
        q = "SELECT COUNT(*) c FROM photos" + ("" if include_trashed else " WHERE trashed_at IS NULL")
        return self.db.execute(q).fetchone()["c"]

    def timeline(self, granularity="month"):
        groups = {}
        for ph in self.list_photos("taken_at DESC, id DESC"):
            key = ph.taken_at[:7] if granularity == "month" else ph.taken_at[:10]
            groups.setdefault(key or "未知日期", []).append(ph)
        return [(k, groups[k]) for k in sorted(groups, reverse=True)]

    def search(self, query="", tag=None, favorite=None, album=None, date_from=None, date_to=None, camera=None,
               min_rating=None, folder=None, ext=None, person=None, place=None, include_trashed=False):
        rows = self.list_photos(include_trashed=include_trashed)
        if album:
            ids = {r["photo_id"] for r in self.db.execute(
                "SELECT photo_id FROM album_photos ap JOIN albums a ON a.id=ap.album_id WHERE a.name=?", (album,))}
            rows = [p for p in rows if p.id in ids]
        toks = [t.lower() for t in (query or "").split() if t]
        def ok(p):
            hay = (f"{p.name} {p.path} {' '.join(p.tags)} {' '.join(p.people)} {p.place} {p.caption} "
                   f"{p.camera} {p.taken_at} {p.ext}").lower()
            return (all(t in hay for t in toks)
                    and (tag is None or tag in p.tags)
                    and (favorite is None or p.favorite == favorite)
                    and (camera is None or camera.lower() in p.camera.lower())
                    and (date_from is None or p.taken_at[:10] >= date_from)
                    and (date_to is None or p.taken_at[:10] <= date_to)
                    and (min_rating is None or p.rating >= min_rating)
                    and (folder is None or folder.lower() in str(Path(p.path).parent).lower())
                    and (ext is None or p.ext == ext.lower().lstrip("."))
                    and (person is None or person in p.people)
                    and (place is None or place == p.place or place == self._gps_place(p)))
        return [p for p in rows if ok(p)]

    # 相册（一图多册，不复制文件）
    def create_album(self, name):
        name = (name or "").strip()
        if not name: raise ValueError("相册名不能为空")
        try: self.db.execute("INSERT INTO albums(name,created_at) VALUES(?,?)", (name, time.time()))
        except sqlite3.IntegrityError: raise ValueError(f"相册已存在：{name}")
        self.db.commit(); return name
    def delete_album(self, name):
        r = self.db.execute("SELECT id FROM albums WHERE name=?", (name,)).fetchone()
        if not r: raise KeyError(f"没有相册：{name}")
        self.db.execute("DELETE FROM album_photos WHERE album_id=?", (r["id"],))
        self.db.execute("DELETE FROM albums WHERE id=?", (r["id"],)); self.db.commit()
    def list_albums(self):
        return [(r["name"], r["c"]) for r in self.db.execute(
            "SELECT a.name,COUNT(p.id) c FROM albums a LEFT JOIN album_photos ap ON ap.album_id=a.id "
            "LEFT JOIN photos p ON p.id=ap.photo_id AND p.trashed_at IS NULL "
            "WHERE COALESCE(a.kind,'manual')='manual' GROUP BY a.id ORDER BY a.name")]

    # 条件相册（学 Synology 条件相册 / Immich Smart Albums 思路）：存规则、实时求值，
    # 新导入符合条件的照片自动出现，不复制文件；删规则不删照片。
    SMART_RULE_KEYS = {"query", "tag", "favorite", "camera", "date_from", "date_to",
                       "min_rating", "folder", "ext", "person", "place"}
    def create_smart_album(self, name, rule):
        name = (name or "").strip()
        if not name: raise ValueError("相册名不能为空")
        rule = {k: v for k, v in (rule or {}).items() if v not in (None, "", False)}
        bad = set(rule) - self.SMART_RULE_KEYS
        if bad: raise ValueError(f"不支持的条件：{sorted(bad)}（支持 {sorted(self.SMART_RULE_KEYS)}）")
        if not rule: raise ValueError("条件相册至少要一个条件（标签/收藏/相机/日期/评分/文件夹/格式/关键词）")
        if "min_rating" in rule and not (1 <= int(rule["min_rating"]) <= 5):
            raise ValueError("min_rating 须 1-5")
        try:
            self.db.execute("INSERT INTO albums(name,created_at,kind,rule) VALUES(?,?,?,?)",
                            (name, time.time(), "smart", json.dumps(rule, ensure_ascii=False)))
        except sqlite3.IntegrityError: raise ValueError(f"相册已存在：{name}")
        self.db.commit(); return name
    def _smart_rule(self, name):
        r = self.db.execute("SELECT kind,rule FROM albums WHERE name=?", (name,)).fetchone()
        if not r: raise KeyError(f"没有相册：{name}")
        return json.loads(r["rule"] or "{}") if r["kind"] == "smart" else None
    def smart_album_photos(self, name):
        rule = self._smart_rule(name)
        if rule is None: raise ValueError(f"不是条件相册：{name}")
        return self.search(query=rule.get("query", ""), tag=rule.get("tag"),
                           favorite=True if rule.get("favorite") else None,
                           camera=rule.get("camera"), date_from=rule.get("date_from"),
                           date_to=rule.get("date_to"), min_rating=rule.get("min_rating"),
                           folder=rule.get("folder"), ext=rule.get("ext"),
                           person=rule.get("person"), place=rule.get("place"))
    def list_smart_albums(self):
        out = []
        for r in self.db.execute("SELECT name,rule FROM albums WHERE kind='smart' ORDER BY name"):
            out.append((r["name"], len(self.smart_album_photos(r["name"])),
                        json.loads(r["rule"] or "{}")))
        return out
    def folders(self):
        """文件夹视图（学 Photoview/Synology 文件夹即相册）：按原图所在目录分组。"""
        from collections import Counter
        cnt, byt = Counter(), Counter()
        for p in self.list_photos():
            d = str(Path(p.path).parent); cnt[d] += 1; byt[d] += p.size
        return [(d, cnt[d], byt[d]) for d in sorted(cnt)]
    def set_rating(self, photo_id, rating):
        rating = int(rating)
        if not 0 <= rating <= 5: raise ValueError("评分须 0-5 星")
        self.get(photo_id)
        self.db.execute("UPDATE photos SET rating=? WHERE id=?", (rating, int(photo_id)))
        self.db.commit(); return self.get(photo_id)
    def _album_id(self, name):
        r = self.db.execute("SELECT id FROM albums WHERE name=?", (name,)).fetchone()
        if not r: raise KeyError(f"没有相册：{name}（先 album-create）")
        return r["id"]
    def album_add(self, album, photo_ids):
        if self._smart_rule(album) is not None:
            raise ValueError("条件相册按规则自动填充，不能手动加照片；改条件或给照片打对应标签/评分")
        aid = self._album_id(album); n = 0
        for pid in photo_ids:
            self.get(pid)
            cur = self.db.execute("INSERT OR IGNORE INTO album_photos VALUES(?,?)", (aid, int(pid)))
            n += cur.rowcount
        self.db.commit(); return n
    def album_remove(self, album, photo_ids):
        aid = self._album_id(album); n = 0
        for pid in photo_ids:
            n += self.db.execute("DELETE FROM album_photos WHERE album_id=? AND photo_id=?",
                                 (aid, int(pid))).rowcount
        self.db.commit(); return n
    def album_photos(self, album):
        if self._smart_rule(album) is not None:
            return self.smart_album_photos(album)
        return self.search(album=album)

    # 标签/收藏
    def set_tags(self, photo_id, tags):
        tags = sorted({t.strip() for t in tags if t and t.strip()})
        self.get(photo_id)
        self.db.execute("UPDATE photos SET tags=? WHERE id=?", (json.dumps(tags, ensure_ascii=False), int(photo_id)))
        self.db.commit(); return self.get(photo_id)
    def add_tags(self, photo_id, tags): return self.set_tags(photo_id, self.get(photo_id).tags + list(tags))
    def remove_tags(self, photo_id, tags):
        drop = set(tags); return self.set_tags(photo_id, [t for t in self.get(photo_id).tags if t not in drop])
    def all_tags(self):
        from collections import Counter
        c = Counter(t for p in self.list_photos() for t in p.tags)
        return sorted(c.items(), key=lambda kv: (-kv[1], kv[0]))
    def toggle_favorite(self, photo_id):
        p = self.get(photo_id)
        self.db.execute("UPDATE photos SET favorite=? WHERE id=?", (0 if p.favorite else 1, int(photo_id)))
        self.db.commit(); return self.get(photo_id)
    def set_favorite(self, photo_id, value=True):
        self.get(photo_id)
        self.db.execute("UPDATE photos SET favorite=? WHERE id=?", (1 if value else 0, int(photo_id)))
        self.db.commit(); return self.get(photo_id)

    # 去重：精确 SHA256 + 感知哈希近似（只报告，绝不自动删原图）
    def duplicates(self):
        groups = {}
        for p in self.list_photos():
            if p.sha256: groups.setdefault(p.sha256, []).append(p)
        return [g for g in groups.values() if len(g) > 1]
    def duplicate_report(self):
        """精确重复组 + 建议保留哪张（学 Immich resolve duplicates 按尺寸/EXIF 丰富度建议）。
        只报告建议，绝不自动删原图；删哪张由用户决定。"""
        report = []
        for g in self.duplicates():
            def score(p):
                return ((p.width or 0) * (p.height or 0), len(p.exif or {}),
                        1 if p.favorite else 0, p.rating, len(p.tags), -p.id)
            keeper = max(g, key=score)
            report.append({"keeper_id": keeper.id, "photos": g,
                           "wasted_bytes": sum(p.size for p in g if p.id != keeper.id),
                           "reason": "分辨率/EXIF/收藏/评分/标签综合最高（同内容时取先导入）"})
        return report
    def similar(self, max_distance=5):
        rows = [p for p in self.list_photos() if p.ahash]
        pairs = []
        for i, a in enumerate(rows):
            for b in rows[i+1:]:
                if a.sha256 == b.sha256: continue
                d = hamming(a.ahash, b.ahash)
                if d <= max_distance: pairs.append((d, a, b))
        return sorted(pairs, key=lambda x: x[0])

    def remove_from_library(self, photo_id):
        self.get(photo_id)
        self.db.execute("DELETE FROM album_photos WHERE photo_id=?", (int(photo_id),))
        self.db.execute("DELETE FROM photos WHERE id=?", (int(photo_id),)); self.db.commit()
    def missing(self):
        return [p for p in self.list_photos() if not Path(p.path).exists()]
    def stats(self):
        rows = self.list_photos()
        return {"total": len(rows), "favorites": sum(p.favorite for p in rows),
                "albums": len(self.list_albums()), "tags": len(self.all_tags()),
                "duplicate_groups": len(self.duplicates()),
                "total_bytes": sum(p.size for p in rows),
                "by_ext": dict(sorted(__import__("collections").Counter(p.ext for p in rows).items())),
                "missing": len(self.missing()), "rated": sum(1 for p in rows if p.rating),
                "smart_albums": len(self.list_smart_albums()), "folders": len(self.folders()),
                "trashed": len(self.trashed()), "people": len(self.people_index()),
                "places": len(self.places_index()),
                "earliest": min((p.taken_at for p in rows), default=""),
                "latest": max((p.taken_at for p in rows), default="")}

    def thumbnail(self, photo_id, max_size=160):
        """生成 PPM 缩略图：PNG/PPM/PGM 真缩放(最近邻灰度→彩色PPM)；其余格式生成占位图(按哈希配色)。
        返回 (路径, 是否真实缩放)。"""
        p = self.get(photo_id)
        out = self.home / "thumbs" / f"{p.id}_{max_size}.ppm"
        ext = Path(p.path).suffix.lower()
        img = None
        if Path(p.path).exists():
            img = _read_pnm(p.path) if ext in (".ppm", ".pgm") else (_read_png_gray(p.path) if ext == ".png" else None)
        if img:
            w, h, gray = img
            scale = min(1.0, max_size / max(w, h, 1))
            tw, th = max(1, int(w*scale)), max(1, int(h*scale))
            body = bytearray()
            for y in range(th):
                sy = min(h-1, int(y/scale)) if scale else 0
                for x in range(tw):
                    sx = min(w-1, int(x/scale)) if scale else 0
                    v = gray[sy*w+sx]; body += bytes((v, v, v))
            out.write_bytes(f"P6\n{tw} {th}\n255\n".encode() + bytes(body)); return out, True
        # 占位：按 sha 配色渐变，尺寸按原图比例
        seed = int((p.sha256 or "0")[:6], 16)
        r0, g0, b0 = (seed >> 16) & 255, (seed >> 8) & 255, seed & 255
        tw = max_size; th = max(1, int(max_size * (p.height or 3) / (p.width or 4))) if p.width else max_size*3//4
        th = min(th, max_size)
        body = bytearray()
        for y in range(th):
            for x in range(tw):
                body += bytes((min(255,(r0+x*255//max(tw,1))//2+64), min(255,(g0+y*255//max(th,1))//2+64), b0//2+64))
        out.write_bytes(f"P6\n{tw} {th}\n255\n".encode() + bytes(body)); return out, False


    # ---- 回收站式标记（学 Google Photos Trash / Apple Recently Deleted / Immich Trash）----
    # 只在库里打标记：原图永不删除、不移动；恢复后相册/标签/评分关系原样回来。
    def trash(self, photo_ids):
        ids = [int(i) for i in photo_ids]
        for i in ids: self.get(i)
        n = 0
        for i in ids:
            n += self.db.execute("UPDATE photos SET trashed_at=? WHERE id=? AND trashed_at IS NULL",
                                 (time.time(), i)).rowcount
        self.db.commit(); return n
    def restore(self, photo_ids):
        ids = [int(i) for i in photo_ids]
        for i in ids: self.get(i)
        n = 0
        for i in ids:
            n += self.db.execute("UPDATE photos SET trashed_at=NULL WHERE id=? AND trashed_at IS NOT NULL",
                                 (i,)).rowcount
        self.db.commit(); return n
    def trashed(self):
        return self.list_photos("trashed_at DESC, id DESC", only_trashed=True)
    def empty_trash(self, older_than_days=None, now=None):
        """清回收站记录（只删库记录，原文件不动）。older_than_days 如 30 学 Google/Apple。"""
        rows = self.trashed()
        if older_than_days is not None:
            if int(older_than_days) < 0: raise ValueError("天数不能为负")
            cutoff = (now if now is not None else time.time()) - int(older_than_days) * 86400
            rows = [p for p in rows if (p.trashed_at or 0) <= cutoff]
        for p in rows: self.remove_from_library(p.id)
        return len(rows)

    # ---- 人物/地点聚合（学 Immich/Apple People&Places、digiKam 人物/地点维度）----
    # 人物为手动标注（纯标准库无人脸模型，不冒充识别）；地点手动名优先，无名时 GPS 网格聚类。
    @staticmethod
    def _gps_place(p):
        lat, lon = (p.exif or {}).get("gps_lat"), (p.exif or {}).get("gps_lon")
        if isinstance(lat, (int, float)) and isinstance(lon, (int, float)):
            return f"GPS {lat:.2f},{lon:.2f}"  # 约 1km 网格，同地照片自动成组
        return ""
    def set_people(self, photo_id, people):
        people = sorted({t.strip() for t in people if t and t.strip()})
        self.get(photo_id)
        self.db.execute("UPDATE photos SET people=? WHERE id=?",
                        (json.dumps(people, ensure_ascii=False), int(photo_id)))
        self.db.commit(); return self.get(photo_id)
    def add_people(self, photo_id, people):
        return self.set_people(photo_id, self.get(photo_id).people + list(people))
    def remove_people(self, photo_id, people):
        drop = set(people)
        return self.set_people(photo_id, [t for t in self.get(photo_id).people if t not in drop])
    def describe(self, photo_id, caption=None, place=None, people=None):
        """写说明/地点/人物（只存库，不改原图 EXIF；要带走用 XMP sidecar 副本）。"""
        self.get(photo_id)
        if caption is not None:
            self.db.execute("UPDATE photos SET caption=? WHERE id=?", (str(caption), int(photo_id)))
        if place is not None:
            self.db.execute("UPDATE photos SET place=? WHERE id=?", (str(place).strip(), int(photo_id)))
        self.db.commit()
        if people is not None: return self.set_people(photo_id, people)
        return self.get(photo_id)
    def people_index(self):
        from collections import Counter
        c = Counter(t for p in self.list_photos() for t in p.people)
        return sorted(c.items(), key=lambda kv: (-kv[1], kv[0]))
    def places_index(self):
        from collections import Counter
        c, src = Counter(), {}
        for p in self.list_photos():
            label = p.place or self._gps_place(p)
            if label:
                c[label] += 1; src[label] = "manual" if p.place else "gps"
        return [{"place": k, "count": c[k], "source": src[k]}
                for k in sorted(c, key=lambda k: (-c[k], k))]
    def photos_by_person(self, name): return self.search(person=name)
    def photos_by_place(self, place): return self.search(place=place)

    # ---- 批量操作（学 digiKam/Shotwell 批量标签）：先全校验 id 再动手，不做一半 ----
    def _check_ids(self, photo_ids):
        ids = [int(i) for i in photo_ids]
        if not ids: raise ValueError("至少选一张照片")
        for i in ids: self.get(i)
        return ids
    def bulk_tag(self, photo_ids, tags, mode="add"):
        if mode not in ("add", "remove", "set"): raise ValueError("mode 须 add/remove/set")
        ids = self._check_ids(photo_ids)
        for i in ids:
            (self.add_tags if mode == "add" else self.remove_tags if mode == "remove"
             else self.set_tags)(i, tags)
        return len(ids)
    def bulk_rate(self, photo_ids, rating):
        if not 0 <= int(rating) <= 5: raise ValueError("评分须 0-5 星")
        ids = self._check_ids(photo_ids)
        for i in ids: self.set_rating(i, rating)
        return len(ids)
    def bulk_favorite(self, photo_ids, value=True):
        ids = self._check_ids(photo_ids)
        for i in ids: self.set_favorite(i, value)
        return len(ids)
    def bulk_people(self, photo_ids, people, mode="add"):
        if mode not in ("add", "remove", "set"): raise ValueError("mode 须 add/remove/set")
        ids = self._check_ids(photo_ids)
        for i in ids:
            (self.add_people if mode == "add" else self.remove_people if mode == "remove"
             else self.set_people)(i, people)
        return len(ids)

    # ---- 相似成组（学 digiKam 相似/连拍分组、Cullstack stack）：传递闭包成组 ----
    @staticmethod
    def _keeper_score(p):
        return ((p.width or 0) * (p.height or 0), len(p.exif or {}),
                1 if p.favorite else 0, p.rating, len(p.tags), -p.id)
    def similar_groups(self, max_distance=5):
        """感知哈希距离<=N 的照片用 union-find 成组（A~B、B~C 则同组），每组给建议保留。
        精确重复（同 SHA）不靠此分组，仍看 duplicate_report。只报告不删图。"""
        rows = [p for p in self.list_photos() if p.ahash]
        parent = {p.id: p.id for p in rows}
        def find(x):
            while parent[x] != x: parent[x] = parent[parent[x]]; x = parent[x]
            return x
        for i, a in enumerate(rows):
            for b in rows[i+1:]:
                if a.sha256 != b.sha256 and hamming(a.ahash, b.ahash) <= max_distance:
                    parent[find(a.id)] = find(b.id)
        groups = {}
        for p in rows: groups.setdefault(find(p.id), []).append(p)
        out = []
        for g in groups.values():
            if len(g) < 2: continue
            g = sorted(g, key=lambda p: p.id)
            keeper = max(g, key=self._keeper_score)
            maxd = max(hamming(a.ahash, b.ahash) for i, a in enumerate(g) for b in g[i+1:])
            out.append({"photos": g, "keeper_id": keeper.id, "max_distance": maxd})
        return sorted(out, key=lambda r: (-len(r["photos"]), r["photos"][0].id))

    # ---- 那年今日（学 Google/Apple/Immich/Ente Memories）----
    def memories(self, on=None):
        """往年同一月日的照片（不含今年/未来年），按年份倒序。on: date 或 'YYYY-MM-DD'。"""
        if on is None: ref = date.today()
        elif isinstance(on, str): ref = date.fromisoformat(on)
        else: ref = on
        md = f"{ref.month:02d}-{ref.day:02d}"
        rows = [p for p in self.list_photos()
                if len(p.taken_at) >= 10 and p.taken_at[5:10] == md
                and p.taken_at[:4].isdigit() and int(p.taken_at[:4]) < ref.year]
        return sorted(rows, key=lambda p: (p.taken_at, p.id), reverse=True)

    # ---- 完整性校验 + 备份导出/校验（学 photoboggan Integrity Check、Ente 无锁定导出）----
    @staticmethod
    def _sha256_file(path):
        h = hashlib.sha256()
        with open(path, "rb") as fh:
            for chunk in iter(lambda: fh.read(1 << 20), b""): h.update(chunk)
        return h.hexdigest()
    def verify_library(self):
        """重算原图 SHA256 与登记值对比：ok/missing/changed（原图被外部改过会报 changed）。"""
        ok, missing, changed = [], [], []
        for p in self.list_photos(include_trashed=True):
            if not Path(p.path).exists(): missing.append(p.id)
            elif self._sha256_file(p.path) != p.sha256: changed.append(p.id)
            else: ok.append(p.id)
        return {"ok": ok, "missing": missing, "changed": changed,
                "ok_count": len(ok), "missing_count": len(missing), "changed_count": len(changed)}
    def backup_zip(self, dest, include_trashed=False):
        """导出备份包：原图副本 + manifest.json（哈希/标签/评分/人物/地点/相册），可 verify-backup 校验。
        不覆盖已有文件；缺失原图跳过并报告。"""
        dest = Path(dest)
        if dest.exists(): raise ValueError(f"目标已存在，不覆盖：{dest}（换个文件名）")
        dest.parent.mkdir(parents=True, exist_ok=True)
        rows = self.list_photos(include_trashed=include_trashed)
        album_map = {}
        for name, _c in self.list_albums():
            for p in self.album_photos(name): album_map.setdefault(p.id, []).append(name)
        entries, skipped = [], []
        with zipfile.ZipFile(dest, "w", zipfile.ZIP_DEFLATED) as z:
            for p in rows:
                if not Path(p.path).exists(): skipped.append(p.id); continue
                arc = f"files/{p.id}_{p.name}"
                z.write(p.path, arc)
                d = p.to_dict(); d["arcname"] = arc; d["albums"] = album_map.get(p.id, [])
                entries.append(d)
            manifest = {"app": "puppy-photos", "version": "1.1.0",
                        "created_at": datetime.now().isoformat(sep=" ", timespec="seconds"),
                        "photos": entries,
                        "smart_albums": [{"name": n, "rule": r} for n, _c, r in self.list_smart_albums()]}
            z.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2))
        return {"dest": str(dest), "exported": len(entries), "skipped_missing": skipped}
    @staticmethod
    def verify_backup(path):
        """校验备份包：逐文件重算 SHA256 对 manifest；报 missing/corrupt/extra。"""
        path = Path(path)
        if not path.exists(): raise ValueError(f"备份包不存在：{path}")
        with zipfile.ZipFile(path) as z:
            names = set(z.namelist())
            if "manifest.json" not in names: raise ValueError("不是小狗相册备份包（缺 manifest.json）")
            manifest = json.loads(z.read("manifest.json").decode("utf-8"))
            ok, missing, corrupt = [], [], []
            expected = set()
            for e in manifest.get("photos", []):
                arc = e.get("arcname", ""); expected.add(arc)
                if arc not in names: missing.append(e.get("id")); continue
                h = hashlib.sha256()
                with z.open(arc) as fh:
                    for chunk in iter(lambda: fh.read(1 << 20), b""): h.update(chunk)
                (ok if h.hexdigest() == e.get("sha256") else corrupt).append(e.get("id"))
            extra = sorted(names - expected - {"manifest.json"})
        return {"ok": ok, "missing": missing, "corrupt": corrupt, "extra": extra,
                "ok_count": len(ok), "missing_count": len(missing),
                "corrupt_count": len(corrupt), "extra_count": len(extra),
                "valid": not missing and not corrupt}
    def write_xmp_sidecar(self, photo_id, dest_dir=None):
        """XMP sidecar 只写副本（学 darktable/digiKam）：标签/人物/评分/说明/地点进 .xmp，
        原图一字节不动。默认写到数据目录 sidecars/，不往原图旁边塞文件。"""
        p = self.get(photo_id)
        dest = Path(dest_dir) if dest_dir else (self.home / "sidecars")
        dest.mkdir(parents=True, exist_ok=True)
        subjects = sorted(set(p.tags) | set(p.people))
        bag = "".join(f"<rdf:li>{_xml_escape(t)}</rdf:li>" for t in subjects)
        lines = ['<?xml version="1.0" encoding="UTF-8"?>',
               '<x:xmpmeta xmlns:x="adobe:ns:meta/">',
               '<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">',
               '<rdf:Description rdf:about="" xmlns:dc="http://purl.org/dc/elements/1.1/"'
               ' xmlns:xmp="http://ns.adobe.com/xap/1.0/"'
               ' xmlns:puppy="https://example.invalid/puppy-photos/1.0/">',
               f"<dc:subject><rdf:Bag>{bag}</rdf:Bag></dc:subject>",
               f"<xmp:Rating>{p.rating}</xmp:Rating>",
               '<dc:description><rdf:Alt><rdf:li xml:lang="x-default">'
               f"{_xml_escape(p.caption)}</rdf:li></rdf:Alt></dc:description>",
               f"<puppy:place>{_xml_escape(p.place)}</puppy:place>",
               f"<puppy:people>{_xml_escape(','.join(p.people))}</puppy:people>",
               f"<puppy:source>{_xml_escape(p.name)}</puppy:source>",
               "</rdf:Description>", "</rdf:RDF>", "</x:xmpmeta>", ""]
        xml = chr(10).join(lines)
        out = dest / f"{p.id}_{Path(p.name).stem}.xmp"
        out.write_text(xml, encoding="utf-8")
        return out

    def export_json(self, dest):
        data = {"photos": [p.to_dict() for p in self.list_photos()],
                "albums": [{"name": n, "photo_ids": [p.id for p in self.album_photos(n)]}
                           for n, _ in self.list_albums()],
                "smart_albums": [{"name": n, "rule": rule,
                                   "photo_ids": [p.id for p in self.smart_album_photos(n)]}
                                  for n, _c, rule in self.list_smart_albums()],
                "trashed_photo_ids": [p.id for p in self.trashed()],
                "people": [{"name": n, "count": c} for n, c in self.people_index()],
                "places": self.places_index()}
        Path(dest).write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        return Path(dest)
