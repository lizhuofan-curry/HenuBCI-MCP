"""Offline API fixtures, no live credentials or network."""
from datetime import timedelta
import json
from tempfile import TemporaryDirectory
from weakref import finalize
import httpx
if __package__ == "henubci_mcp":
    from ._service import Queries, today
else:
    from service import Queries, today

from base64 import b64decode
FILE = "11111111-1111-4111-8111-111111111111"
RESULT = "22222222-2222-4222-8222-222222222222"
SECOND = "33333333-3333-4333-8333-333333333333"
REVISED = "模拟资料：请附实验表格及复核说明。".encode()
TEXT = "模拟资料：请附实验表格。".encode()
PNG = b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jRZkAAAAASUVORK5CYII=")

def respond(req):
    path=req.url.path
    params=req.url.params
    day=today()
    monday=day-timedelta(days=day.weekday())
    body=json.loads(req.content or b'{}')
    if path=="/api/students":
        data=[dict(name="测试同学",id=2,studentNo="PRIVATE")]
    elif path=="/api/availability/query":
        selected=monday+timedelta(days=7*(body.get("week",1)-1)+body["weekday"]-1)
        data=dict(semester=dict(id=3,startDate=str(monday),endDate=str(monday+timedelta(days=139)),weekCount=20),
            members=[dict(id=i,studentNo="PRIVATE") for i in body["studentIds"]],
            periods=[dict(periodNo=1,startTime="08:00",endTime="08:45"),
                     dict(periodNo=2,startTime="14:00",endTime="14:45"),
                     dict(periodNo=3,startTime="14:55",endTime="15:40")],
            days=[dict(date=str(selected),ranges=[dict(startPeriod=2,endPeriod=3,startTime="14:00",endTime="15:40",durationMinutes=90)]
                      if body.get("minimumMinutes",0)<=90 else [])])
    elif path=="/api/students/1/schedule":
        data=dict(member=dict(id=1),courses=[dict(semesterId=3,name="示例课程",location="示例教室",weekday=day.isoweekday(),
                               startPeriod=1,endPeriod=1,weeks=[1])])
    elif path=="/api/tasks/search":
        item = dict(id=7,title="模拟周报",publisher="模拟老师",status="active",roundId=8,
                    roundNumber=2,deadline=None,createdAt="2026-01-01T16:10:00Z",secret="PRIVATE")
        match = (params.get("keyword","").lower() in "模拟周报 提交本周实验记录"
                 and params.get("publisher","") in item["publisher"] and params.get("status","active")=="active"
                 and params.get("start","") <= "2026-01-02" <= params.get("end","9999-12-31")
                 and int(params.get("before",8))>7)
        extra = dict(item,id=9,title="模拟复核",roundId=10,roundNumber=1,createdAt="2026-01-05T02:00:00Z")
        other = (params.get("keyword","").lower() in "模拟复核 复核说明"
                 and params.get("publisher","") in item["publisher"] and params.get("status","active")=="active"
                 and params.get("start","") <= "2026-01-05" <= params.get("end","9999-12-31")
                 and int(params.get("before",10))>9)
        data=dict(tasks=([extra] if other else [])+([item] if match else []),nextBefore=None)
    elif path=="/api/tasks/9/snapshot":
        if params.get("roundId","10")!="10":
            return httpx.Response(404,json={"code":"ROUND_NOT_FOUND"})
        r=dict(id=10,number=1,title="模拟复核",createdAt="2026-01-05T02:00:00Z")
        data=dict(task=dict(id=9,status="active",currentRound=1,publisher="模拟老师"),
                  rounds=[r],round=dict(r,description="复核说明",
                  attachments=[dict(id=SECOND,name="复核.txt",size=len(REVISED))]),
                  members=[],submissions=[],nextBefore=None)
    elif path=="/api/task-files/"+SECOND:
        return httpx.Response(200,content=REVISED,headers={"content-type":"application/octet-stream"})
    elif path=="/api/tasks/7/snapshot":
        rounds = [dict(id=8,number=2,title="模拟周报",createdAt="2026-01-03T16:00:00Z",outcome=None),
                  dict(id=6,number=1,title="模拟周报初稿",createdAt="2026-01-01T00:00:00Z",endedAt="2026-01-03T15:00:00Z",outcome="completed")]
        selected = next((r for r in rounds if r["id"] == int(params.get("roundId",8))),None)
        if not selected:
            return httpx.Response(404,json={"code":"ROUND_NOT_FOUND"})
        history = [dict(id=i,roundId=6,roundNumber=1,version=i,authorName="测试同学",mine=True,
                   createdAt="2026-01-01T16:20:00Z",body=f"模拟第{i}版",links=["https://fixture.invalid/result"],requestKey="PRIVATE",
                   attachments=[dict(id=RESULT,name="结果.png",size=len(PNG))] if i == 4 else [],
                   status="approved" if i==4 else "returned",reviewer="模拟老师",reviewedAt="2026-01-02T01:00:00Z",
                   feedback="已核验" if i==4 else "请补充实验说明") for i in range(4,0,-1)
                   if i<int(params.get("before",5)) and params.get("roundId","6")=="6"]
        data=dict(task=dict(id=7,status="active",currentRound=2,publisher="模拟老师",secret="PRIVATE"),
                  rounds=rounds,round=dict(selected,description="提交本周实验记录",myAssignment="整理表格",
                  attachments=[dict(id=FILE,name="要求.txt",size=len(TEXT),sha256="PRIVATE")]),
                  members=[dict(name="测试同学",mine=True,active=True,studentNo="PRIVATE"),
                           dict(name="模拟旧成员",mine=False,active=False)],
                  submissions=history[:3],nextBefore=history[2]["id"] if len(history)>3 else None)
    elif path=="/api/task-files/"+FILE:
        return httpx.Response(200,content=TEXT,headers={"content-type":"application/octet-stream"})
    elif path=="/api/task-files/"+RESULT:
        return httpx.Response(200,content=PNG,headers={"content-type":"image/png" if params.get("preview") else "application/octet-stream"})
    elif path=="/api/my/workbench":
        section=params["section"]
        rows=[dict(id=7,round_id=8,title="模拟周报",status=None,late=False,secret="PRIVATE")]
        data=dict(day=str(day),courses=1,todo=1,due=0,review=0,
                  rows=rows if section=="todo" and params["offset"]=="0" else
                  [dict(title="示例课程",location="示例教室",start="08:00",finish="08:45")] if section=="courses" else [])
    elif path in ("/api/students/1/work","/api/my/work/5"):
        record=dict(id=5,studentId=1,title="模拟工作",status="active",description="核对实验表格，整理本周进度。",
                    revision=2,createdAt=f"{monday}T00:00:00+08:00",updatedAt=f"{day}T00:00:00+08:00",
                    completedAt=None,secret="PRIVATE")
        data=dict(records=[record],nextCursor=None) if path.endswith("1/work") else record
    elif path=="/api/notifications/search":
        msg = dict(id=4,taskId=7,title="模拟周报",createdAt="2026-01-02T01:00:00Z")
        msg.update(dict(total=1,unread=1) if body.get("grouped") else
                   dict(message="示例消息",readAt=None,roundId=8,category="assignment"))
        match = (body.get("taskId",7)==7 and body.get("category","all") in ("all","assignment")
                 and body.get("before",5)>4 and body["keyword"] in "示例消息模拟周报")
        data=dict(messages=[msg] if match else [],nextCursor=None)
    else:
        return httpx.Response(404)
    return httpx.Response(200,json={"data":data})

def fixture():
    temp = TemporaryDirectory()
    q = Queries(httpx.Client(base_url="https://fixture.invalid",transport=httpx.MockTransport(respond)),
                1, "模拟成员", root=temp.name)
    finalize(q, temp.cleanup)
    return q
