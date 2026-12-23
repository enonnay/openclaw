#!/usr/bin/env python3
"""Packaged first foreground update on an isolated real Darwin PTY. No source-mode Gateway."""
import datetime, hashlib, json, os, pathlib, re, secrets, shutil, socket, subprocess, sys, tempfile, time, urllib.error, urllib.request
P=pathlib.Path
terminal,stop_action=sys.argv[1:]
if sys.platform!="darwin" or (terminal,stop_action) not in {("tmux","ctrl-c"),("screen","terminal-close")}:
    raise SystemExit("requires the approved macOS terminal scenarios")
temp=P(os.environ["RUNNER_TEMP"]); sha=os.environ["EXACT_REPAIRED_SHA"]
evdir=temp/"proof-evidence"; evdir.mkdir(mode=0o700,exist_ok=True)
state={"platform":os.uname().sysname,"release":os.uname().release,"arch":os.uname().machine,"source_sha":sha,
       "terminal":terminal,"stop":stop_action,"stages":[],"result":"running"}
def save():
    (evdir/"mac.json").write_text(json.dumps(state,indent=2)+"\n")
def mark(s,**details):
    state["stage"]=s; state["stages"].append(dict(stage=s,utc=datetime.datetime.now(datetime.timezone.utc).isoformat(),**details))
    save();print("proof: "+s,flush=True)
def check(ok,msg):
    if not ok: raise RuntimeError(msg)
def identity(role):
    tgz=temp/role/(role+".tgz"); receipt=temp/role/"identity.json"
    subprocess.run([sys.executable,str(P(__file__).with_name("package-id.py")),str(tgz),str(receipt),role,sha],check=True)
    return tgz,json.loads(receipt.read_text())
a,ar=identity("retiring"); b,br=identity("target")
state["retiring"]=ar;state["target"]=br
check(ar["version"]==br["version"]+"-beta.1" and ar["build_id"]!=br["build_id"],"distinct patched versions and build identities required")
mark("verified-package-identities")
# Current release targets are real npm installs. The parent and the independent CLI are
# explicitly handed the local file selector because either may own the update operation.
root=P(tempfile.mkdtemp(prefix="oc231201-",dir="/tmp")); root.chmod(0o700)
home=root/"home";prefix=root/"prefix";binpath=prefix/"bin"/"openclaw";cwd=home;state_dir=home/".openclaw"
private=root/"private"
for d in [home,prefix,state_dir,private,root/"npm",root/"tmp",root/"sockets",root/"screen",root/"cache",root/"config"]:
    d.mkdir(parents=True,exist_ok=True,mode=0o700)
token=secrets.token_hex(30)
print("::add-mask::"+token,flush=True)
(home/".npmrc").write_text("audit=false\nfund=false\nregistry=https://registry.npmjs.org/\n")
with socket.socket() as sock:
    sock.bind(("127.0.0.1",0)); port=sock.getsockname()[1]
cfg=state_dir/"openclaw.json"
cfg.write_text(json.dumps({"gateway":{"mode":"local","bind":"loopback","port":port,
                         "auth":{"mode":"token","token":token}},
                         "cron":{"enabled":False},"plugins":{"enabled":False},
                         "agents":{"defaults":{"workspace":str(home/"workspace"),"heartbeat":{"every":"0m"}}}}))
cfg.chmod(0o600)
base_path=os.environ["PATH"]
env={"HOME":str(home),"PATH":str(prefix/"bin")+os.pathsep+base_path,"TMPDIR":str(root/"tmp"),
     "USER":os.environ.get("USER","runner"),"LOGNAME":os.environ.get("LOGNAME","runner"),
     "LANG":"en_US.UTF-8","TERM":"xterm-256color","SHELL":"/bin/sh","CI":"1",
     "TMP":str(root/"tmp"),"XDG_CONFIG_HOME":str(root/"config"),"XDG_CACHE_HOME":str(root/"cache"),
     "npm_config_prefix":str(prefix),"npm_config_cache":str(root/"npm"),"npm_config_userconfig":str(home/".npmrc"),
     "npm_config_audit":"false","npm_config_fund":"false","OPENCLAW_STATE_DIR":str(state_dir),"OPENCLAW_CONFIG_PATH":str(cfg),
     "OPENCLAW_GATEWAY_PORT":str(port),"OPENCLAW_GATEWAY_TOKEN":token,
     "OPENCLAW_UPDATE_PACKAGE_SPEC":"file:"+str(b.resolve()),"OPENCLAW_DISABLE_BONJOUR":"1",
     "OPENCLAW_SKIP_CHANNELS":"1","OPENCLAW_SKIP_PROVIDERS":"1","OPENCLAW_SKIP_BROWSER_CONTROL_SERVER":"1",
     "OPENCLAW_DISABLE_UPDATE_CHECK":"1","OPENCLAW_NO_RESPAWN":"0",
     "TMUX_TMPDIR":str(root/"sockets"),"SCREENDIR":str(root/"screen"),
     "PROOF_OLD_PID_FILE":str(root/"owner.pid"),"PROOF_GATEWAY":str(binpath)}
# Maintain a per-run private diagnostic log. Never upload it; expose only bounded,
# sanitized product error/step/phase clues (no config, logs, paths, tokens, raw JSON).
log_index=0
def cmd(args,*,timeout=30,allow=False,tag="command"):
    global log_index
    log_index+=1
    args=[str(x) for x in args]
    try:
        r=subprocess.run(args,cwd=cwd,env=env,stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,
                         stderr=subprocess.PIPE,timeout=timeout,encoding="utf-8",errors="replace")
    except subprocess.TimeoutExpired:
        raise RuntimeError(tag+" exceeded its "+str(timeout)+"s deadline")
    (private/(str(log_index)+"-"+tag+".stdout")).write_text(r.stdout)
    (private/(str(log_index)+"-"+tag+".stderr")).write_text(r.stderr)
    if not allow and r.returncode:
        tail=(r.stderr+" "+r.stdout)[-200000:]
        # Private state and arbitrary console strings intentionally stay off public artifacts.
        codes=sorted(set(re.findall(r"\b(?:E(?:ACCES|EXIST|NOENT|ADDRINUSE|IO|CONNREFUSED|CONNRESET|NOTFOUND|INTEGRITY|TIMEDOUT|RESOLVE|404)|ENOSPC)\b",tail)))
        state["command_failure"]={"step":tag,"returncode":r.returncode,"errno_codes":codes}
        raise RuntimeError(tag+" exited "+str(r.returncode))
    return r
def js(text):
    return json.loads(text.strip())
def running_ready():
    try:
        with urllib.request.urlopen("http://127.0.0.1:%d/readyz"%port,timeout=2) as res: return res.status==200
    except (OSError,urllib.error.URLError,TimeoutError): return False
def accepting():
    try:
        with socket.create_connection(("127.0.0.1",port),timeout=1): return True
    except OSError:return False
def exists(pid):
    try: os.kill(pid,0); return True
    except ProcessLookupError: return False
name="ocproof"+str(os.getpid()); socketname=name
tm=["tmux","-L",socketname,"-f","/dev/null"]
screen=["screen","-c","/dev/null"]
def pane():
    if terminal=="tmux":
        x=cmd(tm+["display-message","-p","-t",name+":0.0","#{pane_dead} #{pane_pid}"],allow=True,tag="tmux-alive")
        return x.returncode==0 and re.fullmatch(r"0 [1-9][0-9]*",x.stdout.strip()) is not None
    x=cmd(screen+["-ls"],allow=True,tag="screen-alive")
    return re.search(r"(?:^|\s)\d+\."+re.escape(name)+r"\s",x.stdout) is not None
def who_listens():
    r=cmd(["/usr/sbin/lsof","-nP","-a","-iTCP:"+str(port),"-sTCP:LISTEN","-t"],allow=True,tag="listeners")
    return sorted(set(int(z) for z in r.stdout.split() if z.isdigit()))
def await_condition(fn,seconds,label):
    end=time.monotonic()+seconds
    while time.monotonic()<end:
        if fn():return
        time.sleep(1)
    raise RuntimeError("timed out: "+label)
def probe(want):
    r=cmd([binpath,"gateway","probe","--port",port,"--timeout","12000","--json"],timeout=30,allow=True,tag="local-probe")
    if r.returncode:return False
    try:q=js(r.stdout)
    except ValueError:return False
    for target in q.get("targets",[]):
        s=target.get("server") or {}
        if (target.get("id")=="localLoopback" and (target.get("connect") or {}).get("ok")
            and s.get("version")==want["version"] and s.get("buildId")==want["build_id"]):
            return True
    return False
def release_status():
    r=cmd([binpath,"update","status","--json","--timeout","40"],timeout=55,allow=True,tag="serving-status")
    if r.returncode:return False
    try:q=js(r.stdout)
    except ValueError:return False
    rel=q.get("releaseStatus") or {}; gw=rel.get("gateway") or {}; selected=rel.get("selectedRelease") or {}
    trial=rel.get("trial") or {}; last=q.get("lastRun") or {}
    state["serving"]={"gateway_kind":gw.get("kind"),"gateway_scope":rel.get("gatewayScope"),"version":gw.get("version"),
                       "build_id":gw.get("buildId"),"selected_version":selected.get("version"),"selected_build":selected.get("build"),
                       "last_run_status":last.get("status"),"trial_phase":trial.get("phase"),"trial_version":trial.get("version")}
    save()
    return (gw.get("kind")=="responding" and rel.get("gatewayScope")=="local" and gw.get("version")==br["version"]
            and gw.get("buildId")==br["build_id"] and selected.get("version")==br["version"] and selected.get("build")==br["build_id"]
            and trial.get("phase")=="committed" and last.get("status")=="succeeded")
closed=False; owner=None
try:
    mark("installing-patched-retirer")
    cmd(["npm","install","--global","--no-audit","--no-fund",a],timeout=1000,tag="ordinary-global-install")
    check(binpath.is_file(),"global openclaw binary missing")
    # The isolated HOME has no pre-existing resident launcher; after installation
    # and before first launch/update, only the normal global npm CLI may own the session.
    check(not (state_dir/"git-install"/"openclaw-launcher.mjs").exists(),"unexpected pre-existing resident launcher")
    start=root/"owner.sh"
    start.write_text("#!/bin/sh\nset -eu\nprintf '%s\\n' \"$$\" > \"$PROOF_OLD_PID_FILE\"\nexec \"$PROOF_GATEWAY\" gateway run --bind loopback --port \"$OPENCLAW_GATEWAY_PORT\"\n")
    start.chmod(0o700)
    if terminal=="tmux":cmd(tm+["new-session","-d","-s",name,"-x","120","-y","35",str(start)],tag="tmux-start")
    else:cmd(screen+["-dmS",name,str(start)],tag="screen-start")
    await_condition(lambda: pane() and running_ready(),200,"old foreground Gateway ready")
    owner=int((root/"owner.pid").read_text().strip());check(exists(owner),"PTY primary command exited")
    await_condition(lambda:probe(ar),100,"old local Gateway serving repaired A build")
    mark("retiring-patched-gateway-serving",owner_pid=owner,listener_pids=who_listens(),actual_build=ar["build_id"])
    begin=time.monotonic()
    mark("independent-cli-update")
    # No --no-restart, no synthetic SIGUSR2, no manual Gateway start, real updater CLI.
    r=cmd([binpath,"update","--yes","--json"],timeout=2000,allow=True,tag="installed-update")
    state["update_exit"]=r.returncode;state["update_elapsed_s"]=round(time.monotonic()-begin,2);save()
    try:
        u=js(r.stdout)
        if isinstance(u,dict):
            state["command_receipt"]={k:u[k] for k in ("status","phase","reason") if k in u and isinstance(u[k],str) and re.fullmatch(r"[\w.:-]{1,96}",u[k])}
            if r.returncode:
                state["failed_steps"]=[{k:s.get(k) for k in ("step","status") if re.fullmatch(r"[\w.:-]{1,96}",str(s.get(k,"")))}
                                       for s in (u.get("steps") or []) if isinstance(s,dict) and s.get("status")=="failed"]
            save()
    except (ValueError,TypeError): pass
    check(r.returncode==0,"installed foreground update CLI returned nonzero")
    check(pane() and exists(owner),"original PTY owner did not survive separate update CLI")
    await_condition(lambda:pane() and running_ready() and release_status(),240,"local selected, serving and succeeded build B")
    check(probe(br),"live RPC did not identify target B")
    mark("target-confirmed",owner_pid=owner,listener_pids=who_listens())
    # Assert continuous service after active confirmation (not just one healthy poll).
    samples=[];begin=time.monotonic()
    for i in range(31):
        ok=pane() and exists(owner) and running_ready()
        samples.append({"second":round(time.monotonic()-begin,2),"ready_http":200 if ok else None})
        state["stable_samples"]=samples;save()
        check(ok,"pane or /readyz failed during stability interval")
        if i!=30:time.sleep(1)
    check(samples[-1]["second"]>=30 and release_status(),"target changed during sustained check")
    mark("sustained-ready",samples=len(samples),span_s=samples[-1]["second"])
    if stop_action=="ctrl-c":cmd(tm+["send-keys","-t",name+":0.0","C-c"],tag="terminal-ctrl-c")
    else:cmd(screen+["-S",name,"-X","quit"],tag="terminal-closed")
    await_condition(lambda:not pane() and not accepting() and not exists(owner),140,"operator stop removed listener, owner and session")
    check(not who_listens(),"listener still owned after shutdown")
    for i in range(4):
        check(not accepting(),"orphan Gateway respawned after terminal closure")
        time.sleep(1)
    mark("operator-stop-verified")
    closed=True;state["result"]="passed";save()
except BaseException as e:
    state["result"]="failed";state["error"]=str(e)[:220].replace(token,"[redacted]");save()
    print("proof failed at",state.get("stage"),":",state["error"],flush=True)
    raise
finally:
    # A failing check must not be hidden by cleanup. Target only our isolated mux server/session.
    if not closed:
        try:
            if terminal=="tmux":cmd(tm+["kill-server"],allow=True,tag="cleanup-mux")
            else:cmd(screen+["-S",name,"-X","quit"],allow=True,tag="cleanup-mux")
        except Exception:pass
    # Hosted job teardown removes any survivors. Do not kill unknown processes by name or port.
    shutil.rmtree(root,ignore_errors=True)
