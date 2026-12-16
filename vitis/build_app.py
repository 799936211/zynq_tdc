"""Vitis 2026.1 Python flow: create platform + standalone TDC app, then build."""
import atexit
import os
import shutil
import vitis

atexit.register(vitis.dispose)

here = os.path.dirname(os.path.abspath(__file__))
# 使用短目录名；在 Windows 上还应通过 subst 短盘符运行本脚本，
# 避免 Vitis/CMake 的临时对象路径超过 250 字符。
ws = os.path.join(here, "ws")
xsa = os.path.join(here, "TDCsystem.xsa")
src_c = os.path.join(here, "tdc_app", "src", "tdc_app.c")

assert os.path.exists(xsa), "TDCsystem.xsa missing, run export_xsa.tcl first"

client = vitis.create_client()
client.set_workspace(ws)

pf_path = os.path.join(ws, "tdc_pf")
if os.path.isdir(pf_path):
    print("PLATFORM_REUSED:", pf_path)
else:
    pf = client.create_platform_component(
        name="tdc_pf", hw_design=xsa, os="standalone", cpu="ps7_cortexa9_0")
    print("PLATFORM:", pf)

pf = client.get_component(name="tdc_pf")
print("PLATFORM_BUILD_START")
pf_status = pf.build()
print("PLATFORM_BUILD_DONE:", pf_status)

platform_xpfm = os.path.join(pf_path, "export", "tdc_pf", "tdc_pf.xpfm")
app_dir = os.path.join(ws, "tdc_app")
if os.path.isdir(app_dir):
    app = client.get_component(name="tdc_app")
    print("APP_REUSED:", app_dir)
else:
    app = client.create_app_component(
        name="tdc_app", platform=platform_xpfm,
        domain="standalone_ps7_cortexa9_0", template="empty_application")
print("APP:", app)
print("APP_METHODS:", [m for m in dir(app) if not m.startswith("_")])

# 用我们的驱动替换模板源文件
for root, dirs, files in os.walk(app_dir):
    for f in files:
        if f.endswith((".c", ".h")):
            print("TEMPLATE_SRC:", os.path.join(root, f))
for sub in ("Sources", "src"):
    dst_dir = os.path.join(app_dir, sub)
    if os.path.isdir(dst_dir):
        shutil.copyfile(src_c, os.path.join(dst_dir, "tdc_app.c"))
        # 删除模板自动生成的空 main
        for f in ("main.c", "helloworld.c"):
            p = os.path.join(dst_dir, f)
            if os.path.exists(p):
                os.remove(p)
        print("SOURCE_INSTALLED:", dst_dir)

print("BUILD_START")
app_status = app.build()
print("BUILD_DONE:", app_status)
elfs = []
for root, dirs, files in os.walk(app_dir):
    for f in files:
        if f.endswith(".elf"):
            elf = os.path.join(root, f)
            elfs.append(elf)
            print("APP_ELF:", elf)
if not elfs:
    raise RuntimeError("Vitis build finished without producing an ELF")

vitis.dispose()
