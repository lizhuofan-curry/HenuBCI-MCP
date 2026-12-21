"""Map query parameters to CLI arguments. Validation stays in the shared dispatch."""
import argparse
import inspect
import json


def query_options(parser, fn):
    for name, param in list(inspect.signature(fn).parameters.items())[1:]:
        required = param.default is inspect.Parameter.empty
        option = "--" + name.replace("_", "-")
        if name in ("member_ids", "task_ids"):
            parser.add_argument("--members" if name == "member_ids" else "--tasks",
                                dest=name, required=required, type=int, nargs="+")
        elif name in ("confirm", "confirm_save"):
            parser.add_argument(option, required=True, action="store_true", help="本人明确授权此项本机操作")
        elif name == "basis":
            parser.add_argument(option, choices=["net", param.default], default="net",
                                help="net 按完整节次扣除课间，另可显式选择旧口径")
        elif name in ("left", "right"):
            parser.add_argument(option, required=True, type=json.loads, help="附件 JSON，含 task_id 和 file_id")
        elif name == "advance":
            parser.add_argument(option, action="store_true", help="明确要求后才推进本机基线")
        elif isinstance(param.default, bool):
            parser.add_argument(option, action=argparse.BooleanOptionalAction, default=param.default)
        else:
            number = (name.endswith("_id") and name != "file_id") or name in {
                "limit", "page", "text_offset", "minimum_minutes", "days", "before",
                "offset", "minutes", "max_pages",
            } or isinstance(param.default, int)
            opts = {"type": int if number else str}
            if not required:
                opts["default"] = param.default
            parser.add_argument(name if required else option, **opts)
