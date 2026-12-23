#!/usr/bin/env bash
set -euo pipefail
cd "$GITHUB_WORKSPACE/source"
test "$(git rev-parse HEAD)" = "$EXACT_REPAIRED_SHA"
proof="$GITHUB_WORKSPACE/proof/scripts"
mkdir -p "$RUNNER_TEMP/proof-evidence"
# The canonical lane does NOT bump a stable baseline (it only does that for betas).
# Resolve and pin the actual public latest, once. Refuse to claim a downgrade as a pass.
npm view openclaw@latest version --registry=https://registry.npmjs.org/ --json >"$RUNNER_TEMP/proof-evidence/latest-at-start.json"
node --input-type=module <<'JS'
import fs from "node:fs";
import path from "node:path";
import {compareReleaseVersions,parseReleaseVersion} from "./scripts/lib/release-version.mjs";
const dir=path.join(process.env.RUNNER_TEMP,"proof-evidence");
const latest=JSON.parse(fs.readFileSync(path.join(dir,"latest-at-start.json")));
const original=JSON.parse(fs.readFileSync("package.json")).version;
const old=parseReleaseVersion(latest), src=parseReleaseVersion(original);
if(!old||old.channel!=="stable"||!src||src.channel!=="stable") throw Error("Expected a published stable baseline and stable source version; review the fixture");
let candidate=original;
if(compareReleaseVersions(original,latest)!==1){
  const [y,m,p]=old.patch<31 ? [old.year,old.month,old.patch+1] : old.month<12 ? [old.year,old.month+1,1] : [old.year+1,1,1];
  candidate=[y,m,p].join(".");
}
if(compareReleaseVersions(candidate,latest)!==1) throw Error("refusing non-forward survivor comparison");
fs.writeFileSync(path.join(dir,"version-map.json"),JSON.stringify({source_sha:process.env.EXACT_REPAIRED_SHA,original_version:original,
  selector:"openclaw@latest",resolved_baseline:latest,forward_version:candidate,fixture_version_stamp:candidate!==original,
  resolved_at:new Date().toISOString(),change_policy:"only root manifest version, then full official product rebuild"},null,2)+"\n");
JS
export PROOF_FORWARD_VERSION="$(node -p 'require(process.argv[1]).forward_version' "$RUNNER_TEMP/proof-evidence/version-map.json")"
baseline="$(node -p 'require(process.argv[1]).resolved_baseline' "$RUNNER_TEMP/proof-evidence/version-map.json")"
bash "$proof/pack.sh" forward
export OPENCLAW_CURRENT_PACKAGE_TGZ="$RUNNER_TEMP/forward/forward.tgz"
python3 "$proof/package-id.py" "$OPENCLAW_CURRENT_PACKAGE_TGZ" "$RUNNER_TEMP/forward/identity.json" forward "$EXACT_REPAIRED_SHA"
test "$(node -p 'require(process.argv[1]).version' "$RUNNER_TEMP/forward/identity.json")" = "$PROOF_FORWARD_VERSION"
cp "$RUNNER_TEMP/forward/identity.json" "$RUNNER_TEMP/proof-evidence/forward-package.json"
export OPENCLAW_UPGRADE_SURVIVOR_BASELINE_SPECS="openclaw@$baseline" OPENCLAW_UPGRADE_SURVIVOR_SCENARIOS=base
export OPENCLAW_UPGRADE_SURVIVOR_LIVE_OPENAI=0
unset OPENAI_API_KEY ANTHROPIC_API_KEY GH_TOKEN GITHUB_TOKEN OPENCLAW_UPGRADE_SURVIVOR_LIVE_MODELS
export OPENCLAW_UPGRADE_SURVIVOR_ARTIFACT_DIR="$RUNNER_TEMP/private-upgrade-survivor"
set +e
pnpm test:docker:published-upgrade-survivor
rc=$?
set -e
python3 "$proof/linux-receipt.py" "$rc" "$OPENCLAW_UPGRADE_SURVIVOR_ARTIFACT_DIR" "$PWD/.artifacts" "$RUNNER_TEMP/proof-evidence/linux.json"
if [[ "$rc" == 0 ]]; then
  python3 - "$RUNNER_TEMP/proof-evidence/linux.json" "$baseline" "$PROOF_FORWARD_VERSION" <<'PY'
import json,sys
receipts=json.load(open(sys.argv[1]))["found"]
if not any(x["summary"].get("status")=="passed" and x["summary"]["baseline"].get("version")==sys.argv[2] and x["summary"]["candidate"].get("version")==sys.argv[3] and x["summary"].get("installedVersion")==sys.argv[3] for x in receipts):
    raise SystemExit("Native receipt did not confirm the pinned stable baseline and forward installed target; refusing a false green")
PY
fi
exit "$rc"
