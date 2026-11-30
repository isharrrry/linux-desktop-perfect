# 上游 framework pack 取件缓存（不入库）

`40-build/pack/build-pack.mjs` 的输入是上游 `Microsoft.WindowsDesktop.App` 的两个包，放在本目录：

| 文件 | 来源 | 取件命令 | sha256 |
|---|---|---|---|
| `microsoft.windowsdesktop.app.ref.10.0.11.nupkg` | NuGet 包缓存（`~/.nuget/packages/microsoft.windowsdesktop.app.ref/<ver>/`） | `node 40-build/pack/build-pack.mjs` 在文件缺失时自动从缓存目录打包生成 | `282bd9a2deea405c6174489828be0cf5c08c7c58d0d9c331bc90a201febe1cd1` |
| `microsoft.windowsdesktop.app.runtime.win-x64.10.0.11.nupkg` | nuget.org flat container | 见下 | `3aaa3c2ac928a0da1d677caeee6405d1cdd0ae1ccd7a23a8e293a8cb6f009669` |

实测字节数：Ref `7636261`、Runtime `39172023`。文件名里的版本与 `build-pack.mjs`、`install-runtime.mjs` 的默认 `--ver` 绑定，换版必须重取。

## Runtime pack 取件

```bash
mkdir -p 40-build/lock/packs
curl -sSL -o 40-build/lock/packs/microsoft.windowsdesktop.app.runtime.win-x64.10.0.11.nupkg \
  https://api.nuget.org/v3-flatcontainer/microsoft.windowsdesktop.app.runtime.win-x64/10.0.11/microsoft.windowsdesktop.app.runtime.win-x64.10.0.11.nupkg
```

**为什么取 `win-x64`**：上游只发 `win-*` RID（IF-023）。托管层是 IL，去掉 Windows 原生件后与平台无关；Linux 落点由 `runtimes/linux-x64/native/` 的自产 `.so` 提供，组装时由 `build-pack.mjs` 改布局。

## sha256 校对（取件/生成后必做）

```bash
cd 40-build/lock/packs
printf '%s  %s\n' \
  '282bd9a2deea405c6174489828be0cf5c08c7c58d0d9c331bc90a201febe1cd1' 'microsoft.windowsdesktop.app.ref.10.0.11.nupkg' \
  '3aaa3c2ac928a0da1d677caeee6405d1cdd0ae1ccd7a23a8e293a8cb6f009669' 'microsoft.windowsdesktop.app.runtime.win-x64.10.0.11.nupkg' | sha256sum -c -
# 期望两行都以「: OK」结尾
```

两个包都不入库（见下「纪律」1），所以**干净 clone 下两行 sha256 都无从算起**：先按上表取件/生成，再按上表校对，对不上就不要跑 `build-pack`（错包会一路错到运行期）。本仓没有 `verify-manifest.sh`（`find . -name 'verify-manifest*'` 零命中），校验用 `sha256sum -c`；产物侧的 sha256 由 `40-build/pack/build-pack.mjs` 写进 `40-build/pack/pack-report.json`（`ref.sha256` / `runtime.sha256`）。

版本号在 4 处各写一份，换版要同改（当前均为 `10.0.11`）：`40-build/pack/build-pack.mjs` 的默认 `--ver`、`40-build/pack/install-runtime.mjs` 的默认 `--ver`、`40-build/sdk/LinuxDesktopPerfect.WindowsDesktop.props` 的 `LdpPackVersion`、`40-build/Directory.Packages.props` 的 `WindowsDesktopPackVersion`。

## 纪律

1. 本目录的 `.nupkg` 不入版本控制（`.gitignore` 已排除）：取件命令可复算，且单件 39 MB。
2. `build-pack.mjs` 不联网；缺件时按 `LDP-E-PACK-205` 报错退出，不静默跳过。
3. 组装后清掉 NuGet 全局缓存里的同版目录（`~/.nuget/packages/microsoft.windowsdesktop.app.ref/<ver>` 等），否则 `restore` 会命中缓存里的上游件而不是自产件（IF-023 同名同版的必要代价）。

## 离线桩包

`offline-feed/` 是另一件事（D-002：dnceng 私有源不可达时的构建期空桩包），由 `make-stub-feed.mjs` 生成，与本目录无关。
