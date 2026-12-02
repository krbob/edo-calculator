#!/usr/bin/env python3
"""Verify a catalog-only PR, merge it through branch protection, then publish via CI."""

import argparse
import json
import re
import subprocess
import time

BRANCH = "automation/edo-catalog"
CATALOG = "src/main/resources/web/series.json"


def gh(*args):
    return subprocess.check_output(["gh", *args], text=True)


def watch(run_id):
    subprocess.run(["gh", "run", "watch", str(run_id), "--exit-status", "--interval", "10"],
                   check=True, timeout=900)


def wait_for_pr_ci(number, sha):
    endpoint = f"repos/{{owner}}/{{repo}}/actions/workflows/ci.yml/runs?event=pull_request&head_sha={sha}"
    for _ in range(30):
        for run in json.loads(gh("api", endpoint))["workflow_runs"]:
            if not any(pr["number"] == number for pr in run["pull_requests"]):
                continue
            if run["conclusion"] == "action_required":
                raise RuntimeError(f"PR #{number} needs workflow approval. Open the PR and select "
                                   f"'Approve workflows to run'. CI: {run['html_url']}")
            print(f"Waiting for PR #{number} CI at {sha}: {run['html_url']}", flush=True)
            watch(run["id"])
            return
        time.sleep(2)
    raise RuntimeError(f"No pull_request CI run found for PR #{number} at {sha}.")


def main_runs():
    return json.loads(gh("run", "list", "--workflow", "ci.yml", "--branch", "main",
                         "--event", "workflow_dispatch", "--limit", "30", "--json", "databaseId,headSha"))


def publish_image(sha):
    previous = {run["databaseId"] for run in main_runs()}
    # Merges made with GITHUB_TOKEN do not trigger the push workflow on main.
    gh("workflow", "run", "ci.yml", "--ref", "main")
    for _ in range(30):
        for run in main_runs():
            if run["databaseId"] not in previous and run["headSha"] == sha:
                print(f"Waiting for publication run {run['databaseId']} on main ({sha}).", flush=True)
                watch(run["databaseId"])
                return
        time.sleep(2)
    raise RuntimeError(f"No dispatched CI run found for main at {sha}.")


def validate_pr(pr, sha):
    if (pr["state"] != "OPEN" or pr["baseRefName"] != "main" or pr["headRefName"] != BRANCH
            or pr["headRefOid"] != sha or pr["isCrossRepository"]
            or [file["path"] for file in pr["files"]] != [CATALOG]):
        raise RuntimeError("Refusing to merge: expected the unchanged catalog-only PR from the automation branch.")


def publish(number, sha):
    fields = "state,baseRefName,headRefName,headRefOid,isCrossRepository,files"
    validate_pr(json.loads(gh("pr", "view", str(number), "--json", fields)), sha)
    wait_for_pr_ci(number, sha)
    validate_pr(json.loads(gh("pr", "view", str(number), "--json", fields)), sha)
    gh("pr", "merge", str(number), "--squash", "--match-head-commit", sha)
    merged = json.loads(gh("pr", "view", str(number), "--json", "state,mergeCommit"))
    if merged["state"] != "MERGED":
        raise RuntimeError("Catalog PR was not merged; image publication was not requested.")
    publish_image(merged["mergeCommit"]["oid"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pr", type=int, required=True)
    parser.add_argument("--sha", required=True)
    args = parser.parse_args()
    if args.pr <= 0 or not re.fullmatch(r"[0-9a-f]{40}", args.sha):
        parser.error("Expected a positive PR number and a full commit SHA")
    publish(args.pr, args.sha)


if __name__ == "__main__":
    main()
