import json
import shutil
import subprocess
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx

from ollama_ngrok.stream_checks import inspect_reply, run_newman

COLLECTION = Path("docs/r01.postman_collection.json")


class Fragmented(httpx.SyncByteStream):
    def __init__(self, data):
        self.data = data

    def __iter__(self):
        for x in self.data:
            yield bytes([x])


def sse(delta, reason=None):
    event = dict(model="m", choices=[dict(index=0, delta=delta, finish_reason=reason)])
    return b"data: " + json.dumps(event).encode() + b"\r\n\r\n"


END = b"data: [DONE]\n\n"
USAGE = b'data: {"model":"m","choices":[],"usage":{"prompt_tokens":3,"completion_tokens":9,"total_tokens":12}}\n\n'
CHAT = sse({"content":"PING"}) + sse({}, "stop") + USAGE + END
NATIVE = b'{"model":"m","message":{"thinking":"PONG","content":"PING"},"done":false}\n{"model":"m","done":true,"done_reason":"stop"}\n'


def probe(data, oa=False, status=200, mime=None, **kwargs):
    mime = mime or ("text/event-stream" if oa else "application/x-ndjson")
    response = httpx.Response(status, headers={"content-type": mime}, stream=Fragmented(data))
    return inspect_reply(response, "m", oa, True, **kwargs)


class Streaming(unittest.TestCase):
    def test_end_of_body_and_identity(self):
        for data, oa in ((NATIVE, False), (CHAT, True)):
            self.assertTrue(probe(data, oa)["ok"])
            for invalid in (data + data, data + b"x", data[:-2], data.replace(b'"m"', b'"x"')):
                self.assertFalse(probe(invalid, oa)["ok"])
            self.assertFalse(probe(data, oa, mime="text/plain")["ok"])
        self.assertFalse(probe(CHAT.replace(USAGE,b""), True)["ok"])
        self.assertFalse(probe(CHAT.replace(b'"stop"',b'"invalid"'), True)["ok"])

    def test_protocol_vs_answer_vs_cutoff(self):
        for text in [b"", b"PONG."]:
            r = probe(NATIVE.replace(b"PING",text))
            self.assertEqual((r["protocol"],r["answer"],r["ok"]), ("PASS","FAIL",False))
            self.assertEqual(r["reasoning_chars"],4)
        r = probe(CHAT.replace(b'"stop"', b'"length"'), True)
        self.assertEqual((r["protocol"],r["budget"],r["ok"]),("PASS","EXHAUSTED",False))
        r = probe(b"bad",status=503)
        self.assertEqual((r["http"],r["protocol"],r["answer"]),(503,"BLOCKED","BLOCKED"))

    def test_tool_argument_fragments_by_index(self):
        def part(idx, arg, first=False):
            item = dict(index=idx,function=dict(arguments=arg))
            if first:
                item.update(id="call"+str(idx),type="function")
                item["function"]["name"]="read_file"
            return sse(dict(tool_calls=[item]))
        suffix = sse({}, "tool_calls") + USAGE + END
        raw = part(0,'{"path":',True) + part(1,'{"path":"config.json"}',True) + part(0,'"package.json"}') + suffix
        result = probe(raw, True, files=["package.json","config.json"])
        self.assertTrue(result["ok"],result)
        self.assertEqual(result["fragmented_calls"],1)
        self.assertFalse(probe(raw.replace(b'call1',b'call0'), True, files=["package.json","config.json"])["ok"])
        single = probe(part(0,'{"path":"package.json"}',True)+suffix, True,files=["package.json"])
        self.assertEqual(single["fragmented_calls"],0)
        self.assertEqual(single["tool_execution"],"UNTESTED")

    def test_newman_no_secret_on_failure(self):
        with patch("shutil.which",return_value="newman"),patch("subprocess.run",side_effect=OSError("sensitive")) as child:
            result=run_newman(COLLECTION.read_text(),"http://127.0.0.1:8000","sensitive","m","digest")
            self.assertEqual(result["state"],"BLOCKED")
            self.assertNotIn("sensitive",repr(child.call_args))
            self.assertNotIn("sensitive",repr(result))
            self.assertFalse(Path(child.call_args.kwargs["cwd"]).exists())

    @unittest.skipUnless(shutil.which("node"),"Node unavailable")
    def test_all_scripts(self):
        suite=json.loads(COLLECTION.read_text())
        cases=[case for folder in suite["item"] for case in folder["item"]]
        self.assertEqual(len(cases),16)
        scripts=[]
        for case in cases:
            self.assertFalse(case["protocolProfileBehavior"]["followRedirects"])
            scripts.append("\n".join(case["event"][0]["script"]["exec"]))
        subprocess.run(["node","-e","JSON.parse(require('fs').readFileSync(0)).forEach(s=>new Function(s))"],
                       input=json.dumps(scripts),text=True,check=True)

    def test_actual_fixture_execution_and_aggregation(self):
        from ollama_ngrok.stream_checks import _aggregate
        paths = ['config.json','package.json']
        answers = []
        def reply(request):
            messages = json.loads(request.content)['messages']
            if len(messages)==1:
                calls=[dict(function=dict(name='read_file',arguments=dict(path=p))) for p in paths]
                msg=dict(role='assistant',content='',tool_calls=calls)
            else:
                answers.append([m['content'] for m in messages if m['role']=='tool'])
                msg=dict(role='assistant',content='43')
            return httpx.Response(200,json=dict(model='m',message=msg,done=True,done_reason='stop'))
        with httpx.Client(transport=httpx.MockTransport(reply)) as client:
            def check():
                return _aggregate(client,'http://test','m',{},lambda:None)
            self.assertTrue(check()['ok'])
            self.assertEqual(answers,[['26','17']])
            paths[1]='../private'
            self.assertEqual(check()['tool_execution'],'BLOCKED')
            self.assertEqual(len(answers),1)

    def test_session_report_and_interruption_last(self):
        from unittest.mock import Mock
        from ollama_ngrok import stream_checks as suite
        session = Mock(tag='m:local',digest='digest',_credential='local fixture')
        runtime=session.runtime
        gateway=session.worker.gateway
        gateway.rate=100
        gateway.instance='fixture'
        gateway.hits=[]
        gateway.outstanding=runtime.active=runtime.queued=0
        gateway.recovering=False
        gateway.dispatches=0
        gateway.generation='a'
        runtime.generation.side_effect=lambda:gateway.generation
        runtime._child.poll.return_value=None
        calls=[]
        def reply(request):
            if request.url.path=='/ready':
                return httpx.Response(200,json=dict(instance='fixture',generation=gateway.generation,
                                                   models={'m:local':'digest'}))
            body=json.loads(request.content)
            gateway.dispatches+=1
            prompt=body['messages'][0]['content']
            calls.append(prompt)
            oa=request.url.path.startswith('/v1')
            stream=body['stream']
            msg=dict(role='assistant',content='PING')
            finish='stop'
            if len(body['messages'])>1:
                msg['content']='43'
            elif 'tools' in body:
                paths=['package.json','config.json'] if 'config.json' in prompt else ['package.json']
                msg=dict(role='assistant',content='',tool_calls=[])
                for index,path in enumerate(paths):
                    args=dict(path=path)
                    part=dict(function=dict(name='read_file',arguments=json.dumps(args) if oa else args))
                    if oa:
                        part.update(id='a',type='function',index=index)
                        finish='tool_calls'
                    msg['tool_calls'].append(part)
            elif 'format' in body:
                msg['content']='{"port":4427}'
            elif prompt.startswith('Copy'):
                msg['content']=prompt.split()[-1]
            elif prompt.startswith('List'):
                gateway.generation='b'
                gateway.closed_dispatch=gateway.dispatches
                gateway.recovery_seconds=.2
                runtime._child.poll.return_value=0
                frame=dict(model='m:local',message=dict(content='1'),done=False)
                return httpx.Response(200,headers={'content-type':'application/x-ndjson'},
                                      content=(json.dumps(frame)+'\n').encode()*10)
            if oa:
                choice=dict(index=0,finish_reason=finish)
                choice['delta' if stream else 'message']=msg
                event=dict(model='m:local',choices=[choice])
                if stream:
                    data=b'data: '+json.dumps(event).encode()+b'\n\n'+USAGE.replace(b'"m"',b'"m:local"')+END
                    return httpx.Response(200,headers={'content-type':'text/event-stream'},content=data)
            else:
                event=dict(model='m:local',message=msg,done=True,done_reason=finish)
                if stream:
                    return httpx.Response(200,headers={'content-type':'application/x-ndjson'},
                                          content=json.dumps(event).encode()+b'\n')
            return httpx.Response(200,json=event)
        client=httpx.Client(transport=httpx.MockTransport(reply))
        newman=dict(state='PASS',results=[dict(request=1,checks=['PASS'])])
        with patch.object(suite.httpx,'Client',return_value=client),patch.object(suite,'run_newman',return_value=newman):
            result=suite.qualify(session,'{}',cancel=True)
        self.assertEqual(result['state'],'PASS',[r for r in result['results'] if not r['ok']])
        self.assertTrue(calls[-2].startswith('List') and calls[-1].startswith('Copy'))
        self.assertEqual(result['recovery']['server_termination'],'UNVERIFIED')
        session.publish.assert_not_called()
