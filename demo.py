"""Offline API fixtures, no live credentials or network."""
from datetime import timedelta
import json
import httpx
from service import Queries,today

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
            periods=[dict(periodNo=1,startTime="08:00",endTime="08:45")],
            days=[dict(date=str(selected),ranges=[dict(startTime="14:00",endTime="15:30",durationMinutes=90)]
                      if body.get("minimumMinutes",0)<=90 else [])])
    elif path=="/api/students/1/schedule":
        data=dict(courses=[dict(name="示例课程",location="示例教室",weekday=day.isoweekday(),
                               startPeriod=1,endPeriod=1,weeks=[1])])
    elif path=="/api/my/workbench":
        section=params["section"]
        rows=[dict(id=7,round_id=8,title="模拟周报",status="returned",late=False,secret="PRIVATE")]
        data=dict(day=str(day),courses=1,todo=1,due=0,review=0,
                  rows=rows if section=="todo" and params["offset"]=="0" else [])
    elif path=="/api/students/1/work":
        data=dict(records=[dict(id=5,title="模拟工作",status="active",description="PRIVATE")])
    elif path=="/api/notifications/search":
        data=dict(messages=[dict(id=4,message="示例消息",title="模拟周报",readAt=None)]
                  if body["keyword"] in "示例消息模拟周报" else [])
    else:
        return httpx.Response(404)
    return httpx.Response(200,json={"data":data})

def fixture():
    return Queries(httpx.Client(base_url="https://fixture.invalid",transport=httpx.MockTransport(respond)),1)
