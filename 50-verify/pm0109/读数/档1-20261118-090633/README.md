# 无回归确认 — shim `0f3e5c25`（PM-0109 档1 控件注册 API）

**目的**：验证平台新出的控件注册件不破坏现有行为，**不是**验证新能力（托管侧还没接调用方）。

- 件：`/home/links-dev/deploy-freeze/shim-uia-controls-0f3e5c253c02/libwpfwin32.so`
  sha `0f3e5c253c029e892a417daac4f338cbbef8291c8f79a74e4f8dfd519785f06b`（811,712 B，commit `c34b732`）
- 跑法：测试件以**独立文件名**放进 FX 目录（`libwpfwin32-uia-0f3e5c25.so`），
  `WPF_LINUX_WIN32_SHIM` 指它；**现役 `libwpfwin32.so` 全程未动**（跑前跑后都是 `888cfc8f…`）
- 结果：`[launch] OK pid=15458`、`nodes=3 roles={'frame': 3}`、`HIT=0/7`、`TIER1_NONE`、退出码 3
- 判读：**符合预期**。托管侧还没有调用 `wpf_atspi_register_control`，所以树不会长出新节点。
  等托管侧接上，`nodes` 应 >3、`depth` >1、`HIT` 开始上升。
- 导出确认：`nm -D` 有 `wpf_atspi_register_control`；现役 `888cfc8f` 没有该符号（0 个）。
- 读数为本目录 `report.json` / `run.log`；`:481` 私有 display，非 `:10`。
