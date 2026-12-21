"""Render a task timeline from stdin. No service, credentials or external I/O."""
import json
import sys

EVENTS = {"published": "发布", "reopened": "重新开启", "roundEnded": "轮次结束",
          "submitted": "提交", "reviewed": "验收"}
DECISIONS = {"approved": "通过", "returned": "退回"}


def number(value):
    if type(value) is not int or value <= 0:
        raise ValueError
    return value


def render(data):
    # Export identifiers and controlled labels only. Never interpolate user text.
    source = "模拟数据" if data.get("source") == "模拟数据" else "用户提供的数据，未联网核验"
    lines = [f"# 任务 #{number(data['taskId'])} · 组会纪要草稿", "", source, ""]
    if data.get("historyComplete") is True and data.get("nextBefore") is None:
        lines.append("当前查询范围的历史已读完，仅列有时间记录的事件。")
    else:
        lines.append("仅覆盖本批结果，历史尚未核实完整，请检查 nextBefore。")
    lines += ["", "| 轮次 | 事件 | 成果版本 | 证据编号 |", "| --- | --- | --- | --- |"]
    for item in data["events"]:
        kind = item["event"]
        label = EVENTS[kind]
        if kind == "reviewed":
            label += " · " + DECISIONS[item["status"]]
        submission = kind in ("submitted", "reviewed")
        evidence = ("成果 #" + str(number(item["submissionId"])) if submission
                    else "轮次 #" + str(number(item["roundId"])))
        version = str(number(item["version"])) if submission else "—"
        lines.append(f"| {number(item['roundNumber'])} | {label} | {version} | {evidence} |")
    if not data["events"]:
        lines.append("\n本批没有可列出的事件。")
    return "\n".join(lines)


if __name__ == "__main__":
    try:
        print(render(json.load(sys.stdin)))
    except (AttributeError, KeyError, TypeError, ValueError):
        sys.exit("输入格式异常，请传入 timeline --json 的完整输出。")
