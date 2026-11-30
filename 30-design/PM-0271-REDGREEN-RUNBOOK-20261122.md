# PM-0271 红绿压测 runbook（系统与底层，2026-11-22）

只写命令与前置，不执行窗口；窗口归运维。

## 1. 件与可重建

- 新件：`/home/links-dev/deploy-artifacts/pm0271/libwpfwin32.pm0271.so`
  = `abfcd54f…` / 839,112 B。
- 来源提交：`51b2fcd4…`（只改 `40-build/native-shim/src/win32_atspi.c`，+66/−23）。
- 重建配方（已实测逐字节相同）：
  ```
  git archive 51b2fcd4 40-build/native-shim | tar -x -C /tmp/pm0271-stage
  cd /tmp/pm0271-stage/40-build/native-shim && rm -rf obj bin && mkdir obj bin && bash build-shim.sh
  sha256sum bin/libwpfwin32.so   # 期望 abfcd54f…（839112）
  ```

## 2. 红/绿命令（一条命令内先旧后新，同一负载）

驱动脚本 `pm0271-stress-window.sh` = `5e602617…`（已钉死客户端 `0dd2b98d…`、
判据 `3810ebc2…`、契约 `e0acb7e6…`、launcher `3f6b7c4c…`、FRESH `c493ff18…`）。

```bash
# ⓪ 前置检查（只读 + 3 s 烟测，不动盘面）
bash /home/links-dev/deploy-artifacts/pm0271/pm0271-stress-window.sh --mode dry-run

# ① 红绿一轮：旧件 600 s（红门开启）→ 换 abfcd54f… → 新件 600 s → 自动恢复基线
bash /home/links-dev/deploy-artifacts/pm0271/pm0271-stress-window.sh \
     --mode real --dur 600 --threads 8 --refresh-every 3 --red-gate
```

- `--red-gate`：旧件没有红证据就整轮判 `TEST_NOT_RED/4`，不许拿新件的绿当结论。
- 两件同一次调用里跑，线程数/时长/刷新频率/几何全同 ⇒ 天然满足「时长差 ≤10%、调用差 ≤20%」的公平门。
- 每件落三份输入：`run.txt` / `client-stats.txt` / `app-abort.txt`，`SUMMARY.txt` 里带各自 sha。

## 3. 前置在位核对（2026-11-22 16:0x 实测）

- 现役 shim：`/home/links-dev/.local/share/ldp/dotnet/shared/Microsoft.WindowsDesktop.App/10.0.11/libwpfwin32.so`
  = `ac1ac2ec…` / 839,008 B（= 旧件，红跑对象）。
- 现役托管件：`/home/links-dev/stpkg/SourceTree/app-3.4.15/UiaBridge.dll` = `cd9b633b…`。
- 回滚件 `ac1ac2ec…` 在盘三处：现役 FX 那份、`pm0266/rebuild-ac1ac2ec/bin/`、
  `pm0256/getstate-20261121/native-shim/bin/`；脚本还会在窗目录留
  `rollback/libwpfwin32.so.ac1ac2ec`。

## 4. 收尾（必须）

- 脚本自带恢复：终态 = managed `cd9b633b…` + shim `ac1ac2ec…`，`FRESH`×3，几何 600×518+144,96。
- 若中途失败，一条命令回基线：
  `bash /home/links-dev/deploy-artifacts/pm0271/pm0271-stress-window.sh --mode rollback <window-dir>`
- 交回时必须带：`SUMMARY.txt` sha、两件三份输入 sha、`FINAL_SHIM_SHA`、`FINAL_MANAGED_SHA`、`FINAL_GEOM`。

## 5. 边界

- 本件只测「空 path 竞态」这一条；`UNKNOWN_METHOD` 只记 FACT，不纳入判定。
- 新件回退 >0 记 FACT 并判 4，不算绿。
- 绿了也只证明「同负载下 600 s 未复现」，不等于「永不复现」。
