# 更新记录
## v1.1.0 - 2026-12-23 晚轮小优化（不升版本号）
- 回收站式标记（学 Google Photos Trash/Apple Recently Deleted/Immich Trash）：trash/restore/
  trash-list/trash-empty --older-than N；只标记不清原图，回收站不进时间线/搜索/相册计数，
  恢复后相册/标签/评分原样回来，重扫不复活；GUI 回收站侧栏+多选恢复
- 人物/地点聚合（学 Immich/Apple People&Places、digiKam 人物/地点维度）：person/people/
  place/places/caption，手动标注不冒充人脸识别；无手动地点时按 GPS 约1km 网格聚类；
  search 与条件相册新增 --person/--place
- 批量操作（学 digiKam/Shotwell 批量标签）：batch-tag/batch-rate/batch-fav/batch-person，
  先全校验 id 再动手（含坏 id 整批不动）；GUI 多选批量标签
- 备份导出校验（学 photoboggan 完整性检查、Ente 无锁定导出）：backup zip（原图副本+
  manifest 哈希/标签/评分/人物/地点/相册，不覆盖已有文件）、verify-backup 逐文件校验、
  verify 库完整性校验（正常/缺失/被外部修改）；XMP sidecar 只写副本（学 darktable/digiKam）
- 相似照片成组（学 digiKam 相似分组/Cullstack stack）：similar-groups 传递闭包成组+
  建议保留，只报告不删图；那年今日 memories（学 Google/Apple/Immich/Ente Memories）
- 旧库自动迁移加列（trashed_at/people/place/caption）；新增 7 个测试（共 17）
## v1.1.0 - 2026-12-23
- 条件相册：存规则（标签/收藏/相机/日期/评分/文件夹/格式/关键词 AND）实时求值，
  新导入符合条件的自动入册；smart-create/list/show/delete，GUI 侧栏 ⚡ 入口；删规则不删照片
- 文件夹视图：folders 按原图所在目录分组计数（学 Photoview/Synology 文件夹即相册）
- 0-5 星评分（学 digiKam）：rate 命令、search --min-rating/--folder/--ext、重扫保留评分
- 去重建议保留（学 Immich resolve duplicates）：按分辨率/EXIF/收藏/评分/标签建议留哪张，
  只报告不自动删原图
- 导入哈希改分块读取，大图不整读入内存；旧库自动迁移加列
## v1.0.0
- 本地导入索引：递归扫描目录，SQLite 存储，只登记不移动/不修改原图，重扫更新不重复
- 元数据：PNG/JPEG/GIF/BMP/WebP/PPM 尺寸解析；JPEG EXIF 基础解析（机型/拍摄时间/GPS）；
  拍摄时间 EXIF > 文件名日期 > 修改时间
- 时间线按月/按天分组；相册增删/加入移出（一图多册不复制）；收藏；标签增删查
- 搜索：关键词 + 标签/收藏/相册/日期范围/相机组合筛选
- 去重：SHA256 精确重复组 + aHash 感知哈希近似对（PNG/PPM/PGM），只报告不自动删
- 缩略图：PNG/PPM/PGM 真缩放 PPM，其余格式占位图并明示；缺失文件检查；JSON 导出
- tkinter GUI（时间线/收藏/重复/相册侧栏、搜索、导入、详情+缩略图）+ CLI 全套
- 路线：v1.1 条件相册+文件夹视图 → v1.2 可选本地 AI → v1.3 安卓
