"""The transient uvx environment never shares a personal control centre."""
import argparse


def main():
    parser = argparse.ArgumentParser(description="HenuBCI MCP · 仅本机模拟数据 · stdio")
    parser.add_argument("--demo", action="store_true", required=True, help="以模拟数据启动")
    parser.parse_args()
    from server import make_server
    make_server(demo=True).run(transport="stdio")
