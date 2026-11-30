# PM-0258：libatspi 收到重复 `AddAccessible` 会不会更新接口集（反汇编证据）

日期 2026-11-21 · 平台与服务端开发程序员 · 只读反汇编，不占 `:10`、未换件

复核对象：`/usr/lib/x86_64-linux-gnu/libatspi.so.0`（`libatspi2.0-0` **2.44.0-3**，`libatspi.so.0.0.1`）
方法：`readelf --debug-dump=frames-interp` 取 FDE 真实函数边界 + `objdump -d -M intel` 反汇编 + `objdump -T` 符号解析。
地址都是该 `.so` 的运行时 vaddr（`file`/`nm` 同库同版本可复现）。

## 1. 结论（一句话）

**会更新。** 同 path 的重复 `AddAccessible` 走的是「按 `(bus, path)` 取已有对象 → 就地覆盖接口集/states/name/role/desc → 刷缓存掩码」，
**没有任何「已存在就跳过」的判断**。所以 317 条重复信号客户端是吃的。

## 2. 证据链（全在 `libatspi.so.0` 内）

### 2.1 信号收发循环：`AddAccessible` 只进一个分支

`sig` 分发函数（FDE `0x22e10..0x2323a`，队列循环 `g_queue_pop_head`）：

```
0x22e2c  sub rsp,0xb8
0x22e46  mov DWORD PTR [rip+0x16320],0x1      # 0x39170 <cache_signal_type+0x40>  ← 置「有 cache 信号」标志
0x22e69  call dbus_message_is_method_call     ; 非方法调用
0x22e87  call dbus_message_is_signal (0x2813e, "AddAccessible"@0x2814a)  → jne 0x230b0
0x22ea2  call dbus_message_is_signal (…, 0x28158)  → "RemoveAccessible" → jne 0x22fe0
0x22ec1  call dbus_message_is_signal (…, 0x2817a, 0x28169) → 其它事件
0x22ece  dbus_message_unref / dbus_connection_unref / g_free → 继续循环
```

### 2.2 `AddAccessible` 分支：校验签名后直接交给 `sub_1e980`

```
0x230b0  dbus_message_get_signature
0x230b7  …
0x230c9  strcmp(sig, *0x38ee0)   ; 候选签名 A
0x230e2  strcmp(sig, *0x38ea0)   ; 候选签名 B
0x230e9  jne 0x231f0             ; 都不匹配 → g_log 警告，丢弃
0x230ef  dbus_message_iter_init
0x23102  call 0x1e980            ; ← 真正的处理函数（无返回值使用）
0x23107  jmp 0x22e94
```

**对比 `RemoveAccessible` 分支（0x22fe0）**：它先 `dbus_message_get_sender`（`0x22fe7`），再 `g_hash_table_remove` + `g_object_run_dispose`。
`AddAccessible` 分支**没有** `dbus_message_get_sender` ⇒ **不按 sender 过滤**，任何连接广播都会被处理。

### 2.3 `sub_1e980`（FDE `0x1e980..0x1ec7a`，191 条指令）= 就地更新

按顺序（关键指令）：

| 地址 | 指令 | 作用 |
|---|---|---|
| `0x1e9c8` | `call get_reference_from_iter` | 读 `(so)` 第一项 = 节点 bus+path |
| `0x1e9da` | `call 0x17f30` | **取已有对象**（按 `(bus,path)` 查表，有就返回同一个 `AtspiAccessible*`） |
| `0x1e9fc` | `get_reference_from_iter` + `0x1ea19 call 0x17f30` | 读父节点并解析，写 `[acc+0x28]` |
| `0x1ea2a` | `dbus_message_iter_get_arg_type` == `0x69`('i') | 有 index 就写子项指针数组（`0x1ebd9 g_ptr_array_set_size`、`0x1eba7 g_object_ref`） |
| `0x1ea3b` | `== 0x61`('a') | 有 interfaces 数组就递归 |
| **`0x1ea54`** | **`call 0x17db0 `_atspi_dbus_set_interfaces`** | **用新数组替换接口集** |
| `0x1ea77`/`0x1ea89` | `g_strdup` 写 `[acc+0x40]` | 覆盖 name |
| `0x1ea9a`/`0x1eaa6` | 写 `[acc+0x38]` | 覆盖 role |
| `0x1eac4`/`0x1ead6` | `g_strdup` 写 `[acc+0x48]` | 覆盖 description |
| `0x1eae5` | `call 0x1e6c0 `_atspi_dbus_set_state` | 覆盖 states |
| **`0x1eafa`** | **`call 0x17d90 `_atspi_accessible_add_cache`，`esi=0x2d`** | **刷新缓存掩码（45）** |
| `0x1eb08` | `atspi_state_set_contains(acc+0x50, 0x1f)` | 检查 DEFUNCT 位 |
| `0x1ec58` | `call _atspi_accessible_add_cache(acc, 0x2)` | 接口数组非空时再补一位 |

**没有 `g_hash_table_lookup` 后「已存在则 return」的分支**；`0x17f30` 返回的正是已有对象，之后一路无条件写。

### 2.4 `_atspi_dbus_set_interfaces`（FDE `0x17db0..0x17f25`）只接受 `as`

```
0x17ddb  dbus_message_iter_get_signature
0x17de7  cmp BYTE PTR [sig], 0x61      ; 必须是 'a'
0x17e40  cmp BYTE PTR [sig+1], 0x73    ; 必须是 's'
0x17e46  cmp BYTE PTR [sig+2], 0      ; 必须是单层 "as"
0x17e66  dbus_message_iter_recurse      ; 逐元素
0x17e92  dbus_message_iter_get_basic
0x17ea2  strcmp(字符串, …)             ; 按接口名匹配
```

⇒ 我们的载荷 interfaces 数组是 `DBUS_TYPE_ARRAY "s"`（签名 `as`），**正好对**。

### 2.5 库认识 `org.a11y.atspi.Value`

`strings libatspi.so.0` 里 23 个 `org.a11y.atspi.*` 接口名全部在表内，**含 `org.a11y.atspi.Value`** ⇒ 不会被当未知接口丢掉。
（同一份表还有 Accessible/Action/Application/Cache/Collection/Component/Document/EditableText/Event.*/Hyperlink/Hypertext/Image/LoginHelper/Registry/Selection/Table/TableCell/Text/Value。）

## 3. 对 r5 窗的解释边界（不越权定判词）

「客户端缓存不吃重复信号」这条**排除**。那 `VALUE_DECLARED=0` 剩两种可能，都要下一窗分辨：

1. **探针时序**：`iface.txt` 是 push 相开始时的**一次性快照**，抓完后进程退出；monitor 的 317 条信号发生在这之后，没有任何客户端在收。
   ⇒ 下一窗必须在**推送稳态之后**（例如 click 后 ≥10 s、`set_value` 已多次）重新枚举一次接口，而不是只看首拍。
2. **缓存掩码/读法**：`_atspi_accessible_add_cache(acc, 0x2d)` 记的掩码若不含 `get_interfaces()` 要的那位，客户端可能回落到 D-Bus `Accessible.GetInterfaces` —— 但窗内 `GetInterfaces` 只有 2 次，说明客户端认为缓存命中、没回落。
   ⇒ 若第 1 条排除后仍为 0，就要查 `atspi_accessible_get_interfaces` 读的是哪个字段（本次未反汇编该函数，标**未观测**）。

## 4. 未观测（写清）

- `atspi_accessible_get_interfaces()` 的函数体未反汇编（本次只核到「信号处理会更新」这一层）。
- `0x38ee0` / `0x38ea0` 两个候选签名串的**具体内容**未取（只知是 `dbus_message_iter_get_signature` 的 strcmp 目标；我们的载荷能进 `0x230ef` 分支已由 r5 现象间接说明——若签名不匹配会走 `0x231f0` 的 g_log 丢弃）。
- 未做「真实客户端在线 + 信号更新前后 `get_interfaces()` 对比」的端到端实验（私有 bus 需另起 registryd，本次时间不够）。

## 5. 命令（可复现）

```bash
readelf --debug-dump=frames-interp /usr/lib/x86_64-linux-gnu/libatspi.so.0 | grep pc=
objdump -d --no-show-raw-insn -M intel /usr/lib/x86_64-linux-gnu/libatspi.so.0
strings -a /usr/lib/x86_64-linux-gnu/libatspi.so.0 | grep '^org.a11y.atspi\.'
dpkg -s libatspi2.0-0 | grep Version     # 2.44.0-3
```

脚本：`/home/links-dev/deploy-artifacts/pm0256/disasm-addaccessible.py`、`disasm-addacc2.py`、`disasm-addacc3.py`、`disasm-sub1e980b.py`、`probe-iface-value.py`
