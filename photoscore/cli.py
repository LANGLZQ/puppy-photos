import argparse, json, sys
from .core import PhotoLibrary

def _fmt(p):
    wh = f"{p.width}x{p.height}" if p.width else "?x?"
    return (f"{'★' if p.favorite else ' '} #{p.id} {p.taken_at[:16]} {wh} {p.size}B "
            f"{p.name} {'★'*p.rating if p.rating else ''} tags={','.join(p.tags) or '-'} {p.camera}".rstrip())

def main(argv=None):
    ap = argparse.ArgumentParser(prog="puppy-photos", description="小狗相册：本地照片索引/时间线/相册/去重")
    ap.add_argument("--home", help="数据目录（默认 ~/.puppy-photos 或环境变量 PUPPY_PHOTOS_HOME）")
    sub = ap.add_subparsers(dest="cmd")
    sub.add_parser("gui"); sub.add_parser("list"); sub.add_parser("stats"); sub.add_parser("version")
    sub.add_parser("albums"); sub.add_parser("tags"); sub.add_parser("missing")
    sub.add_parser("folders"); sub.add_parser("smart-list")
    sub.add_parser("trash-list"); sub.add_parser("people"); sub.add_parser("places")
    sub.add_parser("verify")
    i = sub.add_parser("import"); i.add_argument("path"); i.add_argument("--no-recursive", action="store_true")
    t = sub.add_parser("timeline"); t.add_argument("--by", choices=["month", "day"], default="month")
    s = sub.add_parser("search"); s.add_argument("query", nargs="?", default="")
    s.add_argument("--tag"); s.add_argument("--fav", action="store_true"); s.add_argument("--album")
    s.add_argument("--from", dest="date_from"); s.add_argument("--to", dest="date_to"); s.add_argument("--camera")
    s.add_argument("--min-rating", type=int); s.add_argument("--folder"); s.add_argument("--ext")
    s.add_argument("--person"); s.add_argument("--place")
    s.add_argument("--include-trashed", action="store_true")
    for name in ("show", "fav", "thumb", "remove"):
        q = sub.add_parser(name); q.add_argument("id", type=int)
    tg = sub.add_parser("tag"); tg.add_argument("id", type=int); tg.add_argument("tags", help="逗号分隔，追加")
    tg.add_argument("--set", action="store_true", help="替换全部标签"); tg.add_argument("--remove", action="store_true")
    ac = sub.add_parser("album-create"); ac.add_argument("name")
    ad = sub.add_parser("album-delete"); ad.add_argument("name")
    for name in ("album-add", "album-remove"):
        q = sub.add_parser(name); q.add_argument("album"); q.add_argument("ids", nargs="+", type=int)
    al = sub.add_parser("album-list"); al.add_argument("album")
    d = sub.add_parser("dup"); d.add_argument("--similar", type=int, metavar="距离", help="同时报感知哈希距离≤N的近似图")
    e = sub.add_parser("export"); e.add_argument("dest")
    rt = sub.add_parser("rate"); rt.add_argument("id", type=int); rt.add_argument("stars", type=int, help="0-5")
    sc = sub.add_parser("smart-create"); sc.add_argument("name")
    sc.add_argument("--query", default=""); sc.add_argument("--tag"); sc.add_argument("--fav", action="store_true")
    sc.add_argument("--camera"); sc.add_argument("--from", dest="date_from"); sc.add_argument("--to", dest="date_to")
    sc.add_argument("--min-rating", type=int); sc.add_argument("--folder"); sc.add_argument("--ext")
    sc.add_argument("--person"); sc.add_argument("--place")
    for name in ("smart-show", "smart-delete"):
        q = sub.add_parser(name); q.add_argument("name")
    for name in ("trash", "restore"):
        q = sub.add_parser(name); q.add_argument("ids", nargs="+", type=int)
    te = sub.add_parser("trash-empty"); te.add_argument("--older-than", type=int, metavar="天",
        help="只清进回收站超过N天的记录（原文件永不删）")
    pe = sub.add_parser("person"); pe.add_argument("id", type=int); pe.add_argument("names", help="逗号分隔，追加")
    pe.add_argument("--set", action="store_true"); pe.add_argument("--remove", action="store_true")
    pl = sub.add_parser("place"); pl.add_argument("id", type=int); pl.add_argument("name", nargs="?", default="")
    cp = sub.add_parser("caption"); cp.add_argument("id", type=int); cp.add_argument("text", nargs="?", default="")
    bt = sub.add_parser("batch-tag"); bt.add_argument("--tags", required=True, help="逗号分隔")
    bt.add_argument("--set", action="store_true"); bt.add_argument("--remove", action="store_true")
    bt.add_argument("ids", nargs="+", type=int)
    br = sub.add_parser("batch-rate"); br.add_argument("stars", type=int); br.add_argument("ids", nargs="+", type=int)
    bf = sub.add_parser("batch-fav"); bf.add_argument("--off", action="store_true"); bf.add_argument("ids", nargs="+", type=int)
    bp = sub.add_parser("batch-person"); bp.add_argument("--names", required=True, help="逗号分隔")
    bp.add_argument("--set", action="store_true"); bp.add_argument("--remove", action="store_true")
    bp.add_argument("ids", nargs="+", type=int)
    sg = sub.add_parser("similar-groups"); sg.add_argument("--distance", type=int, default=5)
    mm = sub.add_parser("memories"); mm.add_argument("--date", help="YYYY-MM-DD，默认今天")
    bk = sub.add_parser("backup"); bk.add_argument("dest"); bk.add_argument("--include-trashed", action="store_true")
    vb = sub.add_parser("verify-backup"); vb.add_argument("path")
    sd = sub.add_parser("sidecar"); sd.add_argument("id", type=int); sd.add_argument("--dest")
    a = ap.parse_args(argv)
    lib = PhotoLibrary(a.home)
    try:
        if a.cmd in (None, "gui"):
            from .gui import run_gui; return run_gui(lib)
        if a.cmd == "version": print("puppy-photos 1.1.0")
        elif a.cmd == "import":
            r = lib.import_path(a.path, recursive=not a.no_recursive)
            print(f"导入完成：新增{r['added']} 更新{r['updated']} 跳过{r['skipped']}（共扫描{r['total_files']}个图片文件）")
        elif a.cmd == "list":
            for p in lib.list_photos(): print(_fmt(p))
            print(f"共 {lib.count()} 张")
        elif a.cmd == "timeline":
            for key, ps in lib.timeline(a.by):
                print(f"== {key}（{len(ps)}张）")
                for p in ps: print("  " + _fmt(p))
        elif a.cmd == "search":
            rows = lib.search(a.query, tag=a.tag, favorite=True if a.fav else None, album=a.album,
                              date_from=a.date_from, date_to=a.date_to, camera=a.camera,
                              min_rating=a.min_rating, folder=a.folder, ext=a.ext,
                              person=a.person, place=a.place, include_trashed=a.include_trashed)
            for p in rows: print(_fmt(p))
            print(f"命中 {len(rows)} 张")
        elif a.cmd == "show": print(json.dumps(lib.get(a.id).to_dict(), ensure_ascii=False, indent=2))
        elif a.cmd == "fav":
            p = lib.toggle_favorite(a.id); print(f"#{p.id} {p.name} 收藏={p.favorite}")
        elif a.cmd == "tag":
            tags = [t.strip() for t in a.tags.split(",") if t.strip()]
            p = lib.set_tags(a.id, tags) if a.set else (lib.remove_tags(a.id, tags) if a.remove else lib.add_tags(a.id, tags))
            print(f"#{p.id} 标签={','.join(p.tags) or '-'}")
        elif a.cmd == "tags":
            for tname, c in lib.all_tags(): print(f"{tname}（{c}）")
        elif a.cmd == "albums":
            for n, c in lib.list_albums(): print(f"{n}（{c}张）")
        elif a.cmd == "album-create": print("已建相册", lib.create_album(a.name))
        elif a.cmd == "album-delete": lib.delete_album(a.name); print("已删相册（不删照片）", a.name)
        elif a.cmd == "album-add": print(f"加入{a.album}：新增{lib.album_add(a.album, a.ids)}张")
        elif a.cmd == "album-remove": print(f"移出{a.album}：{lib.album_remove(a.album, a.ids)}张")
        elif a.cmd == "album-list":
            for p in lib.album_photos(a.album): print(_fmt(p))
        elif a.cmd == "dup":
            groups = lib.duplicates()
            for rep_ in lib.duplicate_report():
                g = rep_["photos"]
                print(f"重复组 sha256={g[0].sha256[:12]}… {len(g)}张 浪费{rep_['wasted_bytes']}B "
                      f"建议保留 #{rep_['keeper_id']}（{rep_['reason']}）")
                for p in g: print("  " + _fmt(p) + f"  {p.path}")
            print(f"精确重复 {len(groups)} 组（只报告，不自动删原图）")
            if a.similar is not None:
                pairs = lib.similar(a.similar)
                for dist, x, y in pairs: print(f"近似 距离{dist}：#{x.id} {x.name} ~ #{y.id} {y.name}")
                print(f"近似对 {len(pairs)}（感知哈希仅 PNG/PPM/PGM 可算）")
        elif a.cmd == "thumb":
            path, real = lib.thumbnail(a.id)
            print(f"缩略图 {path}（{'真实缩放' if real else '占位图：该格式无内置解码器'}）")
        elif a.cmd == "remove": lib.remove_from_library(a.id); print(f"已从库移除 #{a.id}（原文件未动）")
        elif a.cmd == "missing":
            rows = lib.missing()
            for p in rows: print(_fmt(p), p.path)
            print(f"原文件缺失 {len(rows)} 张")
        elif a.cmd == "export": print("已导出", lib.export_json(a.dest))
        elif a.cmd == "rate":
            p = lib.set_rating(a.id, a.stars); print(f"#{p.id} {p.name} 评分={'★'*p.rating or '无'}")
        elif a.cmd == "folders":
            for d, c, b in lib.folders(): print(f"{d}（{c}张，{b}B）")
        elif a.cmd == "smart-create":
            rule = {"query": a.query, "tag": a.tag, "favorite": a.fav, "camera": a.camera,
                    "date_from": a.date_from, "date_to": a.date_to,
                    "min_rating": a.min_rating, "folder": a.folder, "ext": a.ext,
                    "person": a.person, "place": a.place}
            lib.create_smart_album(a.name, rule)
            print(f"已建条件相册 {a.name}（当前命中 {len(lib.smart_album_photos(a.name))} 张，新图自动入册）")
        elif a.cmd == "smart-list":
            for n, c, rule in lib.list_smart_albums(): print(f"⚡{n}（{c}张）条件={rule}")
        elif a.cmd == "smart-show":
            for p in lib.smart_album_photos(a.name): print(_fmt(p))
        elif a.cmd == "smart-delete":
            lib.delete_album(a.name); print("已删条件相册（不删照片）", a.name)
        elif a.cmd == "trash":
            print(f"已移入回收站 {lib.trash(a.ids)} 张（只标记，原文件未动，可 restore 恢复）")
        elif a.cmd == "restore":
            print(f"已从回收站恢复 {lib.restore(a.ids)} 张")
        elif a.cmd == "trash-list":
            for p in lib.trashed(): print(_fmt(p), p.path)
            print(f"回收站 {len(lib.trashed())} 张（原文件未动）")
        elif a.cmd == "trash-empty":
            n = lib.empty_trash(older_than_days=a.older_than)
            print(f"已清回收站记录 {n} 张（只删库记录，原文件未动）")
        elif a.cmd == "person":
            names = [t.strip() for t in a.names.split(",") if t.strip()]
            p = lib.set_people(a.id, names) if a.set else (lib.remove_people(a.id, names) if a.remove else lib.add_people(a.id, names))
            print(f"#{p.id} 人物={','.join(p.people) or '-'}")
        elif a.cmd == "people":
            for n, c in lib.people_index(): print(f"{n}（{c}张）")
        elif a.cmd == "place":
            p = lib.describe(a.id, place=a.name); print(f"#{p.id} 地点={p.place or '-'}")
        elif a.cmd == "places":
            for r in lib.places_index():
                print(f"{r['place']}（{r['count']}张，{'手动' if r['source']=='manual' else 'GPS聚类'}）")
        elif a.cmd == "caption":
            p = lib.describe(a.id, caption=a.text); print(f"#{p.id} 说明={p.caption or '-'}")
        elif a.cmd == "batch-tag":
            tags = [t.strip() for t in a.tags.split(",") if t.strip()]
            mode = "set" if a.set else "remove" if a.remove else "add"
            print(f"批量标签（{mode} {','.join(tags)}）：{lib.bulk_tag(a.ids, tags, mode)} 张")
        elif a.cmd == "batch-rate":
            print(f"批量评分 {'★'*a.stars}：{lib.bulk_rate(a.ids, a.stars)} 张")
        elif a.cmd == "batch-fav":
            print(f"批量{'取消收藏' if a.off else '收藏'}：{lib.bulk_favorite(a.ids, not a.off)} 张")
        elif a.cmd == "batch-person":
            names = [t.strip() for t in a.names.split(",") if t.strip()]
            mode = "set" if a.set else "remove" if a.remove else "add"
            print(f"批量人物（{mode} {','.join(names)}）：{lib.bulk_people(a.ids, names, mode)} 张")
        elif a.cmd == "similar-groups":
            groups = lib.similar_groups(a.distance)
            for g in groups:
                print(f"相似组 {len(g['photos'])}张 最大距离{g['max_distance']} 建议保留 #{g['keeper_id']}")
                for p in g["photos"]: print("  " + _fmt(p))
            print(f"相似组 {len(groups)}（感知哈希仅 PNG/PPM/PGM 可算，只报告不删图）")
        elif a.cmd == "memories":
            rows = lib.memories(a.date)
            for p in rows: print(_fmt(p))
            print(f"那年今日 {len(rows)} 张")
        elif a.cmd == "verify":
            r = lib.verify_library()
            print(f"完整性校验：正常{r['ok_count']} 缺失{r['missing_count']} 已被外部修改{r['changed_count']}")
            if r["missing"]: print("缺失 id:", r["missing"])
            if r["changed"]: print("已修改 id:", r["changed"], "（重扫 import 可更新登记）")
        elif a.cmd == "backup":
            r = lib.backup_zip(a.dest, include_trashed=a.include_trashed)
            print(f"备份包 {r['dest']}：导出{r['exported']}张，跳过缺失{len(r['skipped_missing'])}张")
        elif a.cmd == "verify-backup":
            r = lib.verify_backup(a.path)
            print(f"备份校验：{'通过' if r['valid'] else '未通过'} 正常{r['ok_count']} "
                  f"缺失{r['missing_count']} 损坏{r['corrupt_count']} 多余文件{r['extra_count']}")
            if not r["valid"]: return 1
        elif a.cmd == "sidecar":
            print("XMP 副本（原图未动）", lib.write_xmp_sidecar(a.id, a.dest))
        elif a.cmd == "stats": print(json.dumps(lib.stats(), ensure_ascii=False, indent=2))
    except (ValueError, KeyError) as e:
        print("错误：", e, file=sys.stderr); return 1
    finally:
        if a.cmd not in (None, "gui"): lib.close()
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
