# winforms-a11y：WinForms → AT-SPI 的托管钩子（MOD-63 / TBL-012）

> 状态：已产线化（2026-12-01）。**源码入库，产物不入库**——本目录只提交
> `Bridge.cs` / `WinFormsRoleMap.cs` / `StartupHook.cs` / `winforms-a11y.csproj` / `build.mjs` / 本说明；
> `bin/`、`obj/` 由 `.gitignore` 的 `40-build/**/bin/`、`40-build/**/obj/` 覆盖，
> 换机后按下面「三步复现」重建即可。

## 1. 为什么必须是托管钩子

WinForms 控件名（`Control.AccessibleName`）只在托管内存里，原生侧拿不到：

| 证据 | 结论 |
|---|---|
| `Marshal.GetIUnknownForObject` 在 .NET on Linux 抛 `PlatformNotSupportedException` | 本平台没有 COM 互操作，做不了 `oleacc`/`IAccessible` 的托管替身 |
| WinForms 自己的 `WM_GETOBJECT` / MSAA 路径因缺 `OLEAUT32!LoadRegTypeLib` 崩 | 原生侧实现 `WM_GETOBJECT` 也拿不到控件树 |
| `xprop` 实测：`TextBox` / `ListBox` / `ComboBox` / `Panel` / `MenuStrip` 的子窗 `WM_NAME` 为空 | 原生窗口标题不能当 accName |

所以链路只能是「托管侧把节点推给 shim」：钩子**在 UI 线程只做线程亲和的采集**
（反射遍历 `Application.OpenForms` → `Control.Controls` → `ToolStrip.Items`，读
`AccessibleName` / `AccessibleRole` / `PointToScreen`，组装 `List<Node>`），
`clear_controls` / `register_control(_at)` / `update_name` / `notify_children_changed`
全部回到**钩子线程**执行（shim 节点表有 `g_nodes_lock`，不依赖调用线程），
由 shim 的 AT-SPI over D-Bus 服务端对外提供树。这样 shim 里
`dbus_connection_flush` 即使阻塞也只堵后台线程，不会卡宿主 UI。
客户端（`gdbus` / `pyatspi`）只读总线，不读任何 JSON 文件。

## 2. 架构

```
WinForms 进程
├─ System.Windows.Forms                 控件树 + AccessibleName（唯一名字来源）
├─ winforms-a11y.dll                    DOTNET_STARTUP_HOOKS：后台线程等 OpenForms，
│                                        再 BeginInvoke 到 UI 线程**只采集**；
│                                        shim 调用（clear/register/notify）在本线程
└─ libwpfwin32.so                       AT-SPI over D-Bus 服务端 + 对象树
      wpf_atspi_register_control(_at) / _clear_controls / _notify_children_changed / _update_name
                                          ↑ shim 侧接口（40-build/native-shim）
AT-SPI 客户端（pyatspi / gdbus）── D-Bus ──┘
```

- 角色映射按 TBL-012（`push button` / `entry` / `list` / `combo box` / `panel` / `menu bar` 等），
  `menu item` 挂在 `menu bar` 下；名字空就是空，不兜底控件类型名（IF-051）。
  **映射表只有一份**：`WinFormsRoleMap.cs`，由本工程与 `LdpA11y.csproj`（`<Compile Include=... Link=...>`）
  共用；两条通路（AT-SPI over D-Bus 与 IF-071 JSON）逐条相等，不再各写一张表。
- 只有「节点签名」变化、或上一轮注册未全成功时才重注册，避免客户端树抖动。
- 钩子对非 WinForms 进程是 **no-op**：30 s 内等不到 `System.Windows.Forms` 就退出，
  WPF 应用只多一个后台线程，行为不受影响。

## 3. 从源码到可用的三步复现

依赖：.NET SDK **10.0.401**（钉点 `40-build/global.json`，`rollForward=latestFeature`；
默认用 `PATH` 里的 `dotnet`，可用 `LDP_SDK_DOTNET` 覆盖）。无 NuGet 包依赖。

```bash
# ① 构建（固定输出路径；打印产物/字节/sha256，失败非 0 退出）
node 40-build/appliers/winforms-a11y/build.mjs
#   → 40-build/appliers/winforms-a11y/bin/Release/net10.0/winforms-a11y.dll

# ② 装进框架目录（推荐整装：会同时重铺 shim/Win32 别名并重写 env.sh）
node 40-build/pack/install-runtime.mjs
#   或只覆盖钩子（运行时已装好的机器）：
LDP_FX="${LDP_FX:-$HOME/.local/share/ldp/dotnet/shared/Microsoft.WindowsDesktop.App/10.0.11}"
install -m 644 40-build/appliers/winforms-a11y/bin/Release/net10.0/winforms-a11y.dll "$LDP_FX/winforms-a11y.dll"

# ③ 挂载（MOD-61 挂载点，install-runtime 已写进 env.sh）
source ~/.local/share/ldp/dotnet/env.sh
# env.sh 里那一行：
# export DOTNET_STARTUP_HOOKS=<FX>/winforms-a11y.dll${DOTNET_STARTUP_HOOKS:+:$DOTNET_STARTUP_HOOKS}
```

只覆盖钩子（不做整装）时 `env.sh` 不会自动更新：把上面那一行 `export DOTNET_STARTUP_HOOKS=...`
追加到 `env.sh`（`<FX>` 换成实际框架目录），或在 `source env.sh` 之前手工 `export`。

**关掉这个桥**：`unset DOTNET_STARTUP_HOOKS`。WPF 不受影响；WinForms 树里控件名/角色会缺失，
只剩 shim 从窗口标题能拿到的那一层。

**没有 SDK 的机器**：`install-runtime.mjs` 缺产物时只打
`WARN LDP-E-PACK-213 ...`，照常装运行时（`env.sh` 此时不导出 `DOTNET_STARTUP_HOOKS`，
不会把不存在的程序集设成启动钩子）。

## 4. 验证

判据侧的老路径（探针自己设 `DOTNET_STARTUP_HOOKS`）不变：

```bash
node 50-verify/a11y/atspi-probe.mjs        # 期望末尾 verdict=PASS、rc=0
```

用 `env.sh` 挂载时，可在私有 AT-SPI 会话里用独立客户端确认（客户端只读总线）：

```bash
# 应用启动前：Xvfb + 私有 session bus + at-spi-bus-launcher + at-spi2-registryd
# 应用启动：source ~/.local/share/ldp/dotnet/env.sh
#           AT_SPI_BUS_ADDRESS=<org.a11y.Bus.GetAddress 的返回> dotnet WinFormsBasics.dll --scr SCR-07
gdbus call --address "$AT_SPI_BUS_ADDRESS" --dest org.a11y.atspi.Registry \
  --object-path /org/a11y/atspi/accessible/root \
  --method org.a11y.atspi.Accessible.GetChildren
# pyatspi 同口径：pyatspi.Registry.getDesktop(0) 里应看到 app=WinFormsBasics
```

判据口径（SCR-07，IF-071 → AT-SPI）：`frame` name=`WinFormsBasics` 下 6 个控件的
`role`+`name` 全对——`push button/确定`、`entry/输入`、`list/列表`、`combo box/下拉`、
`panel/子窗体容器`、`menu bar/菜单`；控件 `GetRole` 数值与 TBL-012 一致；
`Component.GetExtents` 非零（bounds 来自控件，**atspi-probe 的实时断言**）。

几何（bounds）的判据状态：**已实现、未纳入 `snapshot`/`assert-tree` 判据**。
`50-verify/a11y/expect/*.json` 里 `bounds` 非 null 的节点为 **0 个**，`snapshot.mjs` 见期望
null 即跳过 ⇒ `bounds_diff=0` 恒真，不能当「几何已验收」。要立判据必须另加非 null 期望
（那会让 SCR-07 变成窗口位置敏感），属另案。

## 5. 已知边界

1. **应用根多一个 `.NET-BroadcastEventWindow.<hash>.<n>` frame**：WinForms 内部的广播隐藏窗
   也是顶层 frame。客户端按 `name=WinFormsBasics` 过滤，别按「应用根第一个孩子」取。
2. **未接 FormsBootstrap 的进程内挂载点**：现在唯一的产线挂载方式是 `env.sh` 的
   `DOTNET_STARTUP_HOOKS`。直接 `dotnet app.dll` 而不经 `env.sh`（或启动器不带该变量）时没有桥。
3. 只遍历 `Application.OpenForms` + `Control.Controls` + `ToolStrip.Items`；虚拟化列表、
   第三方自绘控件、非 `Control` 宿主未覆盖。
4. 需要 AT-SPI 总线：应用进程要有 `AT_SPI_BUS_ADDRESS`（或 session bus 上的 `org.a11y.Bus`）。
   `env.sh` 不设它，与 WPF 的 AT-SPI 用法同口径。
5. 依赖部署位 shim 导出 `wpf_atspi_register_control*` 等符号；旧 shim 缺符号时钩子只写
   `[WF-A11Y] ...` 日志、不会把宿主应用带崩。
6. 仅 Linux x64 / `net10.0`；`.pdb` 不安装（部署位只放 `.dll`）。

## 6. 维护

- 改 `Bridge.cs` / `StartupHook.cs` / `WinFormsRoleMap.cs` 后重跑
  `node 40-build/appliers/winforms-a11y/build.mjs` **和**
  `node 40-build/wpf-port/build-port.mjs --only LdpA11y`（后者 Link 了同一份角色映射），
  两边都要 0 错 0 警；产物 sha256/字节变了要同步 `40-build/versions.lock` 与
  [版本登记](../../../00-admin/版本登记.md) 的 `winforms-a11y.dll` 条
  （`50-verify/versions/check-versions.mjs` 按部署位实测 sha）。
- 本机实测构建**可复现**：连续两次 `dotnet build -c Release` 产出同一 sha256
  （SDK 10.0.401，deterministic build），登记值以 `build.mjs` 输出为准。
- 相关编号：MOD-61（兼容层加载）/ MOD-63（MSAA 桥）见[《概要设计》](../../../30-design/概要设计.md)；
  TBL-012 见[《05-数据与清单设计说明》](../../../30-design/设计文档包/05-数据与清单设计说明.md)。
