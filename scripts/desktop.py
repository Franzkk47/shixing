"""Small Windows launcher. All image operations use the same seven tools as MCP."""
import asyncio
import json
import os
from pathlib import Path
from queue import Queue, Empty
from threading import Thread, Event
from uuid import uuid4
import tkinter as tk
from tkinter import ttk, filedialog, messagebox
from shixing.application.project import Project, Problem
from shixing.application.service import Service
from shixing.application.masks import register
from shixing.adapters.local import bind, history
from shixing.adapters.mcp_stdio import dispatch


class Window:
    def __init__(self,root):
        self.root=root
        root.title("拾星 4.0   /   自然星野")
        root.geometry("840x545")
        root.minsize(720,500)
        root.configure(bg="#101923")
        self.service=None
        self.busy=False
        self.events=Queue()
        self.stop=Event()
        self.info=tk.StringVar(value="新建项目只绑定文件夹。点击扫描后，在浏览器查看构图和异常。")
        self.project=tk.StringVar(value="请选用一个独立的项目工作目录")
        self.mode=tk.StringVar(value="自动识别地景")
        def row():
            f=tk.Frame(root,bg="#101923")
            f.pack(fill="x",padx=25,pady=6)
            return f
        def button(parent,text,fn):
            ttk.Button(parent,text=text,command=fn).pack(side="left",padx=(0,8),ipady=3)
        def label(parent,text):
            tk.Label(parent,text=text,bg="#101923",fg="#acd3e7",font=("Microsoft YaHei UI",11,"bold")).pack(side="left",padx=(0,12))
        bar=row()
        label(bar,"拾星   /   04")
        button(bar,"新建项目",self.create)
        button(bar,"打开配置",self.load)
        button(bar,"项目文件",lambda:self.open_path(self.config.parent) if self.service else None)
        button(bar,"只扫描",lambda:self.submit("scan"))
        tk.Label(row(),textvariable=self.project,fg="#a1b5c6",bg="#101923").pack(side="left")
        bar=row()
        label(bar,"01   构图")
        button(bar,"选片页",lambda:self.show(self.scan_ref) if self.service else None)
        ttk.Combobox(bar,state="readonly",width=20,textvariable=self.mode,
                     values=("自动识别地景","已确认全天空","导入黑白 PNG")).pack(side="left",padx=8)
        button(bar,"选中组生成自然版",self.make)
        self.groups=self.box(row(),4)
        bar=row()
        label(bar,"02   版本")
        button(bar,"打开复核",self.review)
        button(bar,"天空偏暖",lambda:self.edit("sky_coolness",-.1))
        button(bar,"压暗天空",lambda:self.edit("sky_darkness",.1))
        button(bar,"收弱星光",lambda:self.edit("star_prominence",-.1))
        button(bar,"撤销",lambda:self.move("undo"))
        button(bar,"重做",lambda:self.move("redo"))
        self.versions=self.box(row(),4)
        bar=row()
        button(bar,"比较两个版本",lambda:self.action("compare",2))
        button(bar,"导出选中版 JPG + TIFF + 配方",lambda:self.action("export",1))
        button(bar,"取消当前任务",self.stop.set)
        tk.Label(row(),textvariable=self.info,wraplength=770,justify="left",bg="#101923",fg="#ffdc9e").pack(anchor="w")
        root.protocol("WM_DELETE_WINDOW",self.close)
        root.after(150,self.drain)

    def box(self,parent,n):
        b=tk.Listbox(parent,bg="#1b2938",fg="#e1edf5",selectbackground="#24567a",font=("Microsoft YaHei UI",10),
                     height=n,selectmode="extended",exportselection=False,borderwidth=0,highlightthickness=0)
        scroll=ttk.Scrollbar(parent,command=b.yview)
        scroll.pack(side="right",fill="y")
        b.configure(yscrollcommand=scroll.set)
        b.pack(fill="x",expand=True)
        return b

    def create(self):
        if self.busy:return
        source=filedialog.askdirectory(title="选择 ARW 所在目录")
        if not source:return
        dest=filedialog.askdirectory(title="选择素材以外的项目存放目录")
        if not dest:return
        home=Path(dest)/("StarFlow-"+uuid4().hex[:8])
        try:
            bind(home/"project.json",source,home/"work")
            self.load(home/"project.json")
        except Exception as e:messagebox.showerror("未能绑定",str(e))

    def load(self,path=None):
        if self.busy:return
        path=path or filedialog.askopenfilename(title="选择项目配置",filetypes=[("项目","*.json")])
        if not path:return
        try:
            service=Service(Project(path))
            self.config=Path(path)
            self.service=service
            self.project.set(str(self.config))
            self.mode.set("自动识别地景")
            self.refresh()
            self.info.set("打开同目录的 .mcp.json 可配置对话客户端。原片和蒙版仅保存在本机。")
        except Exception as e:messagebox.showerror("打开配置失败",str(e))

    def refresh(self):
        with self.service.transaction() as db:
            row=db.execute("select job,payload from scans order by rowid desc limit 1").fetchone()
        self.scan_ref=row[0]+"/review.html" if row else None
        self.plans=json.loads(row[1])["manifest"]["groups"] if row else []
        self.groups.delete(0,"end")
        for i,g in enumerate(self.plans,1):
            self.groups.insert("end",f"  {i:02}     {g['frame_count']} 帧     推荐 {g['recommended_count']} 帧     "+" · ".join(g["reasons"]))
        h=history(self.service)
        self.rows=h["versions"]
        self.versions.delete(0,"end")
        for i,r in enumerate(self.rows,1):
            head="当前" if r["revision_id"] in h["heads"].values() else "历史"
            t=r["controls"]
            self.versions.insert("end",f"  V{i:02}   {head}    {r['revision_id'][:11]}    暗度 {t['sky_darkness']:+.2f}    冷调 {t['sky_coolness']:+.2f}    星光 {t['star_prominence']:+.2f}")

    def open_path(self,p):
        if p.exists():os.startfile(str(p))

    def show(self,ref):
        if ref:self.open_path(self.service.project.work/ref)

    def make(self):
        pick=self.groups.curselection()
        if self.busy or len(pick)!=1:return self.info.set("请选择一组有推荐计划的构图。")
        plan=self.plans[pick[0]]["plan_id"]
        if not plan:return self.info.set("该组没有可靠的自动计划，请回看选片页。")
        mode=self.mode.get()
        png=None
        if mode=="导入黑白 PNG":
            png=filedialog.askopenfilename(filetypes=[("PNG","*.png")])
            if not png:return
        self.submit("make",plan=plan,mode=mode,png=png)

    def review(self):
        pick=self.versions.curselection()
        if len(pick)==1:self.show(self.rows[pick[0]]["review_ref"])

    def action(self,action,n,**opts):
        pick=self.versions.curselection()
        if len(pick)!=n:return self.info.set(f"请在下方选择 {n} 个版本。可按 Ctrl 多选。")
        self.submit(action,versions=[self.rows[i]["revision_id"] for i in pick],**opts)

    def edit(self,k,v):
        self.action("adjust",1,action_name="patch",delta={k:v})

    def move(self,how):
        self.action("adjust",1,action_name=how)

    def submit(self,kind,**kw):
        if self.busy or not self.service:return
        self.stop.clear()
        self.busy=True
        self.info.set("正在处理，请保留本窗口。")
        def worker():
            try:self.events.put(("done",asyncio.run(self.run(kind,**kw))))
            except Exception as e:self.events.put(("error",str(e)))
        Thread(target=worker).start()

    async def run(self,kind,versions=None,**kw):
        s=self.service
        project=s.project.ids["project_id"]
        async def call(tool,**args):
            if self.stop.is_set():raise RuntimeError("已停止。")
            ans=await dispatch(s,tool,dict(project_id=project,request_id=uuid4().hex,**args))
            sent=False
            while ans["state"] in ("queued","running"):
                await asyncio.sleep(.35)
                opts=dict(action="get")
                if self.stop.is_set() and not sent:
                    opts=dict(action="cancel",request_id=uuid4().hex)
                    sent=True
                ans=await dispatch(s,"job_control",dict(project_id=project,job_id=ans["job_id"],**opts))
                self.events.put(("progress",f"{tool}    {ans.get('stage')}    {ans.get('done') or 0} / {ans.get('total') or '…'}"))
            if ans["state"]!="succeeded":raise RuntimeError(ans["summary_zh"])
            return ans["result"]
        if kind=="scan":return await call("scan_folder",source_id=s.project.ids["source_id"])
        if kind=="make":
            args=dict(plan_id=kw["plan"])
            if kw["png"]:args["mask_id"]=register(s,kw["plan"],kw["png"])["mask_id"]
            if kw["mode"]=="已确认全天空":args["sky_mode"]="all_sky"
            st=await call("build_stack",**args)
            if st["qc"]["checks"][0]["status"]!="pass":
                return dict(review_ref=st["coverage_ref"].split("/")[0]+"/review.html",diagnostic=True)
            return await call("render_look",stack_id=st["stack_id"])
        if kind=="adjust":
            how=kw.pop("action_name")
            return await call("adjust_look",base_revision_id=versions[0],action=how,**kw)
        if kind=="compare":return await call("compare_versions",left_id=versions[0],right_id=versions[1],view="wipe")
        return await call("export_master",revision_id=versions[0],formats=["jpg","tiff16","recipe"])

    def drain(self):
        try:
            while True:
                event,data=self.events.get_nowait()
                if event=="progress":self.info.set(data);continue
                self.busy=False
                if event=="error":self.info.set(data);continue
                self.refresh()
                if "files" in data:
                    self.open_path((self.service.project.work/data["files"][0]["relative_path"]).parent)
                    self.info.set("成片已导出。请核对星点、色彩和地景警告。")
                else:
                    self.show(data.get("review_ref"))
                    self.info.set("仅诊断。请核对配准、地景和蒙版。" if data.get("diagnostic") else "已完成。请在本机复核页检查结果。")
        except Empty:pass
        finally:self.root.after(150,self.drain)

    def close(self):
        if self.busy:
            self.stop.set()
            self.info.set("正在取消，请等待任务停止后再关闭。")
        else:self.root.destroy()


if __name__=="__main__":
    root=tk.Tk()
    Window(root)
    root.mainloop()
