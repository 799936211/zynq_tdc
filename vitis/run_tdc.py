"""Program AX7010 and run the TDC bare-metal app with Python XSDB.

Run through the Vitis 2026.1 Python console, not legacy XSCT:
    vitis -s run_tdc.py
Set TDC_MODE=keys to run the 5-second KEY1/KEY2 acquisition after self-test.
"""
import atexit
import os
import socket
import time
import xsdb

here = os.path.dirname(os.path.abspath(__file__))
ws = os.path.join(here, "ws")
bit = os.path.join(ws, "tdc_pf", "hw", "sdt", "TDCsystem.bit")
fsbl = os.path.join(ws, "tdc_pf", "export", "tdc_pf", "sw", "boot", "fsbl.elf")
app = os.path.join(ws, "tdc_app", "build", "tdc_app.elf")
for artifact in (bit, fsbl, app):
    if not os.path.isfile(artifact):
        raise FileNotFoundError("Missing build artifact: " + artifact)

atexit.register(xsdb.dispose)
session = xsdb.start_debug_session()
session.connect(url="TCP:127.0.0.1:3121")
print("TARGETS_BEFORE:", session.targets())

# 清理上次异常留下的 AXI/DAP 状态，保证脚本可重复运行。
apu = session.targets(1)
apu.rst(type="system")
time.sleep(1)

# Initialize clocks, DDR and other PS peripherals with the generated FSBL.
a9 = session.targets("--set", filter="name =~ *A9*0")
a9.rst(type="processor")
a9.dow(file=fsbl)
a9.con()
time.sleep(2)
try:
    a9.stop()
except Exception as exc:
    print("FSBL_STOP_NOTE:", exc)
print("PS_INIT_DONE")

# Configure the PL with the bitstream carried inside the exported XSA.
pl = session.targets("--set", filter="jtag_device_name == xc7z010")
pl.fpga(file=bit)
print("PL_PROGRAM_DONE")

# FSBL 在无启动镜像时会进入 fallback，未执行 ps7_post_config。
# 烧入 PL 后必须启用 PS-PL 电平转换器，并释放四路 PL 复位。
apu = session.targets(1)
session.configparams("force-mem-accesses", 1)
apu.mwr(address=0xF8000008, words=0x0000DF0D)  # SLCR unlock
apu.mask_write(0xF8000900, 0x0000000F, 0x0000000F)
apu.mask_write(0xF8000240, 0xFFFFFFFF, 0x00000000)
apu.mwr(address=0xF8000004, words=0x0000767B)  # SLCR lock
time.sleep(0.1)
print("PS_PL_LEVEL_SHIFTERS_AND_RESETS_READY")
for address in (0xF800010C, 0xF8000170, 0xF8000900, 0xF8000240):
    print("PS_REG_%08X:" % address, apu.mrd(address=address))

# 在应用尚未发起任何 AXI 访问时，直接探测两路 TDC 控制寄存器。
# 若这里超时，问题在 PS-PL 时钟/复位/位流；若成功而应用卡住，再查软件内存属性。
print("PRE_APP_TDC0:", apu.mrd(address=0x43C00000))
print("PRE_APP_TDC1:", apu.mrd(address=0x43C20000))

# Download the application, then use ARM DCC over JTAG as the console.
# FSBL 已完成 PS/DDR 初始化；此处不要再次复位，以免 DDR 重新进入复位。
a9 = session.targets("--set", filter="name =~ *A9*0")
a9.dow(file=app)
port = int(a9.jtagterminal("--socket"))
console = socket.create_connection(("127.0.0.1", port), timeout=5)
console.settimeout(0.2)
print("JTAG_CONSOLE_PORT:", port)


def read_console(seconds):
    end = time.time() + seconds
    chunks = []
    while time.time() < end:
        try:
            data = console.recv(4096)
            if not data:
                break
            chunks.append(data)
            print(data.decode("utf-8", errors="replace"), end="", flush=True)
        except socket.timeout:
            pass
    return b"".join(chunks)


try:
    a9.con()
    boot_log = read_console(2)
    console.sendall(b"i")
    selftest_log = read_console(2)
    combined = boot_log + selftest_log
    if b"ch0: rdy=1" not in combined or b"ch1: rdy=1" not in combined:
        raise RuntimeError("TDC self-test did not report rdy=1 on both channels")
    print("TDC_SELFTEST_PASS")

    if os.environ.get("TDC_MODE", "selftest").lower() == "keys":
        delay = float(os.environ.get("TDC_KEY_DELAY", "0"))
        if delay > 0:
            print("KEY_ACQUISITION_ARMED: starts in %.0f seconds." % delay, flush=True)
            time.sleep(delay)
        print("Press KEY1 / KEY2 repeatedly during the next 5 seconds.", flush=True)
        console.sendall(b"r")
        print("KEY_ACQUISITION_ACTIVE", flush=True)
        read_console(8)
        print("KEY_ACQUISITION_DONE")
finally:
    try:
        console.close()
    finally:
        try:
            a9.jtagterminal("--stop")
        except Exception as exc:
            print("JTAG_TERMINAL_STOP_NOTE:", exc)

xsdb.dispose()
print("TDC_RUN_DONE")
