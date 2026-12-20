#!/bin/bash
set -euo pipefail
curl -fsSL --retry 3 --max-time 120 -o publisher.tar.gz \
  https://github.com/modelcontextprotocol/registry/releases/download/v1.8.41/mcp-publisher_linux_amd64.tar.gz
echo '19c312e8ca959461cdcd66dd64439a0cbfba0ba0ad546faf9ab2b69d66955821  publisher.tar.gz' | sha256sum --check
tar -xzf publisher.tar.gz mcp-publisher
