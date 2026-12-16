# AX7010 双通道 TDC：Vitis 裸机验证

本目录提供 Zynq-7000 PS 侧的裸机应用和 Vitis 2026.1 Python 流程，用于验证 AX7010 上两路 AXITDC 的 AXI 寄存器、BRAM 时间戳读回及 KEY1／KEY2 实键输入。无需物理 UART，菜单通过 JTAG ARM DCC 终端显示。

## 文件

- `export_xsa.tcl`：打开现有 `TDCsystem.xpr`，导出包含 bitstream 的 `TDCsystem.xsa`；不重新实现设计。
- `build_app.py`：使用 Vitis 2026.1 Python API 创建／复用 standalone 平台和应用，并编译 ELF。
- `tdc_app/src/tdc_app.c`：双通道初始化、5 秒实键采集、时间戳打印及码密度直方图菜单。
- `run_tdc.py`：通过 JTAG 初始化 PS、烧录 PL、运行应用并自动执行自检；可选进入实键采集。

## 1. 导出硬件平台

在仓库根目录运行：

```sh
vivado -mode batch -source vitis/export_xsa.tcl
```

脚本默认寻找 `TDCsystem/TDCsystem.xpr`。工程位于别处时，显式传入路径：

```sh
vivado -mode batch -source vitis/export_xsa.tcl -tclargs /path/to/TDCsystem.xpr
```

输出为 `vitis/TDCsystem.xsa`。该文件由本地工程生成，不提交到仓库。

## 2. 构建应用

```sh
vitis -s vitis/build_app.py
```

Vitis 2026.1 使用新的 Python API，本流程不依赖旧版 XSCT。Windows 下若遇到路径长度问题，可先用 `subst` 将仓库映射为短盘符，再从该盘符运行。

生成的文件包括：

- `vitis/ws/tdc_app/build/tdc_app.elf`
- `vitis/ws/tdc_pf/export/tdc_pf/sw/boot/fsbl.elf`
- `vitis/ws/tdc_pf/hw/sdt/TDCsystem.bit`

## 3. 烧录并自检

连接 AX7010 的电源和 JTAG，然后运行：

```sh
vitis -s vitis/run_tdc.py
```

脚本依次执行 FSBL 初始化、PL 配置和 PS–PL 收尾，再启动应用并发送 `i` 自检命令。成功时两路均打印 `rdy=1`，最后出现 `TDC_SELFTEST_PASS`。

无启动镜像时 FSBL 停在 `FsblHookFallback()` 是预期行为。PL 配置后仍需按生成的 `ps7_post_config` 流程解锁 SLCR、启用电平转换器并释放 PL 复位，否则 AXI 访问可能超时。

## 4. KEY1／KEY2 实键采集

Windows `cmd.exe`：

```bat
set TDC_MODE=keys
vitis -s vitis\run_tdc.py
```

Linux／macOS：

```sh
TDC_MODE=keys vitis -s vitis/run_tdc.py
```

自检后应用进入 5 秒采集窗口。看到 `KEY_ACQUISITION_ACTIVE` 或“采集 5 秒”后，反复按下并松开 KEY1、KEY2。按键空闲为高电平，TDC 在松开时的上升沿记录事件。

如需在采集前预留准备时间，可设置 `TDC_KEY_DELAY`（秒）。只有真正进入 5 秒采集窗口后的按键才会被记录。

## 已完成的板上验证

在 AX7010（XC7Z010）、Vivado／Vitis 2026.1 环境下已验证：

- PL bitstream 烧录成功，PS–PL AXI 寄存器访问恢复；
- 两路 TDC 初始化与自检通过，均返回 `rdy=1`；
- KEY1／KEY2 实键采集分别读回 3 条和 5 条时间戳；
- 修正裸机 `xil_printf` 的时间戳格式后，应用重新编译成功。

本验证只覆盖 TDC 与按键输入，不包含 SPAD 淬灭电路、多通道扩展或码密度标定。
