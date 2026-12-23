import hashlib,json,re,sys,tarfile,pathlib
tar,out,role,sha=sys.argv[1:]
with tarfile.open(tar,"r:gz") as t:
    manifest=json.load(t.extractfile("package/package.json"))
    build=json.load(t.extractfile("package/dist/build-info.json"))
if not (manifest["name"]=="openclaw" and manifest["version"]==build["version"] and build.get("commit")==sha and build.get("buildId")): raise SystemExit("Packaged manifest/build/source identity disagree")
digest=hashlib.sha256()
with open(tar,"rb") as f:
    for chunk in iter(lambda:f.read(1<<20),b""): digest.update(chunk)
record=dict(role=role,source_sha=sha,version=manifest["version"],build_id=build["buildId"],sha256=digest.hexdigest())
if pathlib.Path(out).exists():
    if json.loads(pathlib.Path(out).read_text())!=record: raise SystemExit("Artifact identity/hash does not match the build receipt")
else:
    pathlib.Path(out).write_text(json.dumps(record,indent=2)+"\n")
print(json.dumps(record))
