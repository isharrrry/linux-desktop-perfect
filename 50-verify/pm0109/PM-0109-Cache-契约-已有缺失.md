# PM-0109 Cache 契约：已有 / 缺失

> **⚠ 已被 2026-11-19 实测推翻（§4/§5 部分）**：本文「卡点是 bounds、不是 Cache 缺失」「不要再『补 Cache 接口』」的结论已被 PM-0144 实测推翻——缺陷不在接口缺失，而在**树应答内容层**：`Cache.GetItems` 的 `parent` / `interfaces` / `index_in_parent` + `Accessible` 的 `ChildCount` / `GetChildAtIndex` / `GetParent`。更正与逐条依据见同目录 `PM-0109-Cache-契约-补遗-20261119.md`。本文其余章节（上游规范、接口已实现的源码行号）**仍然成立**。历史原文保留不改，以免抹掉「上一轮写死过什么」。

日期：2026-11-19 10:12
作者：调查和知识专家
依据：at-spi2-core 官方开发文档 + 本仓源码实读
源码：`/home/links-dev/netTest/GitProj/linux-desktop-perfect/40-build/native-shim/src/win32_atspi.c`（1401 行）

## 一、上游规范（引用，不是推断）

来源：<https://gnome.pages.gitlab.gnome.org/at-spi2-core/devel-docs/doc-org.a11y.atspi.Cache.html>（HTTP 200 实取）

- **对象路径**：应用须在 **`/org/a11y/atspi/cache`** 暴露该接口。
- **`GetItems` 返回签名**：`a((so)(so)(so)iiassusau)`，每元素依次为
  主对象引用 `(so)` / 应用引用 `(so)` / 父对象引用 `(so)` / `index_in_parent` `i` / `child_count` `i` / 接口名数组 `as` / Name `s` / 角色 `u` / Description `s` / 状态数组 `au`。
- **`version` 属性**（readable u）。**version ≥ 2 时，应用须在 cache 初始化后发 `Ready` 信号**，客户端才应调 `GetItems`；version 1 不要求。
- **信号**：`AddAccessible` / `RemoveAccessible` / `Ready`。
- **父引用规则**：控制/窗口的父返回应用引用；`application` 角色返回 null 或 registry（文档注明 null 会干扰 Orca，gtk 已改回 registry）。

## 二、已有（代码链证据）

| 项 | 位置 |
|---|---|
| 规范对象路径宏 `/org/a11y/atspi/cache` | `:556` `WPF_ATSPI_PATH_CACHE` |
| `GetItems` 应答体（签名按规范构造） | `:659-662` `atspi_reply_cache_items()` |
| Cache 路径注册 + introspection XML | `:742-780`；注册日志 `:1231-1236`（`[ATSPI] Cache 路径已注册`） |
| **app root 上也接 `GetItems`** | `:802-805`（注释：libatspi 2.44 实测把 GetItems 发在 app root，不只发规范路径） |
| 控件注册入口 | `:1261` `wpf_atspi_register_control(hwnd, id, name, role, …)` |
| 节点 bounds 字段 | `:565` `int bounds[4]` |

## 三、缺失 / 有缺陷

1. **`bounds` 全 0**（PM-0145）：字段在 `:565`，但托管侧 `wpf_atspi_register_control` 传的 x/y/w/h 为 0 ⇒ `Component.GetExtents` 全树为空 ⇒ 标准客户端拿不到坐标 ⇒ 档 2 无注入落点。
2. **`version = 1`**（`:766`），**没有 `Ready` 信号**。规范上 v1 不要求 Ready，但客户端若按 v2 逻辑等待会一直等；需确认 pyatspi 实际行为。
3. **无 `AddAccessible` / `RemoveAccessible` 信号**：规范要求，缺了客户端缓存只增不删。
4. `role_id` 注释写「由注册方给，避免猜」（`:562`），托管侧未给时角色会退回缺省值。

## 四、对档 1 / 档 2 的影响

- **档 1（枚举控件）**：Cache 接口**已实现**，不是缺口。真正的缺口是 `bounds`（坐标）与控件注册是否覆盖 8 步用到的控件。
- **档 2（驱动点击）**：需要 `bounds` 才能算注入点；`ACTION_XY` 环境变量兜底只证明「注入机制可用」，**不能替代 bounds**。
- **一句话**：卡点是 **PM-0145（bounds=0）**，不是 Cache 缺失。

## 五、不要重复做的（避免白工）

- 不要再「补 Cache 接口」——已实现（`:556/:659/:742/:802/:1231`）。
- 不要再验证「Cache 被白名单排除、回 UnknownMethod」——那是**旧读数**，当前源码已不含该排除。
- 不要用 `ACTION_XY` 兜底当档 2 通过依据。
