# 🐶 小狗相册 puppy-photos

本地照片管理：导入索引（只登记、不移动不修改原图）、时间线分组、相册（一图多册）、
去重（SHA256 精确 + 感知哈希近似）、搜索/标签/收藏、EXIF 与尺寸解析、缩略图。
纯标准库 + tkinter，中文清爽界面，无广告、无会员、无账号，数据全在本机 SQLite。

## 用法
```bash
python puppy_photos.py                      # 图形界面
python puppy_photos.py import ~/Pictures    # 扫描索引一个文件夹（递归）
python puppy_photos.py timeline             # 按月时间线（--by day 按天）
python puppy_photos.py list
python puppy_photos.py search 猫 --tag 宠物 --fav --from 2024-01-01 --to 2024-12-31 --camera Canon
python puppy_photos.py album-create 旅行
python puppy_photos.py album-add 旅行 1 2 3
python puppy_photos.py album-list 旅行
python puppy_photos.py album-remove 旅行 2
python puppy_photos.py album-delete 旅行    # 只删相册，不删照片
python puppy_photos.py albums
python puppy_photos.py tag 1 猫,宠物        # 追加标签；--set 替换 / --remove 移除
python puppy_photos.py tags
python puppy_photos.py fav 1                # 收藏开关
python puppy_photos.py dup --similar 5      # 精确重复组 + 感知哈希近似对（只报告不删图）
python puppy_photos.py show 1               # 详情 JSON（含 EXIF）
python puppy_photos.py thumb 1              # 生成缩略图 PPM
python puppy_photos.py missing              # 原文件已不在的记录
python puppy_photos.py remove 1             # 从库移除（原文件不动）
python puppy_photos.py export library.json
python puppy_photos.py stats
python puppy_photos.py rate 1 5             # 0-5 星评分
python puppy_photos.py smart-create 五星猫 --tag 猫 --min-rating 5   # 条件相册（实时自动入册）
python puppy_photos.py smart-list           # 条件相册列表（含实时命中数）
python puppy_photos.py smart-show 五星猫
python puppy_photos.py smart-delete 五星猫  # 只删规则，不删照片
python puppy_photos.py folders              # 文件夹视图（按原图目录分组）
```
数据目录：`~/.puppy-photos/`（`library.db` + `thumbs/`），可用 `--home` 或环境变量
`PUPPY_PHOTOS_HOME` 改。支持索引 jpg/jpeg/png/gif/bmp/webp/tif/ppm/pgm/heic/heif；
拍摄时间优先级：EXIF DateTimeOriginal > 文件名日期 > 文件修改时间。

## 短板（诚实）
- JPEG/HEIC 无内置解码器：只解析文件头尺寸与 EXIF，缩略图是占位图、感知哈希算不了；
  PNG/PPM/PGM 是真缩放、真感知哈希。
- 无人脸识别/语义搜索/地图/手机备份/云同步/照片编辑（见 RESEARCH.md 路线）。
- GUI 未在真机（Windows/macOS）验证；无头环境只做了构造冒烟。
路线：v1.1 条件相册+文件夹视图 → v1.2 可选本地 AI（人脸/语义）→ v1.3 安卓。

## 2026-12-23 晚轮新增（v1.1.0 小优化）
```bash
python puppy_photos.py trash 3 4            # 移入回收站（只标记，原文件永不删）
python puppy_photos.py trash-list           # 回收站列表
python puppy_photos.py restore 3            # 恢复（相册/标签/评分原样回来）
python puppy_photos.py trash-empty --older-than 30  # 清超期记录（仍不删原文件）
python puppy_photos.py person 1 妈妈,爸爸   # 人物标注（手动，不冒充人脸识别；--set/--remove）
python puppy_photos.py people               # 人物聚合计数
python puppy_photos.py place 1 老家         # 地点标注；places 聚合（手动名优先，无名按 GPS 网格聚类）
python puppy_photos.py caption 1 "冬至饺子" # 说明（只存库）
python puppy_photos.py batch-tag --tags 宠物 2 3   # 批量标签（batch-rate/batch-fav/batch-person 同理）
python puppy_photos.py similar-groups       # 相似照片成组+建议保留（只报告不删图）
python puppy_photos.py memories             # 那年今日（--date 2026-12-23）
python puppy_photos.py verify               # 库完整性校验（重算 SHA256：正常/缺失/被外部修改）
python puppy_photos.py backup ~/photos-backup.zip   # 备份包：原图副本+manifest 哈希（不覆盖已有文件）
python puppy_photos.py verify-backup ~/photos-backup.zip  # 逐文件校验备份包
python puppy_photos.py sidecar 1            # XMP 副本（标签/人物/评分/说明/地点，原图不动）
python puppy_photos.py search --person 妈妈 # 搜索/条件相册也支持 --person/--place
```
GUI 新增：那年今日/回收站侧栏、多选批量标签、回收站/恢复按钮。
