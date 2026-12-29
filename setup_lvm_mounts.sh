#!/usr/bin/env bash
set -Eeuo pipefail
export LC_ALL=C

usage() {
    cat <<'EOF'
银河麒麟高级服务器 V10：单机六块空白 SSD 初始化（lvm2、xfsprogs、util-linux）
用法：bash setup_lvm_mounts.sh --devices /dev/sdb,/dev/sdc,/dev/sdd,/dev/sde,/dev/sdf,/dev/sdg [--apply]
按参数顺序指定六块独立整盘，可使用 /dev/disk/by-id/ 或 NVMe 设备。
SSD1～4 各分两个 LV，挂载 /rs1～/rs8；SSD5～6 各分三个，挂载 /rs9～/rs14。
默认仅预检。--apply 将写入 LVM、创建 XFS 并更新 /etc/fstab，不能恢复原盘数据。
仅用于全新数据盘，禁止与 format.yml 的整盘格式化步骤同时使用。
EOF
}

fail() { echo "错误：$*" >&2; exit 1; }
apply=false
list=''
while (( $# )); do
    case "$1" in
        --devices)
            [[ $# -ge 2 && -z $list ]] || fail '只接受一组 --devices 参数'
            list=$2
            shift 2 ;;
        --apply) apply=true; shift ;;
        -h|--help) usage; exit 0 ;;
        *) fail "未知参数：$1" ;;
    esac
done
[[ $list != *, && $list != *[[:space:]]* ]] || fail '设备列表格式错误'
IFS=, read -r -a devices <<< "$list"
[[ ${#devices[@]} -eq 6 ]] || fail '必须按顺序指定六块 SSD'
[[ $EUID -eq 0 ]] || fail '请以 root 执行预检或初始化'
for cmd in lsblk wipefs blkid findmnt mount flock readlink awk find mktemp cp cmp mv mkdir \
           pvs vgs pvcreate vgcreate lvcreate mkfs.xfs; do
    command -v "$cmd" >/dev/null || fail "缺少命令：$cmd，请检查 lvm2、xfsprogs、util-linux 和基础工具"
done
fstab=/etc/fstab
[[ -f $fstab && ! -L $fstab && -r $fstab && -w $fstab ]] || fail '需要可读写的普通 /etc/fstab 文件'
exec 9<"$fstab"
flock -n 9 || fail '另一个初始化任务正在执行'

check_disk() {
    local dev=$1 tree signatures mounted
    [[ -b $dev ]] || fail "不是块设备：$dev"
    tree=$(lsblk -nr -o TYPE,ROTA,RO "$dev") || fail "无法读取 $dev"
    [[ $tree == 'disk 0 0' ]] || fail "$dev 不是独立可写 SSD 整盘，或有分区、映射设备：$tree"
    mounted=$(lsblk -nr -o MOUNTPOINT "$dev") || fail "无法检查挂载：$dev"
    [[ -z $mounted ]] || fail "$dev 已挂载或被用作交换空间"
    signatures=$(wipefs -n "$dev") || fail "无法探测签名：$dev"
    [[ -z $signatures ]] || fail "$dev 存在文件系统、分区表或其他存储签名"
}

pvs_list=$(pvs --noheadings -o pv_name | awk '{print $1}')
vgs_list=$(vgs --noheadings -o vg_name | awk '{print $1}')
mounts=$(findmnt -rn -o TARGET)
entries=$(awk '!/^[[:space:]]*#/ && NF>=2 {print $1; print $2}' "$fstab")
contains() { [[ $'\n'$1$'\n' == *$'\n'"$2"$'\n'* ]]; }
counts=(2 2 2 2 3 3)
seen=' '
number=0
for i in "${!devices[@]}"; do
    dev=$(readlink -e "${devices[i]}") || fail "设备不存在：${devices[i]}"
    [[ $dev == /dev/* ]] || fail "设备路径不正确：$dev"
    check_disk "$dev"
    id=$(lsblk -dnr -o MAJ:MIN "$dev")
    [[ -n $id && $seen != *" $id "* ]] || fail "设备重复或标识缺失：$dev"
    seen+="$id "
    devices[i]=$dev
    ids[i]=$id
    vg=vg_rs$((i+1))
    if contains "$pvs_list" "$dev" || contains "$vgs_list" "$vg"; then
        fail "$dev 已是 PV 或 $vg 已存在"
    fi
    printf '%s -> %s -> /rs%d 至 /rs%d\n' "$dev" "$vg" "$((number+1))" "$((number+counts[i]))"
    for ((j=0; j<counts[i]; j++)); do
        number=$((number+1))
        target=/rs$number
        if contains "$mounts" "$target" || contains "$entries" "$target" || contains "$entries" "$dev"; then
            fail "$dev 或 $target 与挂载配置冲突"
        fi
        [[ ! -L $target ]] || fail "$target 是符号链接"
        if [[ -e $target ]]; then
            [[ -d $target ]] || fail "$target 不是目录"
            files=$(find "$target" -mindepth 1 -maxdepth 1 -print -quit)
            [[ -z $files ]] || fail "$target 非空"
        fi
    done
done
$apply || { echo '预检通过，未写盘。请核对盘序和序列号后再使用 --apply。'; exit 0; }

backup=$(mktemp /etc/fstab.kodoe.XXXXXXXX)
cp -a "$fstab" "$backup"
echo "挂载配置备份：$backup（不包含磁盘数据）"
staged=$(mktemp /etc/.fstab.kodoe.XXXXXXXX)
trap 'rm -f -- "$staged"' EXIT
trap 'echo "初始化中断，请检查 pvs、vgs、lvs 和 findmnt；已创建的卷和挂载不会自动删除。" >&2' ERR
cp -a "$backup" "$staged"
printf '\n' >> "$staged"
number=0
for i in "${!devices[@]}"; do
    dev=${devices[i]}
    vg=vg_rs$((i+1))
    check_disk "$dev"
    [[ $(lsblk -dnr -o MAJ:MIN "$dev") == "${ids[i]}" ]] || fail "设备标识已变化：$dev"
    pvcreate "$dev"
    vgcreate "$vg" "$dev"
    free=$(vgs --noheadings -o vg_free_count "$vg" | awk '{print $1}')
    [[ $free =~ ^[0-9]+$ && $free -ge ${counts[i]} ]] || fail "$vg 可用物理区段不足"
    for ((left=counts[i]; left>0; left--)); do
        number=$((number+1))
        lv=lv_rs$number
        path=/dev/$vg/$lv
        target=/rs$number
        size=$((free / left))
        free=$((free - size))
        lvcreate -l "$size" -n "$lv" "$vg"
        mkfs.xfs "$path"
        uuid=$(blkid -p -s UUID -o value "$path")
        [[ -n $uuid ]] || fail "无法读取 $path 的 UUID"
        mkdir -p -m 0755 "$target"
        mount -t xfs -o defaults,noatime "$path" "$target"
        actual=$(findmnt -rn -o TARGET,FSTYPE,MAJ:MIN -T "$target")
        [[ $actual == "$target xfs $(lsblk -dnr -o MAJ:MIN "$path")" ]] || fail "$target 挂载校验失败"
        printf 'UUID=%s %s xfs defaults,noatime 0 0\n' "$uuid" "$target" >> "$staged"
        echo "$path -> $target"
    done
done
cmp -s "$backup" "$fstab" || fail 'fstab 已被其他程序修改，未覆盖，请人工核对已挂载的卷'
mv -f "$staged" "$fstab"
if [[ -d /run/systemd/system ]]; then
    systemctl daemon-reload || echo '请手动执行 systemctl daemon-reload' >&2
fi
echo '已挂载 14 个 XFS 文件系统并按 UUID 更新 /etc/fstab。'
