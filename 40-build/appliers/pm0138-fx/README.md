# pm0138-fx：WPF 程序集怎么来（**DLL 一律不进仓**）

本目录是 `Pm0138Fix` / `DiffPanelFix` 的**构建期引用件目录**：这两个 applier 编译时需要
`PresentationFramework.dll`、`PresentationCore.dll`、`WindowsBase.dll`（`System.Xaml.dll` 一并取）。
发布清理 M1 之后这 4 件已移出仓库，仓里只剩 `fetch.sh`、`SOURCES.txt`、`out-moved/`（本机暂存，不入索引），
所以**取件是构建的前置步骤**。

## 0. 一句话口径

- **DLL 不进仓**：放在仓外目录，缺省 `$HOME/.cache/ldp/pm0138-fx`（`fetch.sh --from-nuget` 就写这里）。
- 工程用 `PM0138_FX` 指过去；`HintPath` = `$(PM0138_FX)\<程序集>.dll`，未设置时回落到仓库内本目录。

| 工程 | `PM0138_FX` 回落值 | 出处 |
|---|---|---|
| `40-build/appliers/pm0138fix/Pm0138Fix.csproj` | `$(MSBuildThisFileDirectory)..\pm0138-fx` | 本文件 §1 |
| `40-build/appliers/diffpanel-hscroll/fix/DiffPanelFix.csproj` | `$(MSBuildThisFileDirectory)..\..\pm0138-fx` | 本文件 §1 |

环境变量同名即生效（MSBuild 把环境变量当初始属性），也可以显式传 `-p:PM0138_FX=<目录>`。

## 1. 一条命令（推荐路径，本机实测）

```bash
# 1) 取微软官方「引用程序集」到仓外目录（缺省 $HOME/.cache/ldp/pm0138-fx）
bash 40-build/appliers/pm0138-fx/fetch.sh --from-nuget

# 2) 指过去构建
PM0138_FX=$HOME/.cache/ldp/pm0138-fx \
  dotnet build 40-build/appliers/pm0138fix/Pm0138Fix.csproj -c Release
```

`fetch.sh --from-nuget` 行为：

- 下载 `https://api.nuget.org/v3-flatcontainer/microsoft.windowsdesktop.app.ref/10.0.11/microsoft.windowsdesktop.app.ref.10.0.11.nupkg`，nupkg 缓存在 `<目标>/.nupkg/`；
- 解出 `ref/net10.0/{PresentationFramework,PresentationCore,WindowsBase,System.Xaml}.dll` 到目标目录；
- **跳过** `SOURCES.txt` 的自编快照 sha 校验，改为把下载件的 sha256/字节打印并写入 `<目标>/SHA256SUMS.downloaded`；
  校验：`cd <目标> && sha256sum -c SHA256SUMS.downloaded`；
- `--runtime` 换成 `Microsoft.WindowsDesktop.App.Runtime.win-x64`（实现程序集，`runtimes/win-x64/lib/net10.0/*.dll`）；
- `--version <v>` 换版本，`--out <目录>` 换目标目录。

## 2. 三种获取方法

### (a) NuGet 引用程序集 `Microsoft.WindowsDesktop.App.Ref`（只有元数据，编译够用）

直接走 flatcontainer（无需 SDK，改版本只改 URL 里的 `<v>`）：

```bash
V=10.0.11
mkdir -p "${PM0138_FX:-$HOME/.cache/ldp/pm0138-fx}"
curl -fSL -o /tmp/wsd-ref.nupkg \
  "https://api.nuget.org/v3-flatcontainer/microsoft.windowsdesktop.app.ref/$V/microsoft.windowsdesktop.app.ref.$V.nupkg"
unzip -l /tmp/wsd-ref.nupkg | grep 'ref/net10.0/'
unzip -p /tmp/wsd-ref.nupkg ref/net10.0/PresentationFramework.dll > "${PM0138_FX:-$HOME/.cache/ldp/pm0138-fx}/PresentationFramework.dll"
unzip -p /tmp/wsd-ref.nupkg ref/net10.0/PresentationCore.dll      > "${PM0138_FX:-$HOME/.cache/ldp/pm0138-fx}/PresentationCore.dll"
unzip -p /tmp/wsd-ref.nupkg ref/net10.0/WindowsBase.dll           > "${PM0138_FX:-$HOME/.cache/ldp/pm0138-fx}/WindowsBase.dll"
unzip -p /tmp/wsd-ref.nupkg ref/net10.0/System.Xaml.dll           > "${PM0138_FX:-$HOME/.cache/ldp/pm0138-fx}/System.Xaml.dll"
```

等价走 NuGet 客户端（`PackageDownload` 会把包还原进全局包目录，`--packages` 可指定落点）：

```bash
mkdir -p /tmp/fxdl && cat > /tmp/fxdl/fxdl.csproj <<'EOF'
<Project Sdk="Microsoft.NET.Sdk">
  <PropertyGroup><TargetFramework>net10.0</TargetFramework></PropertyGroup>
  <ItemGroup><PackageDownload Include="Microsoft.WindowsDesktop.App.Ref" Version="[10.0.11]" /></ItemGroup>
</Project>
EOF
dotnet restore /tmp/fxdl/fxdl.csproj --packages /tmp/fxdl/pkgs
# 取到 /tmp/fxdl/pkgs/microsoft.windowsdesktop.app.ref/10.0.11/ref/net10.0/*.dll
```

**sha 校验位置**：`fetch.sh --from-nuget` 把每件的 sha256/字节写进 `<目标>/SHA256SUMS.downloaded`
（`sha256sum -c` 可直接校验）。10.0.11 的本机实测值见 §5，手工比对用。
注意：`fetch.sh --check` 只比对 `SOURCES.txt` 的**自编快照**值，对 NuGet 官方件必然判 FAIL，别用它验官方件。

### (b) NuGet `win-x64` 运行时包（实现程序集）

```bash
V=10.0.11
curl -fSL -o /tmp/wsd-win-x64.nupkg \
  "https://api.nuget.org/v3-flatcontainer/microsoft.windowsdesktop.app.runtime.win-x64/$V/microsoft.windowsdesktop.app.runtime.win-x64.$V.nupkg"
unzip -l /tmp/wsd-win-x64.nupkg | grep 'runtimes/win-x64/lib/net10.0/'
# 解包路径：runtimes/win-x64/lib/net10.0/{PresentationFramework,PresentationCore,WindowsBase,System.Xaml}.dll
mkdir -p /tmp/fx-rt
unzip -p /tmp/wsd-win-x64.nupkg runtimes/win-x64/lib/net10.0/PresentationFramework.dll > /tmp/fx-rt/PresentationFramework.dll
# 或一次全取：bash 40-build/appliers/pm0138-fx/fetch.sh --from-nuget --runtime --out /tmp/fx-rt
```

这批是 **win-x64 的 Windows PE / R2R 实现件**（体积比 Ref 包大一个数量级），
在本仓只当「编译期引用」或「与部署位实现件比对的参照」用，**不能在 Linux 上直接加载运行**。
Ref 与 Runtime 解到**同一个**目标目录会互相覆盖，两种都要留时用不同 `--out`（例如
`$HOME/.cache/ldp/pm0138-fx` 放 ref、`$HOME/.cache/ldp/pm0138-fx-rt` 放 runtime）。

### (c) 从 Windows 的 .NET Desktop Runtime 拷，或从源码 `dotnet/wpf` 自编

- **Windows 安装件**（实现程序集，路径随 .NET 版本）：
  `C:\Program Files\dotnet\shared\Microsoft.WindowsDesktop.App\<ver>\{PresentationFramework,PresentationCore,WindowsBase,System.Xaml}.dll`
  拷到仓外目录后同样用 `PM0138_FX` 指过去。注意这些是**微软官方实现件**，与本仓部署位
  `$HOME/.local/share/ldp/dotnet/shared/Microsoft.WindowsDesktop.App/10.0.11` 的现役件同源不同构建，sha 通常不等。
- **源码自编**：WPF 是开源的（<https://github.com/dotnet/wpf>）。上游仓库根目录的 `build.cmd`
  需要 **Windows + Visual Studio 2022**（构建说明见上游 `Documentation/developer-guide.md`），
  默认编 x86，要 x64 用 `build.cmd -plat x64`，产物落在上游仓库的 `artifacts/` 下。
  本仓的移植链是另一条路：`node 40-build/wpf-port/build-port.mjs --map` ⇒ `40-build/wpf-port/out/`，
  它就是 `fetch.sh` 本机取件模式的候选源之一（但那批产物**逐字节不可复现**，通常对不上 `SOURCES.txt` 的 sha）。

## 3. ref 与 runtime 的区别

| 维度 | Ref 包（`Microsoft.WindowsDesktop.App.Ref`） | Runtime 包（`Microsoft.WindowsDesktop.App.Runtime.win-x64`） |
|---|---|---|
| 内容 | 引用程序集：只有元数据、方法体是 `throw null` 桩 | 实现程序集：带真实 IL（R2R/win-x64） |
| 用途 | **编译引用**（csc 只需要元数据） | 运行期实现，或与部署件比对 |
| 体积（10.0.11） | 4 件合计 ≈ 1.26 MB（含 System.Xaml） | 4 件合计 ≈ 27.7 MB |
| 平台 | 跨平台可读 | win-x64 PE，本仓 Linux 上不能加载 |
| 本仓用法 | `fetch.sh --from-nuget`（缺省） | `fetch.sh --from-nuget --runtime` |

两个包都能让本工程编过（§5 有两次实测）；日常构建选 ref（小、快），要核对实现件才用 runtime。

## 4. 为什么它们的 sha 不会等于 `SOURCES.txt` 的值

`SOURCES.txt` 的 4 个 sha256 是**本仓自编 FX 旧快照**（`ProductVersion=10.0.11-wpf-linux`、
`FileVersion=10.0.1126.37416`，`git_rev 0e2ef8d` 入仓），不是微软官方件。差异来源：

1. **构建方式不同**：自编链是「MIT 上游源码 + 本仓补丁」在 Linux 上编出来的（`build-port.mjs`），
   微软官方件是在微软的 Windows 构建机上编的；
2. **不可逐字节复现**：托管件的 PE 时间戳、MVID、PDB 路径、资源区都会变，连本仓自己重建两次也对不上（`SOURCES.txt` 末尾那条 `reproducible=no`）；
3. **ref 与实现件本就不是一类东西**：ref 件没有方法体，`PresentationCore.dll` 只有 546 KB，自编实现件是 3.6 MB 量级，sha 自然不可能相同。

所以：`fetch.sh` 的本机取件模式（逐件比对自编快照 sha）与 `--from-nuget` 模式（比对官方下载件）是**两条独立口径**，
不要拿一边的 sha 去验另一边。

## 5. 本机实测读数（2026-12-01，SDK 10.0.401，Linux）

取件（`fetch.sh --from-nuget`，目标 `$HOME/.cache/ldp/pm0138-fx`）：

| 件 | 字节 | sha256 | 包内路径 |
|---|---|---|---|
| PresentationCore.dll | 546088 | `51eece13f522485a0e2377888b0ffec539f20a5524bd8ee9a866193cb399818d` | `ref/net10.0/` |
| PresentationFramework.dll | 535888 | `e6c94a8b599f465f6743e083de8e4bce5481931c129c071f0783750a8dc0b4b9` | `ref/net10.0/` |
| WindowsBase.dll | 106792 | `945f7437627bb2224c97a1d4c38f3ca1428f3bcdca6033175352ba6f41d87df3` | `ref/net10.0/` |
| System.Xaml.dll | 69416 | `cf7e54b6c1e4615c79fed8a8e3339d8c5d3eaebedf8e14e465b558506c23c5c7` | `ref/net10.0/` |

ref 包 `microsoft.windowsdesktop.app.ref.10.0.11.nupkg` = 7716307 B /
`cbc9e8c668e022fa2db927a2dc258ec12e277188fdb95e2239a6ae9545160a6f`；
runtime 包 = 39172023 B / `3aaa3c2ac928a0da1d677caeee6405d1cdd0ae1ccd7a23a8e293a8cb6f009669`。

构建（`PM0138_FX=<目录> dotnet build 40-build/appliers/pm0138fix/Pm0138Fix.csproj -c Release`）：

| 引用件 | 结果 | 产物 |
|---|---|---|
| ref（缺省） | 0 警告 / 0 错误 | `bin/Release/net10.0/linux-x64/Pm0138Fix.dll`（6144 B） |
| runtime（`--runtime`） | 0 警告 / 0 错误 | 同上（6144 B，sha 因 MVID/时间戳不同而不同） |

> 产物 6144 B 与 `SOURCES.txt` 里 6656 B 的历史读数不同，属预期（`reproducible=no`，
> 且历史读数是 Windows + SDK 10.0.203 上取的）。工程已设 `<Private>false</Private>`，
> 引用件不会被复制进 `bin/`，避免把 ref 桩件混进部署目录。

## 6. 以后升级 WPF 版本改哪一行

只改 `fetch.sh` 顶部的 `NUGET_VER=10.0.11` 一行（两个包 id 共用同一个版本号）；
`Pm0138Fix.csproj` / `DiffPanelFix.csproj` 不用动（版本信息不在工程里，路径由 `PM0138_FX` 决定）。
