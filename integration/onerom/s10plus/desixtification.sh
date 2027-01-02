# SPDX-License-Identifier: GPL-3.0-or-later
# S10+ only. The original module replaced the Android 17 runtime (linker, bionic, ICU,
# tzdata) with the S23 FE one, which broke linkerconfig at boot. The S10+ 32-bit
# services get their own libraries from the product_abilist module instead.
LOG "- S10+: keeping the donor Android runtime, setting 64-bit-only properties"
SET_PROP "vendor" "ro.vendor.product.cpu.abilist" "arm64-v8a"
SET_PROP "vendor" "ro.vendor.product.cpu.abilist32" ""
SET_PROP "vendor" "ro.vendor.product.cpu.abilist64" "arm64-v8a"
SET_PROP "vendor" "ro.zygote" "zygote64"
SET_PROP "vendor" "dalvik.vm.dex2oat64.enabled" "true"
