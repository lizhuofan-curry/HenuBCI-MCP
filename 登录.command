#!/bin/zsh
cd "${0:A:h}" || exit 1
exec ./控制中心.command --login
