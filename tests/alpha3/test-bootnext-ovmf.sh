#!/usr/bin/env bash
set -euo pipefail
# Run only against generated disks and a new private OVMF variable store.
test_root=$(cd "$(dirname "$0")/../.." && pwd)
proof=$(mktemp -d)
trap 'rm -rf -- "$proof"' EXIT
export MTOOLS_SKIP_CHECK=1
PATH="$PATH:/usr/sbin"
fixture_guid=3b241101-e2bb-4255-8caf-4136c566a962
pin=
if [[ ${NZ_TEST_PINNED:-0} == 1 ]]; then pin=$fixture_guid; fi
if [[ -n ${NACHTZAAL_QEMU_ROOT:-} ]]; then
    a=$NACHTZAAL_QEMU_ROOT
    l="$a/usr/lib/x86_64-linux-gnu"
    qemu=("$l/ld-linux-x86-64.so.2" --library-path "$l" "$a/usr/bin/qemu-system-x86_64")
    fw="$a/usr/share/OVMF"
    export QEMU_MODULE_DIR="$l/qemu"
    qemu_args=(-L "$a/usr/share/qemu" -L "$a/usr/share/seabios")
else
    qemu=(qemu-system-x86_64)
    fw=/usr/share/OVMF
    qemu_args=()
fi
NACHTZAAL_WINDOWS_ESP_GUID=$pin bash "$test_root/build/alpha3/uefi/build-winboot.sh" "$proof/nz-winboot.efi"
cp "$test_root/build/alpha3/uefi/uefi.h" "$proof/"
cd "$proof"
objcopy -I binary -O elf64-x86-64 -B i386:x86-64 nz-winboot.efi embed.o
cat > fixture.c <<'EOF'
#include "uefi.h"
#include <stdbool.h>
static void emit(const char *s) {
    for (;*s;s++) __asm__ volatile ("outb %0,%1"::"a"(*s),"dN"((uint16_t)0x402));
}
static Status stop(const char *s, uint8_t v) {
    emit(s);
    __asm__ volatile ("outb %0,%1"::"a"(v),"dN"((uint16_t)0xf4));
    return ERROR(7);
}
static struct System * volatile anchor=(void *)&anchor;
#ifdef TARGET
Status EFI efi_main(Handle image, struct System *s) {
    (void)image; anchor=s;
    uint16_t current=0, pending=0, order[256];
    size_t sz=2;
    if (s->rt->get(W("BootCurrent"),globals,NULL,&sz,&current) || current!=0xcafe)
        return stop("FAIL wrong BootCurrent\n",0x11);
    sz=2;
    if (s->rt->get(W("BootNext"),globals,NULL,&sz,&pending)!=NOT_FOUND)
        return stop("FAIL BootNext not consumed\n",0x11);
    sz=sizeof(order);
    if (s->rt->get(W("BootOrder"),globals,NULL,&sz,order) || sz<4 || order[sz/2-1]!=0xcafe || order[0]==0xcafe)
        return stop("FAIL BootOrder changed\n",0x11);
    return stop("PASS firmware restarted to Windows fixture; BootNext consumed and normal boot remains first\n",0x10);
}
#else
extern const uint8_t _binary_nz_winboot_efi_start[],_binary_nz_winboot_efi_end[];
struct Services {
    Header header; void *pre[22];
    Status (EFI *load)(bool,Handle,void *,const void *,size_t,Handle *);
    Status (EFI *start)(Handle,size_t *,Ch **);
};
static const uint8_t hd[]={
    4,1,42,0, 1,0,0,0, 0,8,0,0,0,0,0,0, 0,224,1,0,0,0,0,0,
    0x01,0x11,0x24,0x3b,0xbb,0xe2,0x55,0x42,0x8c,0xaf,0x41,0x36,0xc5,0x66,0xa9,0x62,2,2
};
static const char name[]="\\EFI\\Microsoft\\Boot\\bootmgfw.efi";
Status EFI efi_main(Handle image, struct System *s) {
    anchor=s;
    emit("SETUP media fixture\n");
    struct Services *b=s->bs;
    uint8_t raw[256]={0};
    uint16_t order[256];
    size_t sz=sizeof(order);
    if (s->rt->get(W("BootOrder"),globals,NULL,&sz,order) || !sz || sz%2 || sz>=sizeof(order))
        return stop("FAIL no BootOrder\n",0x11);
    order[sz/2]=0xcafe;
    raw[0]=1;
    unsigned len=sizeof(hd)+4+2*sizeof(name)+4;
    raw[4]=(uint8_t)len;
    raw[6]='W';
    unsigned p=10;
    for (unsigned i=0;i<sizeof(hd);i++) raw[p++]=hd[i];
    raw[p++]=4; raw[p++]=4; raw[p++]=4+2*sizeof(name); raw[p++]=0;
    for (unsigned i=0;i<sizeof(name);i++) {raw[p++]=name[i]; raw[p++]=0;}
    raw[p++]=0x7f; raw[p++]=0xff; raw[p++]=4; raw[p++]=0;
    if (s->rt->set(W("BootCAFE"),globals,ATTR_NV_BS_RT,p,raw) ||
        s->rt->set(W("BootOrder"),globals,ATTR_NV_BS_RT,sz+2,order))
        return stop("FAIL test setup variables\n",0x11);
    Handle child=0;
    if (b->load(false,image,NULL,_binary_nz_winboot_efi_start,
                (size_t)(_binary_nz_winboot_efi_end-_binary_nz_winboot_efi_start),&child))
        return stop("FAIL cannot load helper\n",0x11);
    emit("RUN helper\n");
    if (b->start(child,NULL,NULL)) return stop("FAIL helper returned error\n",0x11);
    return stop("FAIL helper returned without reset\n",0x11);
}
#endif
EOF
for mode in SETUP TARGET; do
    gcc -D"$mode" -Wall -Wextra -Werror -Os -ffreestanding -fshort-wchar -fno-stack-protector \
      -fno-asynchronous-unwind-tables -fno-unwind-tables -fno-ident -mno-red-zone -fpie \
      -c fixture.c -o "$mode.o"
    extra=(); if [[ $mode == SETUP ]]; then extra=(embed.o); fi
    ld -mi386pep --subsystem 10 --entry efi_main --image-base 0x100000 \
       --no-insert-timestamp -o "$mode.efi" "$mode.o" "${extra[@]}"
done
truncate -s 64M fixture.img
sgdisk -n 1:2048:+60M -t 1:ef00 -u 1:"$fixture_guid" fixture.img >/dev/null
sgdisk -i 1 fixture.img
truncate -s 60M fixture.fat
mkfs.vfat -F 32 fixture.fat >/dev/null
mmd -i fixture.fat ::/EFI ::/EFI/BOOT ::/EFI/Microsoft ::/EFI/Microsoft/Boot
mcopy -i fixture.fat SETUP.efi ::/EFI/BOOT/BOOTX64.EFI
mcopy -i fixture.fat TARGET.efi ::/EFI/Microsoft/Boot/bootmgfw.efi
dd if=fixture.fat of=fixture.img bs=1M seek=1 conv=notrunc status=none
cp "${OVMF_VARS_TEMPLATE:-$fw/OVMF_VARS_4M.fd}" vars.fd
rc=0
timeout 50 "${qemu[@]}" -machine q35 \
 -accel tcg -m 256 -display none -monitor none -serial none -nic none \
 -device isa-debug-exit,iobase=0xf4,iosize=0x04 -debugcon file:result.log -global isa-debugcon.iobase=0x402 \
 "${qemu_args[@]}" \
 -drive if=pflash,format=raw,unit=0,readonly=on,file="${OVMF_CODE:-$fw/OVMF_CODE_4M.fd}" \
 -drive if=pflash,format=raw,unit=1,file=vars.fd \
 -drive file=fixture.img,format=raw >qemu.log 2>&1 || rc=$?
cat result.log qemu.log
test "$rc" = 33
grep -Fq 'PASS firmware restarted to Windows fixture' result.log


