"""Interactive single-account bridge. Run separately, never as a model tool."""
import getpass
import warnings
import json
import os
import re
from pathlib import Path
import socketserver
import stat
import sys
import httpx
from service import Queries, Problem, dispatch

SOCK = ".personal.sock"

def trusted_origin(value):
    """Only accept a bare HTTPS origin from the local operator."""
    value = value.strip().rstrip("/")
    if not re.fullmatch(r"https://[a-zA-Z0-9.-]+(?::[0-9]{1,5})?", value):
        raise Problem("请输入可信的 HTTPS 服务地址，不含路径、账号或查询参数。")
    return value

def login(client, username, password):
    r=client.post("/api/auth/sign-in/username",json={"username":username,"password":password,"rememberMe":False})
    if r.status_code == 429:
        raise Problem("登录尝试过于频繁，请稍后重试。")
    if r.status_code!=200 or not client.cookies:
        raise Problem("登录失败，请检查账号、密码或服务状态。")
    data=client.get("/api/students").raise_for_status().json()["data"]
    members=[m for m in data if (m.get("studentNo") or "").casefold()==username.casefold()]
    if len(members)!=1 or int(members[0]["id"])<=0:
        raise Problem("无法确认本人身份。")
    member=members[0]
    queries=Queries(client,member["id"],member.get("name"),root=Path(__file__).resolve().parent/"private")
    # The all scope is restricted to the owner on the backend.
    queries.list_work_records()
    return queries

class Handler(socketserver.StreamRequestHandler):
    def handle(self):
        self.connection.settimeout(20)
        req=json.loads(self.rfile.readline(8192))
        result=dispatch(self.server.queries,req["name"],req["args"])
        self.wfile.write(json.dumps(result,ensure_ascii=False).encode()+b"\n")

class Local(socketserver.UnixStreamServer):
    def clean_previews(self, logout=False):
        queries = getattr(self, "queries", None)
        if queries and queries.files:
            try:
                queries.files.cleanup(logout=logout)
            except (OSError, Problem):
                print("临时预览清理失败，请检查 private/previews 目录。", file=sys.stderr)

    def service_actions(self):
        self.clean_previews()

    def server_close(self):
        self.clean_previews(logout=True)
        super().server_close()

    def handle_error(self,request,client_address):
        print("本地请求未完成。",file=sys.stderr)

def main():
    os.chdir(Path(__file__).resolve().parent)
    os.umask(0o077)
    warnings.simplefilter('error', getpass.GetPassWarning)
    if not sys.stdin.isatty() or not sys.stdout.isatty():
        raise Problem("请在交互式终端中运行。")
    if stat.S_IMODE(os.stat(".").st_mode)&0o077:
        raise Problem("请将本项目目录权限设为 700。")
    origin = trusted_origin(os.environ.get("HENUBCI_ORIGIN") or input("可信的 HenuBCI 服务地址（https://域名）："))
    print("仅限本人。即将连接 "+origin+"。查询结果会提供给连接本机的 AI 客户端。")
    print("仅在信任本机同一系统账户下的程序、且数据允许提供给所选模型时继续。")
    if input("输入 YES 同意登录，其他输入退出：").strip()!="YES":
        return
    with Local(SOCK,Handler) as server:
        try:
            with httpx.Client(base_url=origin,headers={"Origin":origin},timeout=10,
                              follow_redirects=False,trust_env=False) as client:
                try:
                    username=input("本人学号：").strip()
                    if not username or not username.isalnum():
                        raise Problem("学号格式不正确。")
                    server.queries=login(client,username,getpass.getpass("HenuBCI 密码（不回显）："))
                    server.clean_previews(logout=True)
                    print("本人身份已核验，保持此窗口开启。按 Ctrl+C 关闭并退出本次登录。")
                    server.serve_forever()
                finally:
                    if client.cookies:
                        try:
                            client.post("/api/auth/sign-out",json={}).raise_for_status()
                        except httpx.HTTPError:
                            print("本机连接已关闭，未确认服务端退出。")
                        client.cookies.clear()
        finally:
            Path(SOCK).unlink(missing_ok=True)

if __name__=="__main__":
    try:
        main()
    except (KeyboardInterrupt,EOFError):
        print("已关闭。")
    except Problem as e:
        sys.exit(str(e))
    except OSError:
        sys.exit("无法启动本机连接，请检查是否已有窗口运行，或查看 README。")
    except Exception:
        sys.exit("连接失败，请检查服务及网络。未输出个人信息。")
