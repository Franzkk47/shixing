"""Local bootstrap. No diagnostics on stdout when serving MCP."""
import argparse
from pathlib import Path
import secrets
import shutil
import socket
import sys
import webbrowser

from shixing.application.project import Project, Problem
from .local import bind,client_config


def choose():
    import tkinter as tk
    from tkinter import messagebox,filedialog
    root=tk.Tk()
    root.withdraw()
    try:
        new=messagebox.askyesnocancel("拾星 · 审片灯箱","新建项目吗？\n\n是　选择 ARW 文件夹和独立工作位置\n否　打开已有项目 JSON",parent=root)
        if new is None:
            return
        if not new:
            return filedialog.askopenfilename(title="打开拾星项目（不要选 .mcp.json）",filetypes=[("项目","*.json")])
        source=filedialog.askdirectory(title="选择 ARW 素材文件夹")
        if not source:
            return
        path=filedialog.asksaveasfilename(title="在原片目录之外保存新项目，工作目录将放在旁边",
            defaultextension=".json",filetypes=[("项目","*.json")])
        if path:
            cfg=Path(path)
            return bind(cfg,source,cfg.with_suffix(".work"))["config"]
    finally:
        root.destroy()


def serve_lightbox(service,no_browser):
    import uvicorn
    from .lightbox import make_app
    with socket.socket() as sock:
        sock.bind(("127.0.0.1",0))
        authority="127.0.0.1:"+str(sock.getsockname()[1])
        token=secrets.token_urlsafe(32)
        url="http://"+authority+"/#"+token
        app=make_app(service,authority,token)
        class Server(uvicorn.Server):
            async def startup(self,sockets=None):
                await super().startup(sockets=sockets)
                if not self.should_exit:
                    print("灯箱地址（仅本机，请勿分享）",url,flush=True)
                    if not no_browser:
                        webbrowser.open(url)
        Server(uvicorn.Config(app,access_log=False,log_level="warning",ws="none")).run(sockets=[sock])


def main():
    p=argparse.ArgumentParser(description="拾星 · 本机灯箱与 MCP 接入")
    p.add_argument("config",nargs="?")
    p.add_argument("action",choices=("lightbox","serve","config","init"),default="lightbox",nargs="?")
    p.add_argument("source",nargs="?")
    p.add_argument("--work")
    p.add_argument("--no-browser",action="store_true")
    a=p.parse_args()
    config=a.config or choose()
    if not config:
        return
    if a.action=="init":
        if not a.source or not a.work:
            p.error("CONFIG init SOURCE --work WORK")
        print(bind(config,a.source,a.work)["client"])
        from shixing.application.space import describe,project_estimate
        print(describe(project_estimate(Project(config)),shutil.disk_usage(a.work).free))
        return
    project=Project(config)
    if a.action!="serve":
        print("MCP 配置",client_config(config),flush=True)
    if a.action=="config":
        return
    from shixing.application.service import Service
    service=Service(project)
    if a.action=="serve":
        from .mcp_stdio import main as serve
        return serve(service,session_ids=project.ids)
    serve_lightbox(service,a.no_browser)


if __name__=="__main__":
    try:
        main()
    except (OSError,Problem,ValueError,KeyError) as exc:
        print("启动失败，请检查项目和素材目录。",exc,file=sys.stderr)
        raise SystemExit(1)
