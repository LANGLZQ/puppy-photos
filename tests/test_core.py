import os, struct, sys, tempfile, time, unittest, zlib
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent.parent))
from photoscore.core import PhotoLibrary, parse_dimensions, parse_exif, average_hash, hamming
from photoscore.cli import main as cli_main

def write_png(path, w, h, rgb_fn):
    raw = b""
    for y in range(h):
        raw += b"\x00" + b"".join(bytes(rgb_fn(x, y)) for x in range(w))
    def chunk(typ, data):
        c = typ + data
        return struct.pack(">I", len(data)) + c + struct.pack(">I", zlib.crc32(c) & 0xffffffff)
    Path(path).write_bytes(b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))

def write_jpeg_exif(path, w=4000, h=3000):
    # 最小 JPEG：SOI + APP1(EXIF: Make/Model/DateTimeOriginal) + SOF0 + EOI（够解析头/EXIF）
    def ascii_entry(tag, s, off): return struct.pack("<HHI", tag, 2, len(s)+1) + struct.pack("<I", off), s.encode()+b"\x00"
    make, model, dt = "Canon", "Canon EOS R5", "2024:05:01 10:20:30"
    # TIFF: header(8) IFD0(2+3*12+4) ExifIFD(2+1*12+4) 然后字符串区
    ifd0_off, exif_off = 8, 8 + 2 + 3*12 + 4
    str_off = exif_off + 2 + 12 + 4
    entries, blobs, cur = [], [], str_off
    for tag, s in ((0x010F, make), (0x0110, model)):
        e, blob = ascii_entry(tag, s, cur); entries.append(e); blobs.append(blob); cur += len(blob)
    entries.append(struct.pack("<HHII", 0x8769, 4, 1, exif_off))
    dt_e, dt_blob = ascii_entry(0x9003, dt, cur); blobs.append(dt_blob)
    tiff = (b"II*\x00" + struct.pack("<I", ifd0_off)
            + struct.pack("<H", 3) + b"".join(entries) + struct.pack("<I", 0)
            + struct.pack("<H", 1) + dt_e + struct.pack("<I", 0) + b"".join(blobs))
    app1 = b"Exif\x00\x00" + tiff
    sof = struct.pack(">HBHHB", 8+3, 8, h, w, 1) + b"\x01\x11\x00"
    Path(path).write_bytes(b"\xff\xd8\xff\xe1" + struct.pack(">H", len(app1)+2) + app1
                           + b"\xff\xc0" + sof + b"\xff\xd9")

class TestPhotos(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); root = Path(self.tmp.name)
        self.src = root / "src"; (self.src / "sub").mkdir(parents=True)
        write_png(self.src / "20240115_cat.png", 16, 12, lambda x, y: (x*16, y*20, 128))
        write_png(self.src / "sub" / "dog.png", 8, 8, lambda x, y: (255, 255, 255) if x < 4 else (0, 0, 0))
        # 与 cat 完全相同内容 -> 精确重复
        (self.src / "cat_copy.png").write_bytes((self.src / "20240115_cat.png").read_bytes())
        # 与 dog 近似（只差一像素）-> 感知哈希近似
        write_png(self.src / "dog2.png", 8, 8, lambda x, y: (250, 250, 250) if x < 4 else (5, 5, 5))
        write_jpeg_exif(self.src / "IMG_0001.jpg")
        (self.src / "note.txt").write_text("不是图片")
        # PPM
        (self.src / "plain.ppm").write_bytes(b"P6\n4 2\n255\n" + bytes([255,0,0]*8))
        os.utime(self.src / "sub" / "dog.png", (1700000000, 1700000000))  # 2023-11
        self.lib = PhotoLibrary(root / "lib")
    def tearDown(self): self.lib.close(); self.tmp.cleanup()

    def test_import_index_dimensions_exif(self):
        r = self.lib.import_path(self.src)
        self.assertEqual((r["added"], r["total_files"]), (6, 6))  # txt 不算
        self.assertEqual(self.lib.import_path(self.src)["updated"], 6)  # 重扫不重复
        self.assertEqual(self.lib.count(), 6)
        jpg = self.lib.search("IMG_0001")[0]
        self.assertEqual((jpg.width, jpg.height, jpg.ext), (4000, 3000, "jpeg"))
        self.assertEqual(jpg.camera, "Canon Canon EOS R5")
        self.assertEqual(jpg.taken_at, "2024-05-01 10:20:30")  # EXIF 优先
        cat = self.lib.search("20240115")[0]
        self.assertEqual((cat.width, cat.height), (16, 12))
        self.assertTrue(cat.taken_at.startswith("2024-01-15"))  # 文件名日期
        self.assertTrue(cat.ahash and len(cat.sha256) == 64)
        self.assertEqual(parse_dimensions(self.src / "plain.ppm")[:2], (4, 2))
        self.assertEqual(parse_exif(self.src / "IMG_0001.jpg")["model"], "Canon EOS R5")

    def test_timeline_search_tags_favorite(self):
        self.lib.import_path(self.src)
        tl = dict((k, len(v)) for k, v in self.lib.timeline())
        self.assertEqual(tl.get("2024-05"), 1); self.assertGreaterEqual(tl.get("2024-01", 0), 1)
        self.assertTrue(all(len(k) == 7 for k in tl))
        cat = self.lib.search("cat.png")[0]
        self.lib.add_tags(cat.id, ["猫", "宠物"]); self.lib.add_tags(cat.id, ["猫"])
        self.assertEqual(self.lib.get(cat.id).tags, ["宠物", "猫"])
        self.assertEqual([p.id for p in self.lib.search(tag="猫")], [cat.id])
        self.assertEqual([p.id for p in self.lib.search("宠物")], [cat.id])
        self.lib.remove_tags(cat.id, ["宠物"]); self.assertEqual(self.lib.get(cat.id).tags, ["猫"])
        self.assertTrue(self.lib.toggle_favorite(cat.id).favorite)
        self.assertEqual([p.id for p in self.lib.search(favorite=True)], [cat.id])
        self.assertTrue(self.lib.search(camera="Canon"))
        self.assertTrue(self.lib.search(date_from="2024-05-01", date_to="2024-05-31"))
        self.assertIn(("猫", 1), self.lib.all_tags())

    def test_albums(self):
        self.lib.import_path(self.src)
        self.lib.create_album("旅行")
        with self.assertRaises(ValueError): self.lib.create_album("旅行")
        ids = [p.id for p in self.lib.list_photos()[:2]]
        self.assertEqual(self.lib.album_add("旅行", ids), 2)
        self.assertEqual(self.lib.album_add("旅行", ids), 0)  # 重复加入不计数
        self.assertEqual(self.lib.list_albums(), [("旅行", 2)])
        self.assertEqual(len(self.lib.album_photos("旅行")), 2)
        # 一图多册
        self.lib.create_album("精选"); self.lib.album_add("精选", ids[:1])
        self.assertEqual(len(self.lib.search(album="精选")), 1)
        self.assertEqual(self.lib.album_remove("旅行", ids[:1]), 1)
        self.lib.delete_album("旅行")
        self.assertEqual(self.lib.count(), 6)  # 删相册不删照片
        with self.assertRaises(KeyError): self.lib.album_add("不存在", ids)

    def test_duplicates_and_similar(self):
        self.lib.import_path(self.src)
        groups = self.lib.duplicates()
        self.assertEqual(len(groups), 1); self.assertEqual(len(groups[0]), 2)
        pairs = self.lib.similar(5)
        self.assertTrue(any({a.name, b.name} == {"dog.png", "dog2.png"} for _, a, b in pairs))
        a1, a2 = average_hash(self.src/"sub"/"dog.png"), average_hash(self.src/"dog2.png")
        self.assertLessEqual(hamming(a1, a2), 5)
        self.assertIsNone(average_hash(self.src/"IMG_0001.jpg"))  # JPEG 无解码器，诚实 None

    def test_thumbnail_stats_export_missing_remove(self):
        self.lib.import_path(self.src)
        png = self.lib.search("cat.png")[0]; jpg = self.lib.search("IMG")[0]
        path, real = self.lib.thumbnail(png.id, 8)
        self.assertTrue(real and path.read_bytes()[:2] == b"P6")
        path2, real2 = self.lib.thumbnail(jpg.id, 80)
        self.assertFalse(real2); self.assertTrue(path2.exists())  # JPEG 占位图
        st = self.lib.stats()
        self.assertEqual((st["total"], st["duplicate_groups"]), (6, 1))
        out = self.lib.export_json(Path(self.tmp.name) / "out.json")
        self.assertIn("cat", out.read_text(encoding="utf-8"))
        (self.src / "plain.ppm").unlink()
        self.assertEqual(len(self.lib.missing()), 1)
        self.lib.remove_from_library(png.id)
        self.assertTrue((self.src / "20240115_cat.png").exists())  # 原文件不动

    def test_cli_flow(self):
        home = str(Path(self.tmp.name) / "clilib")
        self.assertEqual(cli_main(["--home", home, "import", str(self.src)]), 0)
        self.assertEqual(cli_main(["--home", home, "timeline"]), 0)
        self.assertEqual(cli_main(["--home", home, "album-create", "家人"]), 0)
        self.assertEqual(cli_main(["--home", home, "search", "cat"]), 0)
        self.assertEqual(cli_main(["--home", home, "dup", "--similar", "5"]), 0)
        self.assertEqual(cli_main(["--home", home, "stats"]), 0)
        self.assertEqual(cli_main(["--home", home, "version"]), 0)
        self.assertEqual(cli_main(["--home", home, "import", "/不存在/xyz"]), 1)

if __name__ == "__main__":
    unittest.main()

class TestV11(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); root = Path(self.tmp.name)
        self.src = root / "src"; (self.src / "旅行").mkdir(parents=True)
        write_png(self.src / "旅行" / "a.png", 16, 12, lambda x, y: (200, 100, 50))
        (self.src / "a_copy.png").write_bytes((self.src / "旅行" / "a.png").read_bytes())
        write_png(self.src / "b.png", 8, 8, lambda x, y: (10, 20, 30))
        self.lib = PhotoLibrary(root / "lib"); self.lib.import_path(self.src)
    def tearDown(self): self.lib.close(); self.tmp.cleanup()
    def test_rating_and_search(self):
        a = self.lib.search("a.png")[0]
        self.assertEqual(self.lib.set_rating(a.id, 5).rating, 5)
        with self.assertRaises(ValueError): self.lib.set_rating(a.id, 6)
        self.assertEqual([p.id for p in self.lib.search(min_rating=4)], [a.id])
        self.lib.import_path(self.src)  # 重扫保留评分
        self.assertEqual(self.lib.get(a.id).rating, 5)
    def test_smart_album_live(self):
        a = self.lib.search("a.png")[0]
        self.lib.add_tags(a.id, ["猫"]); self.lib.set_rating(a.id, 5)
        self.lib.create_smart_album("精选猫", {"tag": "猫", "min_rating": 4})
        self.assertEqual([p.id for p in self.lib.smart_album_photos("精选猫")], [a.id])
        self.assertEqual(self.lib.list_smart_albums()[0][1], 1)
        self.assertEqual(self.lib.list_albums(), [])  # 手动相册列表不混入
        b = self.lib.search("b.png")[0]
        self.lib.add_tags(b.id, ["猫"]); self.lib.set_rating(b.id, 5)
        self.assertEqual(len(self.lib.smart_album_photos("精选猫")), 2)  # 实时自动入册
        with self.assertRaises(ValueError): self.lib.album_add("精选猫", [b.id])
        with self.assertRaises(ValueError): self.lib.create_smart_album("空", {})
        with self.assertRaises(ValueError): self.lib.create_smart_album("坏", {"nope": 1})
        self.lib.delete_album("精选猫"); self.assertEqual(self.lib.count(), 3)
    def test_folders_and_dup_keeper(self):
        folders = dict((d, c) for d, c, _b in self.lib.folders())
        self.assertTrue(any(d.endswith("旅行") and c == 1 for d, c in folders.items()))
        self.assertEqual(len(self.lib.search(folder="旅行")), 1)
        rep = self.lib.duplicate_report()
        self.assertEqual(len(rep), 1)
        self.assertIn(rep[0]["keeper_id"], [p.id for p in rep[0]["photos"]])
        self.assertGreater(rep[0]["wasted_bytes"], 0)
        # 只报告不删：原图都还在
        self.assertTrue((self.src / "a_copy.png").exists())
    def test_cli_v11(self):
        home = str(Path(self.tmp.name) / "clilib")
        self.assertEqual(cli_main(["--home", home, "import", str(self.src)]), 0)
        self.assertEqual(cli_main(["--home", home, "rate", "1", "4"]), 0)
        self.assertEqual(cli_main(["--home", home, "smart-create", "高分", "--min-rating", "4"]), 0)
        self.assertEqual(cli_main(["--home", home, "smart-list"]), 0)
        self.assertEqual(cli_main(["--home", home, "smart-show", "高分"]), 0)
        self.assertEqual(cli_main(["--home", home, "folders"]), 0)
        self.assertEqual(cli_main(["--home", home, "search", "", "--min-rating", "4"]), 0)


class TestEvening20261223(unittest.TestCase):
    """2026-12-23 晚轮：回收站/人物地点聚合/批量/备份校验/相似成组/那年今日/XMP副本。"""
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); root = Path(self.tmp.name)
        self.src = root / "src"; self.src.mkdir(parents=True)
        write_png(self.src / "20201223_old.png", 16, 12, lambda x, y: (200, 100, 50))
        write_png(self.src / "20231223_mid.png", 16, 12, lambda x, y: (201, 100, 50))
        write_png(self.src / "dog.png", 8, 8, lambda x, y: (255, 255, 255) if x < 4 else (0, 0, 0))
        write_png(self.src / "dog2.png", 8, 8, lambda x, y: (250, 250, 250) if x < 4 else (5, 5, 5))
        write_png(self.src / "dog3.png", 8, 8, lambda x, y: (245, 245, 245) if x < 4 else (10, 10, 10))
        self.lib = PhotoLibrary(root / "lib"); self.lib.import_path(self.src)
    def tearDown(self): self.lib.close(); self.tmp.cleanup()

    def test_trash_restore_empty(self):
        dog = self.lib.search("dog.png")[0]
        self.lib.create_album("宠物"); self.lib.album_add("宠物", [dog.id])
        self.assertEqual(self.lib.trash([dog.id]), 1)
        self.assertEqual(self.lib.trash([dog.id]), 0)  # 重复标记不计数
        self.assertNotIn(dog.id, [p.id for p in self.lib.list_photos()])
        self.assertEqual(self.lib.search("dog.png"), [])
        self.assertEqual(len(self.lib.search("dog.png", include_trashed=True)), 1)
        self.assertEqual(self.lib.list_albums(), [("宠物", 0)])  # 相册计数不含回收站
        self.assertEqual(self.lib.stats()["trashed"], 1)
        self.assertTrue((self.src / "dog.png").exists())  # 原图永不删
        self.lib.import_path(self.src)  # 重扫不把回收站照片复活
        self.assertEqual(len(self.lib.trashed()), 1)
        self.assertEqual(self.lib.restore([dog.id]), 1)
        self.assertEqual(self.lib.list_albums(), [("宠物", 1)])  # 关系原样回来
        self.lib.trash([dog.id])
        self.assertEqual(self.lib.empty_trash(older_than_days=30), 0)  # 未到期不清
        self.assertEqual(self.lib.empty_trash(older_than_days=0,
                                             now=time.time() + 10), 1)
        self.assertTrue((self.src / "dog.png").exists())  # 清记录仍不删原图
        with self.assertRaises(KeyError): self.lib.trash([99999])

    def test_people_places_aggregation(self):
        a = self.lib.search("20201223")[0]; b = self.lib.search("20231223")[0]
        self.lib.add_people(a.id, ["妈妈", "爸爸"]); self.lib.add_people(b.id, ["妈妈"])
        self.lib.describe(a.id, place="老家", caption="冬至 <饺子>")
        self.assertEqual(self.lib.people_index()[0], ("妈妈", 2))
        self.assertEqual([p.id for p in self.lib.photos_by_person("爸爸")], [a.id])
        self.assertEqual([p.id for p in self.lib.photos_by_place("老家")], [a.id])
        self.assertIn({"place": "老家", "count": 1, "source": "manual"},
                      self.lib.places_index())
        # GPS 网格聚类：无手动地点时按约1km网格成组
        import json as _json
        self.lib.db.execute("UPDATE photos SET exif=? WHERE id=?",
                            (_json.dumps({"gps_lat": 39.9042, "gps_lon": 116.4074}), b.id))
        self.lib.db.commit()
        self.assertIn({"place": "GPS 39.90,116.41", "count": 1, "source": "gps"},
                      self.lib.places_index())
        self.assertEqual([p.id for p in self.lib.search(place="GPS 39.90,116.41")], [b.id])
        self.lib.create_smart_album("妈妈的照片", {"person": "妈妈"})
        self.assertEqual(len(self.lib.smart_album_photos("妈妈的照片")), 2)
        self.lib.remove_people(a.id, ["爸爸"])
        self.assertEqual(self.lib.get(a.id).people, ["妈妈"])

    def test_bulk_ops_atomic(self):
        ids = [p.id for p in self.lib.list_photos()[:3]]
        self.assertEqual(self.lib.bulk_tag(ids, ["批量", "精选"]), 3)
        self.assertTrue(all("批量" in self.lib.get(i).tags for i in ids))
        self.lib.bulk_tag(ids, ["精选"], mode="remove")
        self.assertTrue(all("精选" not in self.lib.get(i).tags for i in ids))
        self.assertEqual(self.lib.bulk_rate(ids, 4), 3)
        self.assertEqual(self.lib.bulk_favorite(ids, True), 3)
        self.assertEqual(self.lib.bulk_people(ids, ["家人"]), 3)
        with self.assertRaises(KeyError):  # 含坏 id 时整批不动
            self.lib.bulk_tag(ids + [99999], ["不该出现"])
        self.assertTrue(all("不该出现" not in self.lib.get(i).tags for i in ids))
        with self.assertRaises(ValueError): self.lib.bulk_rate(ids, 9)
        with self.assertRaises(ValueError): self.lib.bulk_tag([], ["x"])

    def test_similar_groups_and_memories(self):
        groups = self.lib.similar_groups(5)
        dog_group = [g for g in groups
                     if {p.name for p in g["photos"]} >= {"dog.png", "dog2.png", "dog3.png"}]
        self.assertEqual(len(dog_group), 1)  # 三张近似成一组而非三对
        self.assertIn(dog_group[0]["keeper_id"], [p.id for p in dog_group[0]["photos"]])
        mem = self.lib.memories("2026-12-23")
        self.assertEqual([p.name for p in mem],
                         ["20231223_mid.png", "20201223_old.png"])  # 往年同日、年份倒序
        self.assertEqual(self.lib.memories("2026-01-01"), [])

    def test_backup_verify_and_library_verify(self):
        a = self.lib.search("20201223")[0]
        self.lib.add_tags(a.id, ["回忆"]); self.lib.set_rating(a.id, 5)
        dest = Path(self.tmp.name) / "backup.zip"
        r = self.lib.backup_zip(dest)
        self.assertEqual(r["exported"], 5)
        v = PhotoLibrary.verify_backup(dest)
        self.assertTrue(v["valid"] and v["ok_count"] == 5)
        with self.assertRaises(ValueError): self.lib.backup_zip(dest)  # 不覆盖
        # 篡改备份包内一张图 -> 校验报 corrupt
        import zipfile as _zf
        bad = Path(self.tmp.name) / "bad.zip"
        with _zf.ZipFile(dest) as zin, _zf.ZipFile(bad, "w") as zout:
            for item in zin.namelist():
                data = zin.read(item)
                if item.endswith("20201223_old.png"): data = data + b"x"
                zout.writestr(item, data)
        v2 = PhotoLibrary.verify_backup(bad)
        self.assertFalse(v2["valid"]); self.assertEqual(v2["corrupt"], [a.id])
        # 库完整性：外部改图报 changed，删图报 missing
        self.assertEqual(self.lib.verify_library()["ok_count"], 5)
        (self.src / "dog3.png").write_bytes(b"changed")
        (self.src / "dog2.png").unlink()
        rep = self.lib.verify_library()
        self.assertEqual(rep["changed_count"], 1); self.assertEqual(rep["missing_count"], 1)

    def test_xmp_sidecar_only_copy(self):
        a = self.lib.search("20201223")[0]
        self.lib.add_tags(a.id, ["回忆"]); self.lib.add_people(a.id, ["妈妈"])
        self.lib.describe(a.id, place="老家", caption="a<b & c")
        self.lib.set_rating(a.id, 4)
        before = (self.src / "20201223_old.png").read_bytes()
        out = self.lib.write_xmp_sidecar(a.id)
        text = out.read_text(encoding="utf-8")
        self.assertIn("回忆", text); self.assertIn("妈妈", text)
        self.assertIn("<xmp:Rating>4</xmp:Rating>", text)
        self.assertIn("a&lt;b &amp; c", text)  # XML 转义
        self.assertEqual((self.src / "20201223_old.png").read_bytes(), before)  # 原图不动

    def test_cli_evening(self):
        home = str(Path(self.tmp.name) / "clilib")
        dest = str(Path(self.tmp.name) / "cli-backup.zip")
        for argv in (["import", str(self.src)], ["person", "1", "妈妈,爸爸"],
                     ["people"], ["place", "1", "老家"], ["places"],
                     ["caption", "1", "说明"], ["batch-tag", "--tags", "批量", "1", "2"],
                     ["batch-rate", "5", "1", "2"], ["batch-fav", "1", "2"],
                     ["batch-person", "--names", "家人", "1", "2"],
                     ["search", "", "--person", "妈妈"], ["similar-groups"],
                     ["memories", "--date", "2026-12-23"], ["verify"],
                     ["backup", dest], ["verify-backup", dest], ["sidecar", "1"],
                     ["trash", "3"], ["trash-list"], ["restore", "3"],
                     ["trash", "3"], ["trash-empty", "--older-than", "30"],
                     ["stats"]):
            self.assertEqual(cli_main(["--home", home] + argv), 0, argv)
        self.assertEqual(cli_main(["--home", home, "backup", dest]), 1)  # 不覆盖
