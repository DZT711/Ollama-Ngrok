"""Supervised direct API qualification. No route or agent gates are credited."""
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import subprocess
import tempfile
from concurrent.futures import ThreadPoolExecutor
from time import monotonic, sleep

import httpx
from .protocols import decode

LOCAL = "http://127.0.0.1:8000"
LIMIT = 16 << 20


def _require(condition):
    if not condition:
        raise ValueError("Contract mismatch")


def _origin(url):
    # Caller must also verify that this exact HTTPS tunnel is owned.
    _require(url == LOCAL or re.fullmatch(r"https://[A-Za-z0-9.-]+", url))


def run_newman(collection_json, url, key, tag, digest):
    """Use the trusted embedded suite only. Never publish reporter output."""
    _origin(url)
    exe = shutil.which("newman")
    if not exe:
        return dict(state="BLOCKED", cause="NEWMAN_MISSING")
    variables = dict(base_url=url, gateway_key=key, tag=tag, digest=digest)
    try:
        with tempfile.TemporaryDirectory() as folder:
            dest = Path(folder)
            (dest/"suite.json").write_text(collection_json)
            with (dest/"session.json").open("x") as f:
                os.fchmod(f.fileno(), 0o600)
                json.dump({"values":[dict(key=k,value=v,enabled=True) for k,v in variables.items()]}, f)
            child = subprocess.run(
                [exe, "run","suite.json","-e","session.json","--ignore-redirects",
                 "--timeout-request","300000","--reporters","json","--reporter-json-export","result.json"],
                cwd=folder, env={"PATH":os.environ["PATH"],"HOME":folder},
                timeout=1800, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
            report = dest/"result.json"
            _require(report.stat().st_size <= LIMIT)
            run = json.loads(report.read_bytes())["run"]
            results = []
            for i, item in enumerate(run["executions"],1):
                response = item.get("response") or {}
                status = response.get("code")
                assertions = item.get("assertions") or []
                checks = ["BLOCKED" if a.get("skipped") else "FAIL" if a.get("error") else "PASS" for a in assertions]
                results.append(dict(request=i, http=status if type(status) is int else None,
                                    checks=checks, transport="PASS" if status else "FAIL"))
            passed = (child.returncode==0 and not run["failures"] and len(results)==16
                      and sum(len(row["checks"]) for row in results)==33
                      and all(row["http"] and row["checks"] and set(row["checks"])=={"PASS"} for row in results))
            return dict(suite="R01", state="PASS" if passed else "FAIL", results=results)
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError):
        return dict(state="BLOCKED",cause="NEWMAN_EXECUTION")


def _events(response, oa, stream):
    expected = ("text/event-stream" if oa else "application/x-ndjson") if stream else "application/json"
    _require(response.headers["content-type"].partition(";")[0].strip().lower()==expected)
    buf = bytearray()
    size = 0
    payload = None
    for chunk in response.iter_bytes():
        size += len(chunk)
        _require(size <= LIMIT)
        buf.extend(chunk)
        if not stream:
            continue
        while (end:=buf.find(b"\n"))>=0:
            line=bytes(buf[:end]).removesuffix(b"\r")
            del buf[:end+1]
            if not oa:
                yield decode(line)
            elif line:
                _require(line.startswith(b"data:") and payload is None)
                payload=line[5:].strip()
            else:
                _require(payload is not None)
                yield None if payload==b"[DONE]" else decode(payload)
                payload=None
    if stream:
        _require(not buf and payload is None)
    else:
        yield decode(bytes(buf))


def _part(calls, part, oa, stream):
    index = part["index"] if oa and stream else len(calls)
    _require(type(index) is int and 0<=index<8)
    slot = calls.setdefault(index, dict(name="", args=[], id=None))
    if oa and part.get("id"):
        _require(slot["id"] is None and part["type"]=="function" and isinstance(part["id"],str))
        slot["id"]=part["id"]
    fn = part.get("function",{})
    slot["name"]+=fn.get("name","")
    if fn.get("arguments"):
        slot["args"].append(fn["arguments"])


def _paths(calls, oa):
    _require(sorted(calls)==list(range(len(calls))))
    if oa:
        ids = {x["id"] for x in calls.values()}
        _require(len(ids)==len(calls) and None not in ids)
    result=[]
    for call in calls.values():
        args = call["args"]
        arg = decode("".join(args).encode()) if oa else args[0]
        _require(call["name"]=="read_file" and isinstance(arg,dict) and set(arg)=={"path"})
        result.append(arg["path"])
    return sorted(result)


def inspect_reply(response, tag, oa, stream, *, expected="PING", files=None, cut=False, start=None):
    """Bounded EOF-aware checks, with a distinct client-only interruption outcome."""
    start = monotonic() if start is None else start
    row=dict(http=response.status_code,ok=False,protocol="BLOCKED",answer="BLOCKED",
             budget="BLOCKED",tool_execution="UNTESTED",transport="PASS")
    if response.status_code!=200:
        return row
    row["protocol"]="FAIL"
    text, calls=[], {}
    finish=usage=None
    done=False
    thinking=0
    try:
        for i,e in enumerate(_events(response,oa,stream),1):
            _require(not done)
            if e is None:
                _require(finish and oa and stream)
                done=True
                continue
            row.setdefault("first_event_s",monotonic()-start)
            _require("error" not in e and e["model"]==tag)
            if oa:
                if e.get("usage") is not None:
                    _require(usage is None)
                    usage=e["usage"]
                    p,n=usage["prompt_tokens"], usage["completion_tokens"]
                    _require(type(p) is int and p>0 and type(n) is int and n>=0 and
                             type(usage["total_tokens"]) is int and usage["total_tokens"]==p+n)
                    row.update(prompt_tokens=p, output_tokens=n)
                if e["choices"]==[]:
                    _require(stream and finish and e.get("usage"))
                    continue
                (choice,)=e["choices"]
                _require(finish is None and type(choice["index"]) is int and choice["index"]==0)
                msg=choice["delta" if stream else "message"]
                finish=choice.get("finish_reason")
                done=not stream
            else:
                _require(type(e["done"]) is bool)
                done=e["done"]
                msg=e.get("message",{} if done and i>1 else None)
                if done:
                    finish=e["done_reason"]
                    for k,v in (("eval_count","output_tokens"),("prompt_eval_count","prompt_tokens")):
                        if k in e:
                            _require(type(e[k]) is int and e[k]>=0)
                            row[v]=e[k]
                    if "load_duration" in e:
                        row["load_s"]=e["load_duration"]/1e9
                    if e.get("eval_duration",0)>0:
                        row["tps"]=e["eval_count"]*1e9/e["eval_duration"]
            _require(isinstance(msg,dict))
            part=msg.get("content")
            if part is not None:
                _require(isinstance(part,str))
            if part:
                text.append(part)
                row.setdefault("first_text_s",monotonic()-start)
            for k in ("thinking","reasoning","reasoning_content"):
                if msg.get(k) is not None:
                    _require(isinstance(msg[k],str))
                    thinking+=len(msg[k])
            for tool in msg.get("tool_calls") or []:
                row.setdefault("first_tool_s",monotonic()-start)
                _part(calls,tool,oa,stream)
            if cut and len(text)>=8 and not done and not finish:
                response.close()
                row.update(interrupted=True,client_close_s=monotonic()-start,protocol="UNTESTED",
                           server_termination="UNVERIFIED",ok=True)
                return row
        _require(done and (not oa or not stream or usage is not None))
        _require(finish in (("stop","length","tool_calls") if oa else ("stop","length")))
        visible="".join(text).strip()
        row.update(protocol="PASS",reasoning_chars=thinking,visible_chars=len(visible),finish=finish,
                   budget="EXHAUSTED" if finish=="length" else "PASS",
                   fragmented_calls=sum(len(c["args"])>1 for c in calls.values()))
        if cut:
            return row
        row["answer"]="FAIL"
        if files:
            row["selection"]="FAIL"
            _require(_paths(calls,oa)==sorted(files) and not visible)
            row["selection"]="PASS"
        elif isinstance(expected,dict):
            value=decode(visible.encode())
            _require(not calls and value==expected and type(value["port"]) is int)
        else:
            _require(not calls and visible==expected)
        _require(finish==("tool_calls" if oa and files else "stop"))
        row.update(answer="PASS",ok=True)
    except (TypeError,ValueError,KeyError,AttributeError,IndexError,RecursionError,OverflowError):
        pass
    return row


def _aggregate(client, target, tag, lookup, pace):
    """Run two validated in-memory lookups. No model-supplied path reaches a filesystem."""
    fixture = {"package.json": 17, "config.json": 26}
    messages = [dict(role="user",content="Call read_file for package.json and config.json "
                     "together. Then add the returned integers. Reply with the sum only.")]
    body = dict(model=tag,stream=False,think=False,tools=[lookup],messages=messages,
                options=dict(num_predict=512,temperature=0))
    row = dict(case="GW-06-execution",ok=False,selection="FAIL",
               tool_execution="BLOCKED",answer="BLOCKED")
    try:
        pace()
        with client.stream("POST",target+"/api/chat",json=body) as response:
            row["http"] = response.status_code
            _require(response.status_code == 200)
            (event,) = _events(response,False,False)
        _require(event["model"] == tag and event["done"] is True and
                 event["done_reason"]=="stop" and "error" not in event)
        message = event["message"]
        _require(message["role"]=="assistant" and not message.get("content"))
        calls = {}
        for part in message["tool_calls"]:
            _part(calls,part,False,False)
        _require(_paths(calls,False)==sorted(fixture))
        row["selection"]="PASS"
        messages.append(message)
        for slot in calls.values():
            value = fixture[slot["args"][0]["path"]]
            messages.append(dict(role="tool",tool_name="read_file",content=str(value)))
        row["tool_execution"]="PASS"
        pace()
        with client.stream("POST",target+"/api/chat",json=body) as response:
            follow = inspect_reply(response,tag,False,False,expected=str(sum(fixture.values())))
        row.update(answer=follow["answer"],ok=follow["ok"],follow_http=follow["http"])
    except (httpx.HTTPError,KeyError,TypeError,AttributeError,ValueError,IndexError):
        row["ok"] = False
    return row


def qualify(session, collection, *, public=False, cancel=False):
    """Supervised V2.1. Only the verified session can supply the external origin."""
    session.preflight()
    target = session.publish() if public else LOCAL
    _origin(target)
    if public:
        _require(re.fullmatch(r"https://[A-Za-z0-9-]+\.ngrok-free\.(app|dev)", target))
    runtime = session.runtime
    gateway = session.worker.gateway
    tag, digest = session.tag, session.digest
    generation = runtime.generation()
    rows = []
    # Keep one minute clear on either side of the external runner. No retry on failure.
    if gateway.rate < 16:
        raise ValueError("Rate budget below collection size")

    def pace(count=1):
        while True:
            now = monotonic()
            recent = [hit for hit in gateway.hits.copy() if now-hit < 60]
            if len(recent)+count <= gateway.rate:
                return
            sleep(max(.05, 60-(now-recent[0])))

    pace(16)
    newman = run_newman(collection, target, session._credential, tag, digest)
    result = dict(suite="GW-V2.1", public=public, newman=newman, results=rows,
                  cold_start="UNTESTED", cancellation="UNTESTED", state="BLOCKED")
    if not newman.get("results") or any(
            not row["checks"] or row["checks"][0] != "PASS"
            or (row["request"] in (1,3,4,8,16) and set(row["checks"]) != {"PASS"})
            for row in newman["results"]):
        return result
    headers = {"Authorization":"Bearer "+session._credential, "ngrok-skip-browser-warning":"true"}
    lookup = dict(type="function", function=dict(name="read_file", description="Read a fixture file",
        parameters=dict(type="object", properties=dict(path=dict(type="string")),required=["path"])))
    schema = dict(type="object",properties=dict(port=dict(type="integer")),required=["port"],
                  additionalProperties=False)

    with httpx.Client(headers=headers, trust_env=False, follow_redirects=False,
                      timeout=gateway.deadline) as client:
        def probe(case, *, base=target, oa=False, stream=False, think=False, limit=128,
                  files=None, structured=False, copy=False, cut=False, ready=False):
            prompt, expected = "Reply only PING.", "PING"
            if files:
                prompt = "Call read_file once per path in a single batch, no text: " + ", ".join(files)
            if copy:
                expected = str(100000+secrets.randbelow(900000))
                prompt = "Copy these digits exactly without punctuation or explanation: " + expected
            if structured:
                prompt, expected = "Return JSON with integer port 4427.", {"port":4427}
            if cut:
                prompt = "List 200 distinct prime numbers, each on a separate line."
            body = dict(model=tag, messages=[dict(role="user",content=prompt)],stream=stream)
            if oa:
                body.update(max_tokens=limit,temperature=0)
                if stream:
                    body["stream_options"] = {"include_usage":True}
            else:
                body.update(think=think,options=dict(num_predict=limit,temperature=0))
            if files:
                body["tools"] = [lookup]
            if structured:
                body["format"] = schema
            start = monotonic()
            try:
                if ready:
                    resp = client.get(base+"/ready")
                    check = resp.json() if resp.status_code==200 else {}
                    row = dict(http=resp.status_code,ok=(
                        check.get("models")=={tag:digest} and check.get("instance")==gateway.instance
                        and check.get("generation")==runtime.generation()))
                else:
                    path = "/v1/chat/completions" if oa else "/api/chat"
                    with client.stream("POST",base+path,json=body) as resp:
                        row = inspect_reply(resp,tag,oa,stream,files=files,expected=expected,
                                            cut=cut,start=start)
            except (httpx.HTTPError,ValueError,RuntimeError):
                row = dict(ok=False,transport="FAIL")
            row.update(case=case,elapsed_s=monotonic()-start,route="local" if base==LOCAL else "public")
            return row

        def run(case, **opts):
            pace()
            row = probe(case,**opts)
            rows.append(row)
            return row["ok"]

        if not run("preflight-local",base=LOCAL,ready=True) or not run("preflight-target",ready=True):
            return result
        run("GW-01")
        for limit in (128,512,1024):
            run("GW-02-"+str(limit),think=True,limit=limit)
        for oa in (False,True):
            run("GW-03-"+str(oa),oa=oa,copy=True,limit=512)
        files = ["package.json","config.json"]
        for oa in (False,True):
            run("GW-05" if oa else "GW-04",oa=oa,files=files[:1],limit=512)
        for think in (False,True):
            run("GW-06-"+str(think),files=files,think=think,limit=1024)
        rows.append(_aggregate(client,target,tag,lookup,pace))
        run("GW-07",structured=True)
        for oa in (False,True):
            run("GW-08-"+str(oa),stream=True,oa=oa,files=files[:1],limit=512)
        if not run("GW-08-ready",ready=True):
            return result
        for i in range(3):
            for base in ([LOCAL,target] if public else [LOCAL]):
                run("GW-09-"+str(i),copy=True,base=base)
        pace(3)
        with ThreadPoolExecutor(max_workers=3) as pool:
            rows.extend(pool.map(lambda i: probe("GW-10-"+str(i),copy=True),range(3)))
        if not run("GW-10-ready",ready=True):
            return result
        for i in range(3):
            for oa in (False,True):
                run(f"GW-11-{i}-{oa}",copy=True,oa=oa,stream=True,limit=512)
            if not run(f"GW-11-{i}-ready",ready=True):
                return result
        if runtime.generation()!=generation:
            return result
        if cancel:
            pace(4)
            before = runtime._child
            offset = gateway.dispatches
            interrupted = run("GW-12-interrupt",cut=True,stream=True,limit=1024)
            start = monotonic()
            while monotonic()-start < 30 and (gateway.outstanding or gateway.recovering):
                sleep(.05)
            clean = not (gateway.outstanding or runtime.active or runtime.queued or gateway.recovering)
            retired = before.poll() is not None
            changed = gateway.generation != generation
            result["recovery"] = dict(before="initial", after="replacement" if changed else "initial", wait_s=monotonic()-start, active=runtime.active,queued=runtime.queued,
                outstanding=gateway.outstanding,old_owner_exited=retired,generation_changed=changed,
                upstream_closed=gateway.closed_dispatch == offset+1,server_termination="UNVERIFIED",
                recovery_s=gateway.recovery_seconds if changed else None)
            up = run("GW-12-ready",ready=True)
            follow = up and clean and run("GW-12-inference",copy=True,limit=512)
            final = run("GW-12-local",ready=True,base=LOCAL)
            result["cancellation"] = "PASS" if (interrupted and clean and follow and final and
                result["recovery"]["upstream_closed"] and retired and changed) else "FAIL"
        result["state"] = "PASS" if (newman["state"]=="PASS" and all(r["ok"] for r in rows)
                                    and result["cancellation"]=="PASS") else "FAIL" if (
            newman["state"]=="FAIL" or any(not r["ok"] for r in rows)
            or result["cancellation"]=="FAIL") else "UNTESTED"
        return result
