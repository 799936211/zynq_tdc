# ==============================================================================
# 打开现有 TDCsystem 工程并导出硬件平台 (xsa)，供 Vitis 使用
#   vivado -mode batch -source export_xsa.tcl
# 工程为 2025.2 创建，在 2026.1 中打开时按需升级 IP；bit 已存在，不重新编译。
# ==============================================================================

set out_dir [file dirname [file normalize [info script]]]
set default_proj [file join [file dirname $out_dir] TDCsystem TDCsystem.xpr]
if {$argc >= 1} {
   set proj_path [file normalize [lindex $argv 0]]
} else {
   set proj_path $default_proj
}
if {![file exists $proj_path]} {
   error "TDCsystem.xpr not found: $proj_path (pass its path via -tclargs)"
}

open_project $proj_path

# 版本升级（若 IP 已是最新则跳过）
set ips [get_ips]
if {[llength $ips] > 0} {
   set need [get_ips -filter {IS_LOCKED == 1}]
   if {[llength $need] > 0} {
      puts "Upgrading locked IPs: $need"
      upgrade_ip $need
   }
}

# 生成 BD 输出产品
set bd [get_files -quiet *.bd]
if {[llength $bd] > 0} {
   generate_target all $bd
}

export_ip_user_files -of_objects $bd -no_script -sync -force -quiet

write_hw_platform -fixed -include_bit -force [file join $out_dir TDCsystem.xsa]
puts "XSA_RESULT: [file join $out_dir TDCsystem.xsa]"
exit 0
