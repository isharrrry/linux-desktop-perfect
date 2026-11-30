# 「点击」动作名取证（更正版，2026-11-18）

**更正**：本文件初版写「冻件里没有点击、部署件与源码不一致」——**错的，撤回**。
字符串在件里，只是编译器把它拆成三条立即数存储，连续字节搜索必然 0 命中。

## 反汇编证据（已观测）

文件 `/home/links-dev/.local/share/ldp/dotnet/shared/Microsoft.WindowsDesktop.App/10.0.11/libwpfwin32.so`
（sha `2679f21018444bca…`、820,848 B、inode 4757418）

`xxd -s 0x5e810 -l 96`：

```
5e818:  b8 87 bb ff ff        mov  eax, 0xffffbb87
5e820:  66 89 85 d4 01 00 00  mov  word [rbp+0x1d4], ax     ← 写入 87 bb（击的后两字节）
5e841:  c7 85 d0 01 00 00 e7 82 b9 e5
                              mov  dword [rbp+0x1d0], 0xe5b982e7  ← 写入 点 + e5
5e84b:  c6 85 d6 01 00 00 00  mov  byte [rbp+0x1d6], 0     ← NUL
```

拼起来在栈上得到：`e7 82 b9 e5 | 87 bb | 00` = **`点击` + NUL**。
对应源码 `40-build/native-shim/src/win32_atspi.c:1229`（commit `1196f08`，字面量在提交里是干净的 6 字节 UTF-8，`od -c` 已核）：

```c
snprintf(n->action_name, sizeof(n->action_name), "%s", "点击");
```

GCC 对短字面量做了立即数内联，所以 `.rodata` 里没有连续串——这和「件里没有这个串」是两回事。

## 所以

- 冻件与源码 `1196f08` **不矛盾**；平台的可复现性说法不被这条推翻。
- 质量的「字符串来源未观测」可以关掉：来源就是 shim 自己的字面量，编译成立即数。
- 教训：**短字符串字面量在优化后的二进制里可能不以连续字节形式存在，字节搜索不能当「有没有」的判据**；要判就得看反汇编或运行时。

## 工具

`50-verify/pm0109/bytefind.py` 仍可用于**长**串（如 `控件 bounds=`、`注入点`）的粗筛，
但结论必须再用反汇编/运行时确认，不能只凭 count=0 下判断。
