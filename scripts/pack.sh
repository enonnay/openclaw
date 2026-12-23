#!/usr/bin/env bash
set -euo pipefail
cd "$GITHUB_WORKSPACE/source"
[[ "$(git rev-parse HEAD)" == "$EXACT_REPAIRED_SHA" ]]
role="${1:?target, retiring or forward}"; [[ "$role" == target || "$role" == retiring || "$role" == forward ]]
dest="$RUNNER_TEMP/$role"; mkdir -p "$dest"
if [[ "$role" == retiring || "$role" == forward ]]; then
  # The retiring package must execute the SAME repair. Only the root release
  # version changes in this disposable checkout; rebuild instead of hand-editing dist.
  export PROOF_PACKAGE_ROLE="$role"
  node --input-type=commonjs <<'JS'
const fs = require("node:fs"); const p = "package.json"; const raw=fs.readFileSync(p,"utf8");
const original=JSON.parse(raw).version;
if (!/^\d+\.\d+\.\d+$/.test(original)) throw Error("Expected stable calendar source version; explicitly review A/B fixture versions");
const wanted = process.env.PROOF_PACKAGE_ROLE==="retiring" ? original+"-beta.1" : process.env.PROOF_FORWARD_VERSION;
if(!/^\d{4}\.\d+\.\d+(?:-beta\.\d+)?$/.test(wanted||"")) throw Error("invalid fixture version");
fs.writeFileSync(p, raw.replace('"version": "' + original + '"','"version": "' + wanted + '"'));
if(JSON.parse(fs.readFileSync(p)).version!==wanted) throw Error("failed to stamp expected fixture version");
JS
  changed="$(git diff --name-only)"; [[ -z "$changed" || "$changed" == package.json ]]
fi
export GIT_COMMIT="$EXACT_REPAIRED_SHA"
# Exactly the upstream release/Docker packer, not a patched tarball or an npm publish.
node scripts/package-openclaw-for-docker.mjs --source-dir "$PWD" --allow-unreleased-changelog --output-dir "$dest" --output-name "$role.tgz"
python3 "$GITHUB_WORKSPACE/proof/scripts/package-id.py" "$dest/$role.tgz" "$dest/identity.json" "$role" "$EXACT_REPAIRED_SHA"
