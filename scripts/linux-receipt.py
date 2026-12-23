#!/usr/bin/env python3
"""Only an actual upstream root-level lane receipt counts; never recurse into state/sessions."""
import hashlib,json,pathlib,re,sys
rc,private,artifacts,out=sys.argv[1:]
result={"command":"pnpm test:docker:published-upgrade-survivor","exit":int(rc),"found":[]}
paths={pathlib.Path(private)/"summary.json",*(pathlib.Path(artifacts)/"upgrade-survivor").glob("*/summary.json"),*(pathlib.Path(artifacts)/"docker-tests").glob("upgrade-survivor-*/summary.json")}
def safe(s):return isinstance(s,str) and re.fullmatch(r"[-A-Za-z0-9@._:+]{1,120}",s) is not None
for p in sorted(paths):
    if not p.is_file() or p.is_symlink() or p.stat().st_size>16*1024*1024:continue
    try:raw=p.read_bytes();d=json.loads(raw)
    except (OSError,ValueError):continue
    if not isinstance(d,dict) or not isinstance(d.get("baseline"),dict) or not isinstance(d.get("candidate"),dict):continue
    pub={k:d[k] for k in ("scenario","status","installedVersion","candidateInstallMode","updateRestartMode","updateOutcome") if safe(d.get(k))}
    for k,fields in (("baseline",("spec","version")),("candidate",("kind","version"))):
        pub[k]={n:d[k][n] for n in fields if safe(d[k].get(n))}
    if isinstance(d.get("timings"),dict):
        pub["timings"]={k:v for k,v in d["timings"].items() if safe(k) and isinstance(v,(int,float)) and 0<=v<1e10}
    if isinstance(d.get("phases"),list):
        pub["phases"]=[(s.get("phase"),s.get("status")) for s in d["phases"] if isinstance(s,dict) and safe(s.get("phase")) and s.get("status") in ("started","passed","failed")][-140:]
    if not pub["baseline"].get("version") or not pub["candidate"].get("version"):continue
    result["found"].append({"sha256":hashlib.sha256(raw).hexdigest(),"summary":pub})
pathlib.Path(out).write_text(json.dumps(result,indent=2)+"\n")
if not int(rc) and not result["found"]:raise SystemExit("Lane exited zero but no genuine upstream baseline/candidate summary was captured")
