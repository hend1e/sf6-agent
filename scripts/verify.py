"""Read-only validation of a deployed Roundlab installation and its saved demo."""

import argparse
import json
from getpass import getpass
from http.cookiejar import CookieJar
from urllib.error import HTTPError
from urllib.request import HTTPCookieProcessor, Request, build_opener


def check(base, username=None):
    client = build_opener(HTTPCookieProcessor(CookieJar()))

    def get(path):
        with client.open(base + path, timeout=12) as response:
            return json.load(response)

    health = get("/health")
    assert health["pgvector"], "pgvector unavailable"
    try:
        get("/api/v1/videos")
    except HTTPError as exc:
        assert exc.code == 401
    else:
        raise AssertionError("A login is required for recordings")
    print("Health and unauthenticated access check passed")
    if not username:
        print("Use --username to check your saved data.")
        return
    login = Request(
        base + "/api/v1/auth/login",
        data=json.dumps({"username": username, "password": getpass("Password: ")}).encode(),
        headers={"Content-Type": "application/json"},
    )
    with client.open(login, timeout=12):
        pass
    try:
        check_library(base, client, get, health)
    finally:
        with client.open(Request(base + "/api/v1/auth/logout", method="POST"), timeout=12):
            pass


def check_library(base, client, get, health):
    videos = get("/api/v1/videos")
    tasks = get("/api/v1/tasks")
    rules = get("/api/v1/rules")
    assert len(rules) >= 8
    print(f"API connected, {health['provider']} / {health['model']}, pgvector {health['pgvector']}")
    print(f"{len(videos)} recordings, {len(tasks)} training plans")
    demo = next(
        (v for v in videos if v["source"] == "demo" and not v["parent_task"] and v["status"] == "done"),
        None,
    )
    if not demo:
        print("No saved demo. Create one from the upload dialog to check playback.")
        return
    path = "/api/v1/videos/" + demo["id"]
    data = get(path)
    assert all(0 <= event["frame"] < data["meta"]["frames"] for event in data["events"])
    assert data["report"]["total"] == len(data["events"])
    with client.open(
        Request(base + path + "/media/play", headers={"Range": "bytes=0-63"}), timeout=12
    ) as video:
        assert video.status == 206 and len(video.read()) == 64
    chat = get(path + "/chat")
    snapshot = get(path + "/export?revision=" + str(data["revision"]))
    assert snapshot["report"] == data["report"] and snapshot["events"] == data["events"]
    assert [t["id"] for t in snapshot["coach_turns"]] == [t["id"] for t in chat]
    assert all(not sim["calibrated"] for sim in snapshot["simulations"])
    for turn in chat:
        for item in turn["answer"]["evidence"]:
            assert any(
                e["frame"] == item["frame"] and e["rule_id"] == item["rule_id"] for e in data["events"]
            )
    print(f"Demo playback and {len(chat)} saved answers verified")
    for plan in tasks:
        if plan["recording_id"] != demo["id"]:
            continue
        for entry in plan["history"]:
            result = get("/api/v1/videos/" + entry["id"])["comparison"]
            assert result["original"] == demo["id"] and result["after"]["score"] == entry["score"]
            if result["delta"] is not None:
                assert result["delta"] == entry["score"] - plan["baseline"]["score"]
            print(
                f"{plan['rule_id']}: {plan['baseline']['score']} -> {entry['score']} ({entry['scored']} decisions)"
            )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("base", nargs="?", default="http://127.0.0.1:3000")
    parser.add_argument("--username")
    args = parser.parse_args()
    check(args.base.rstrip("/"), args.username)
