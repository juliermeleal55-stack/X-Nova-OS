#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Safely remove one path from a staged Android partition without following symlinks.
DELETE_FROM_WORK_DIR()
{
    local partition="$1"
    local relative="$2"
    case "$partition" in
        odm|product|system|system_ext|vendor|prism|optics) ;;
        *) printf 'DELETE_FROM_WORK_DIR: invalid partition\n' >&2; return 1 ;;
    esac
    if [[ -z "$WORK_DIR" || ! -d "$WORK_DIR" || -L "$WORK_DIR" ]]; then
        printf 'DELETE_FROM_WORK_DIR: missing/unsafe work directory\n' >&2
        return 1
    fi
    if [[ ! "$relative" =~ ^[A-Za-z0-9_.+@/-]+$ ]]; then
        printf 'DELETE_FROM_WORK_DIR: unsafe relative path\n' >&2
        return 1
    fi
    case "$relative" in
        /*|*//*|*/|.|./*|*/./*|*/.|..|../*|*/../*|*/..)
            printf 'DELETE_FROM_WORK_DIR: unsafe relative path\n' >&2
            return 1
            ;;
    esac
    local root="$WORK_DIR/$partition"
    if [[ ! -e "$root" && ! -L "$root" ]]; then
        return 0
    fi
    if [[ -L "$root" || ! -d "$root" ]]; then
        printf 'DELETE_FROM_WORK_DIR: partition root is not a real directory\n' >&2
        return 1
    fi
    local -a components=()
    IFS=/ read -r -a components <<< "$relative"
    local parent="$root"
    local index
    for ((index = 0; index < ${#components[@]} - 1; index++)); do
        parent+="/${components[index]}"
        if [[ -L "$parent" ]]; then
            printf 'DELETE_FROM_WORK_DIR: refusing to traverse a symlink\n' >&2
            return 1
        fi
    done
    local target="$root/$relative"
    if [[ -e "$target" || -L "$target" ]]; then
        rm -rf -- "$target"
        return $?
    fi
    return 0
}
