# cl-a 平台修复设计记录：WIC 外来源 + CopyForward 0x3c（2026-11-30）

> 客户软件只称 **cl-a**；本记录只描述移植层的两处架构性改动、边界与回滚点，不改上游源码语义。
> 落地 commit：`a1dd68b`（WIC 外来源/Lock）、`66f3ebb`（CopyForward 0x3b/0x3c + 内核事件）；
> 证据：`deploy-artifacts/pm0281/cl-a-perf14-20261130/`、`cl-a-perf15-20261130/`、`cl-a-perf16-20261130/`、`cl-a-perf17-20261130/`。

## 1. 背景与问题

打开含 `SKElement` 的文档后出现两级故障：

1. **每帧异常**：`SKElement.OnRender` 把渲染结果写入 `WriteableBitmap`，WPF 经 WIC 请求 `IWICBitmap::Lock`；但移植层 WIC 既没有「外来源登记」（这块位图的像素是移植层自己分配的，不在 WIC 解码缓存里），`Lock/GetDataPointer/GetStride` 也只是 `WIC_PROXY_NOSTUB` 失败桩 ⇒ 每帧返回 `E_NOINTERFACE(0x80004002)`。托管侧 `BitmapSource.get_DUCECompatiblePtr` 链的 `HRESULT.Check` 抛出后被布局异常恢复兜住，整棵树反复重脏重排 ⇒ `[EXC14]` 337–382 次/30 s、主线程 CPU 中位 99%、0 帧。
2. **第二次渲染永久冻结**：`WriteableBitmap.Commit()` 之后等待 `_copyCompletedEvent.WaitOne(-1)`；milcore 缺 `MILCMD_DOUBLEBUFFEREDBITMAP_COPYFORWARD`（0x3c）实现，且 shim 的 `DuplicateHandle/SetEvent` 等事件面都是失败桩 ⇒ 事件永不置位，主线程停在 `AcquireBackBuffer → WaitOneNoCheck`，整窗冻结。

两处必须同时修：只修 WIC，异常归零但第二次渲染仍冻结（perf-14 §9.4）；只修事件，WIC Lock 仍失败。

## 2. 改动一：WIC 外来源登记 + `IWICBitmap::Lock`

### 2.1 设计

- 新增 `40-build/wic-dwrite/src/wic_foreign.c`（202 行）：
  - **外来源表**：容量 64，键为 WIC 位图句柄，值记录「像素格式 / 尺寸 / 借用像素指针 / 行距（stride）」；
  - 导出 `WicShim_RegisterForeignSource` / `WicShim_UnregisterForeignSource` / `WicShim_ForeignSourceCount` / `WicShim_ForeignPixelBorrows`；
  - `IWICBitmap_Lock_Proxy`：**整图锁**；子矩形锁或「未借像素」诚实拒绝（返回失败码，不返回假成功），锁对象是 `wic_object`（magic `WICL`）并 `wic_track_add` 进活句柄表 ⇒ 既有 `WicShim_OwnsHandle`/`WicShim_Release` 回收链继续生效；
  - `IWICBitmapLock_GetDataPointer_STA_Proxy` / `GetStride_Proxy`：返回登记的真实指针/行距。
- `40-build/wic-dwrite/src/wic_proxy.c`：`IWICBitmapSource_GetSize/GetPixelFormat/CopyPixels` 在 MIL 默认分支**之前**查外来源表；已登记句柄答真尺寸/真格式/真像素拷贝，未登记句柄行为不变（保留既有 1×1/PBGRA 兜底）。
- `40-build/wic-dwrite/src/wic_ext.c`：删除 `IWICBitmap_Lock_Proxy`、`IWICBitmapLock_GetDataPointer_STA_Proxy`、`GetStride_Proxy` 三行统一 `NOSTUB`，改由 `wic_foreign.c` 提供真实现。

### 2.2 边界

- **只支持整图锁**：子矩形锁/未借像素显式拒绝，避免越界读。
- **借用期**：外来源登记的生命周界由调用方（`WriteableBitmap` 外来源注册点）控制；注销后句柄回到未登记行为。
- **容量 64**：超出登记失败并按错误处理，不静默覆盖。
- 行距/格式以登记值为准，不再猜测屏幕格式。

### 2.3 回滚点

- 部署件：`libwpfwic.so` `fbd8b9bd…`/86,608 B。
- 回滚件：`ff2d76e2…`/86,192 B，双份在盘（`cl-a-perf15-20261130/backup/libwpfwic.so.ff2d76e2` 与 `deploy-artifacts/pm-build/freeze/cl-a-perf15-wic-fbd8b9bd/rollback-pre/libwpfwic.so.ff2d76e2`）。
- 源码回滚：还原 `wic_ext.c` 三行 `NOSTUB` 并移除 `wic_foreign.c` 即可回到修前行为；WIC 解码路径（JPEG/ICO）不受影响。

## 3. 改动二：CopyForward 0x3b/0x3c + 内核事件

### 3.1 命令层

- `40-build/milcore/Commands/MilCommandStructs.cs`：补 `MILCMD_DOUBLEBUFFEREDBITMAP`（20 B）与 `MILCMD_DOUBLEBUFFEREDBITMAP_COPYFORWARD`（16 B），逐字段照上游 `wgx_commands.cs:410-423`，`Pack=1`。
- `MilCommandLayout.cs`：两条从 `s_notImpl` 移出，`FixedSize` 登记 20/16。
- `MilCommandDispatcher.cs`：0x3b 用 `Require3D(TYPE_DOUBLEBUFFEREDBITMAP)` 绑定设备对象到通道资源；0x3c **先解载荷再解资源**——资源查不到也置位事件（拷不拷贝是画面问题，置不置位是死锁问题）。

### 3.2 CopyForward 本体

- `40-build/milcore/Interop/CopyForwardBridge.cs`（214 行）：
  - `Bind`：`MILSwDoubleBufferedBitmapCreate` 建好的设备对象 → `MilDoubleBufferedState`；
  - `CopyForward`：把 `Back` 的最后一条脏矩形（`LastDirtyRect`，无记录则整幅）拷到 `Front`；**不交换 Front/Back**——渲染经 WIC 外来源直接读 `Back`，`GetBackBuffer` 的令牌必须始终指向同一张 `Back`；
  - 通过**同一实例** `libwpfwin32.so` 的 `SetEvent` 置位 `CopyCompletedEvent`，随后 `CloseHandle`。
- 实测（`cl-a-perf16-20261130/logs/run-gp2.log`）：`[0x3c] n=1..3` 全 `set=True`、`dirtyCount=3/3/2`、`signals=1..3`；0x3b 未落到「无绑定」兜底。

### 3.3 内核事件面

- 新增 `40-build/native-shim/src/win32_events_linux.c`（247 行）：`CreateEventW/A` 用 pthread mutex+cond 实现 manual/auto-reset；`SetEvent` 置位 + `cond_broadcast`，若句柄是**托管代理**则同步回调注册进来的托管函数；`ResetEvent` 复位；`WaitForSingleObject` 真阻塞/真超时；`DuplicateHandle` 对本表事件 refs+1，对非本表句柄（.NET WaitSubsystem 索引，实测 `0xdc`，`fcntl(F_GETFD)`=EBADF）建托管代理并返回可传给 `SetEvent` 的令牌；`CloseHandle` refcount 归零回收。
- 新增导出 `WpfShim_RegisterCopyCompletedCallback(void*)`。

### 3.4 托管桥

- `40-build/wpf-port/src/Microsoft.DotNet.Wpf.Linux/src/PresentationCore/CopyForwardBridge.Linux.cs`（128 行）：
  - `[ModuleInitializer]` 按 `WPF_LINUX_WIN32_SHIM` → PC 所在框架目录 → 裸名顺序加载 `libwpfwin32.so`，注册 `[UnmanagedCallersOnly]` 回调；
  - 回调收到原 WaitSubsystem 句柄值后，用 `SafeWaitHandle(raw, ownsHandle:false)` 别名 + `ManualResetEvent.Set()` 置位 `WriteableBitmap` 的 `_copyCompletedEvent`（实测别名 Set 后原事件 `WaitOne(0)=True`）；
  - 不改任何上游 `.cs`，由 `reapply-patches.py` 补丁 H 编入 csproj，生成物可重放。
- 跨运行时依据：milcore 是 NativeAOT 独立运行时、句柄表不共享；命令派发在 `Commit()`（UI 线程/CoreCLR）上，反向回调与置位同线程完成。

### 3.5 边界与前提

- **只保留最后一条脏矩形**（既有实现）：多矩形累积时按「最后一条或整幅」拷贝，属超集拷贝，不丢像素。
- **`Front` 当前不被渲染路径读取**（渲染读 `Back` 的外来源），拷贝是语义对齐而非视觉必需；若未来渲染改读 `Front`，需重新评估交换/拷贝语义。
- **跨运行时前提**：依赖「命令派发在 UI 线程 `Commit()` 内」与「.NET WaitSubsystem 句柄 = 进程内索引，可用 `SafeWaitHandle` 别名 Set」两条实测事实。若 milcore 改为独立渲染线程/独立 WaitSubsystem，桥需重新评估。
- 事件桥必须与 milcore 使用**同一实例** shim（同一绝对路径），否则 `SetEvent` 命不中同一事件表。

### 3.6 回滚点

| 件 | 现役 | 回滚件 |
|---|---|---|
| `wpfgfx_cor3.so` = `.dll` | `9ab70961…`/5,185,200 B | `a33cb621…`/5,172,816 B（`deploy-artifacts/pm-build/freeze/cl-a-perf16-wpfgfx-9ab70961/rollback-pre/` 双份） |
| `PresentationCore.dll` | `511e4afa…`/5,010,432 B（R2R） | `0fe427de…`/5,006,336 B（`cl-a-perf16-20261130/backup/PresentationCore.dll.0fe427de`） |
| `libwpfwin32.so` | `de7b54e5…`/853,744 B | `8da2af29…`/849,296 B（`cl-a-perf16-20261130/backup/libwpfwin32.so.8da2af29`） |

回滚顺序：先回 `wpfgfx` 与 `PresentationCore`（0x3c 命令与托管桥同源），再回 shim（事件面）；三步都需与部署清单快照成员一致，`verify-manifest.sh` 应回到 `rc=0 / VERDICT=OK`。

## 4. 验证与判据

| 判据 | 读数 | 证据 |
|---|---|---|
| WIC `[EXC14]` 打开文档后 31 s | 375/382 → **0** | `cl-a-perf14` §9.2、`cl-a-perf17` §4 |
| 主线程 CPU 静置 30 s | 99.0% → **2.0–3.0%** | `cl-a-perf14`/`15`、`cl-a-perf16` §5.5 |
| 第二次渲染不冻结 | A 臂 5/5 `NOCHANGE`；B 臂 `[0x3c]` 3/3 `set=True`、栈 `Channel.Commit()` | `cl-a-perf16` §5.3 |
| `AcquireBackBuffer` 单次等待 | 7/7 `got=True`，0.022–0.343 ms，中位 0.042 ms | `cl-a-perf16` §5.4、`cl-a-perf17` §7 |
| 点击首像素 | 池化中位 **105.11 ms**（B4 单点 152.55 ms 如实披露） | `cl-a-perf16` §5.5、`cl-a-perf17` §1 |
| 不回退 | splash **0/19,656**、err-1 **0/0**、WIC `[EXC14]` **0/31 s** | `cl-a-perf17` §2–§4 |

## 5. 结论与后续

- 两处改动**保留**：A-B-B-A 成立（A 臂冻结、B 臂响应），WIC 异常归零、CPU 与点击回到交互可用区间，且 splash/err-1 不回退。
- 后续若改渲染线程模型：重评 CopyForward 的「同线程 SetEvent」前提；若 WIC 增加子矩形锁需求：扩展外来源表的子矩形能力（当前诚实拒绝）。
