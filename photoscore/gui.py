"""tkinter GUI：清爽配色，左相册/时间线，右照片列表+详情+缩略图。中文，无广告弹窗。"""
import tkinter as tk
from tkinter import ttk, messagebox, filedialog, simpledialog
from .core import PhotoLibrary

BG, ACCENT, CARD = "#f4f7f5", "#2e7d6b", "#ffffff"

def run_gui(lib=None):
    lib = lib or PhotoLibrary()
    root = tk.Tk(); root.title("🐶 小狗相册"); root.geometry("1080x640"); root.configure(bg=BG)
    style = ttk.Style(root)
    try: style.theme_use("clam")
    except tk.TclError: pass
    style.configure("TFrame", background=BG); style.configure("TLabel", background=BG)
    style.configure("Accent.TButton", background=ACCENT, foreground="white")
    q = tk.StringVar(); status = tk.StringVar(value="导入一个照片文件夹开始吧")
    view = {"mode": "timeline", "album": None}  # timeline/album/fav/dup/trash/memories
    left_entries = []  # [(mode, album)] 与左侧列表一一对应
    ids = []

    top = ttk.Frame(root); top.pack(fill="x", padx=10, pady=8)
    ttk.Label(top, text="🐶 小狗相册", font=("", 15, "bold")).pack(side="left", padx=(0, 12))
    ttk.Entry(top, textvariable=q, width=26).pack(side="left")
    body = ttk.Frame(root); body.pack(fill="both", expand=True, padx=10)
    left = tk.Listbox(body, width=24, bg=CARD, relief="flat", font=("", 11))
    left.pack(side="left", fill="y", padx=(0, 8))
    right = ttk.Frame(body); right.pack(side="left", fill="both", expand=True)
    lst = tk.Listbox(right, bg=CARD, relief="flat", font=("", 11), selectmode="extended"); lst.pack(fill="both", expand=True)
    detail = tk.Label(right, text="", bg=CARD, anchor="w", justify="left", font=("", 10))
    detail.pack(fill="x", pady=6)
    thumb_label = tk.Label(right, bg=CARD); thumb_label.pack(anchor="w")
    thumb_img = {"img": None}

    def current_photos():
        if view["mode"] == "album" and view["album"]:
            rows = lib.album_photos(view["album"])
        elif view["mode"] == "fav":
            rows = lib.search(favorite=True)
        elif view["mode"] == "dup":
            rows = [p for g in lib.duplicates() for p in g]
        elif view["mode"] == "trash":
            rows = lib.trashed()
        elif view["mode"] == "memories":
            rows = lib.memories()
        else:
            rows = lib.list_photos()
        if q.get().strip():
            hit = {p.id for p in lib.search(q.get(), include_trashed=view["mode"] == "trash")}
            rows = [p for p in rows if p.id in hit]
        return rows

    def refresh(*_):
        left.delete(0, "end"); left_entries.clear()
        for label, mode in [("🕐 时间线（全部）", "timeline"), ("★ 收藏", "fav"),
                            ("⧉ 重复照片", "dup"), ("🕰 那年今日", "memories"),
                            (f"🗑 回收站（{len(lib.trashed())}）", "trash")]:
            left.insert("end", label); left_entries.append((mode, None))
        for name, c in lib.list_albums():
            left.insert("end", f"📁 {name}（{c}）"); left_entries.append(("album", name))
        for name, c, _rule in lib.list_smart_albums():
            left.insert("end", f"⚡ {name}（{c}）"); left_entries.append(("album", name))
        lst.delete(0, "end"); ids.clear()
        last_month = None
        for p in current_photos():
            if view["mode"] == "timeline" and p.taken_at[:7] != last_month:
                last_month = p.taken_at[:7]; lst.insert("end", f"—— {last_month} ——"); ids.append(None)
            wh = f"{p.width}x{p.height}" if p.width else "?x?"
            lst.insert("end", f"{'★' if p.favorite else ' '} {p.taken_at[:10]} {wh} {p.name}{' '+'★'*p.rating if p.rating else ''}"
                              + (f"  [{','.join(p.tags)}]" if p.tags else ""))
            ids.append(p.id)
        st = lib.stats()
        status.set(f"共 {st['total']} 张 · 收藏 {st['favorites']} · 相册 {st['albums']} · "
                   f"重复组 {st['duplicate_groups']} · 回收站 {st['trashed']} · 原图不移动不修改")

    def selected():
        sel = lst.curselection()
        if not sel or ids[sel[0]] is None: return None
        return lib.get(ids[sel[0]])

    def show(_=None):
        p = selected()
        if not p: return
        detail.config(text=f"#{p.id} {p.name}\n{p.path}\n拍摄/时间 {p.taken_at}  尺寸 {p.width}x{p.height}  "
                           f"{p.size} 字节  相机 {p.camera or '-'}\n标签 {','.join(p.tags) or '-'}  "
                           f"人物 {','.join(p.people) or '-'}  地点 {p.place or '-'}  说明 {p.caption or '-'}  "
                           f"SHA256 {p.sha256[:16]}…  感知哈希 {p.ahash or '（该格式无内置解码器）'}"
                           + ("  [回收站中，可恢复]" if p.trashed_at else ""))
        try:
            path, _real = lib.thumbnail(p.id, 160)
            thumb_img["img"] = tk.PhotoImage(file=str(path))
            thumb_label.config(image=thumb_img["img"])
        except Exception:
            thumb_label.config(image="", text="（缩略图不可用）")

    def act(fn, need=True):
        p = selected() if need else None
        if need and not p:
            messagebox.showinfo("小狗相册", "先选一张照片"); return
        try: fn(p); refresh(); show()
        except Exception as e: messagebox.showerror("失败", str(e))

    def do_import():
        d = filedialog.askdirectory(title="选择照片文件夹（只索引，不移动原图）")
        if d:
            r = lib.import_path(d)
            messagebox.showinfo("导入完成", f"新增 {r['added']}，更新 {r['updated']}，共扫描 {r['total_files']} 个图片")
            refresh()
    def new_album():
        name = simpledialog.askstring("新建相册", "相册名：")
        if name: act(lambda _p: lib.create_album(name), need=False)
    def add_to_album(p):
        albums = [n for n, _ in lib.list_albums()]
        if not albums:
            messagebox.showinfo("小狗相册", "先建一个相册"); return
        name = simpledialog.askstring("加入相册", "相册名（已有：" + "、".join(albums) + "）：")
        if name: lib.album_add(name, [p.id])
    def edit_tags(p):
        cur = ",".join(p.tags)
        v = simpledialog.askstring("标签", "逗号分隔：", initialvalue=cur)
        if v is not None: lib.set_tags(p.id, [t.strip() for t in v.split(",") if t.strip()])
    def on_left(_=None):
        sel = left.curselection()
        if not sel or sel[0] >= len(left_entries): return
        mode, album = left_entries[sel[0]]
        view.update(mode=mode, album=album); refresh()
    def selected_ids():
        return [ids[i] for i in lst.curselection() if ids[i] is not None]
    def batch_tags():
        sel_ids = selected_ids()
        if not sel_ids:
            messagebox.showinfo("小狗相册", "先选照片（可 Ctrl/Shift 多选）"); return
        v = simpledialog.askstring("批量加标签", f"给选中的 {len(sel_ids)} 张追加标签，逗号分隔：")
        if v:
            try:
                lib.bulk_tag(sel_ids, [t.strip() for t in v.split(",") if t.strip()])
                refresh()
            except Exception as e: messagebox.showerror("失败", str(e))
    def trash_or_restore():
        sel_ids = selected_ids()
        if not sel_ids:
            messagebox.showinfo("小狗相册", "先选照片（可多选）"); return
        try:
            if view["mode"] == "trash": lib.restore(sel_ids)
            elif messagebox.askyesno("移入回收站", "只标记进回收站，原文件不动，随时可恢复。继续？"):
                lib.trash(sel_ids)
            refresh()
        except Exception as e: messagebox.showerror("失败", str(e))

    for label, fn, acc in [("搜索", refresh, False), ("导入文件夹", do_import, True),
                           ("新建相册", new_album, False),
                           ("★收藏", lambda: act(lambda p: lib.toggle_favorite(p.id)), False),
                           ("加标签", lambda: act(edit_tags), False),
                           ("评分", lambda: act(lambda p: lib.set_rating(p.id, int(simpledialog.askstring("评分", "0-5 星：", initialvalue=str(p.rating)) or p.rating))), False),
                           ("加入相册", lambda: act(add_to_album), False),
                           ("批量标签", batch_tags, False),
                           ("回收站/恢复", trash_or_restore, False),
                           ("移出本相册", lambda: act(lambda p: view["album"] and lib.album_remove(view["album"], [p.id])), False),
                           ("从库移除", lambda: act(lambda p: messagebox.askyesno("确认", "只从库移除，原文件不动。继续？")
                                                    and lib.remove_from_library(p.id)), False)]:
        ttk.Button(top, text=label, command=fn, style="Accent.TButton" if acc else "TButton").pack(side="left", padx=2)
    q.trace_add("write", refresh)
    left.bind("<<ListboxSelect>>", on_left); lst.bind("<<ListboxSelect>>", show)
    ttk.Label(root, textvariable=status).pack(fill="x", padx=10, pady=6)
    refresh()
    root.mainloop(); return 0
