#!/bin/zsh
set -eu
cd "${0:A:h}/.."
umask 077
mkdir -p .cache
/usr/bin/swiftc -module-cache-path "$PWD/.cache/swift" macos/vision.swift -o .cache/vision-ocr
echo "已启用 macOS 本机 OCR。"
