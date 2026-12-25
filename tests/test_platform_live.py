"""The platform's functions on a running local Supabase (docs/platform.md).

scripts/platform.sh            # in another terminal
PLATFORM_LIVE=1 pytest tests/test_platform_live.py
"""

import json
import os
import shutil
import subprocess
import urllib.error
import uuid
from pathlib import Path

import pytest

from annotation.codebook import LABELS
from scripts import model_worker
from scripts.platform_demo import CONSENT, MIDDLE_BAD, Api, Typist, person

pytestmark = pytest.mark.skipif(
    not os.environ.get("PLATFORM_LIVE"), reason="needs a running local Supabase"
)
CLI = Path(__file__).parents[1] / ".tools" / "bin" / "supabase"


@pytest.fixture(scope="module")
def stack():
    cli = str(CLI) if CLI.exists() else shutil.which("supabase")
    out = subprocess.run([cli, "status", "-o", "json"], capture_output=True, text=True, check=True)
    s = json.loads(out.stdout)
    assert s["API_URL"].startswith("http://127.0.0.1:")
    return s["API_URL"], s["PUBLISHABLE_KEY"], Api(s["API_URL"], s["SECRET_KEY"])


@pytest.fixture(scope="module")
def world(stack):
    """An administrator, an instructor with a course, and two students. Removed afterwards."""
    url, key, server = stack
    tag = uuid.uuid4().hex[:8]
    ids = []

    def new(name, role="student"):
        api, id_ = person(server, url, key, f"{name}-{tag}@demo.test", name, role)
        ids.append(id_)
        return api

    admin, teacher = new("admin", "admin"), new("teacher", "instructor")
    course = teacher.insert("courses", {"name": f"Test {tag}"})
    task = teacher.insert(
        "assignments",
        {"course_id": course["id"], "title": "T", "starter_code": "", "published": True},
    )
    students = [new("one"), new("two")]
    for s in students:
        s.rpc("join_course", p_code=course["join_code"])
    before = next(m["id"] for m in admin.rpc("admin_models")["models"] if m["active"])
    yield admin, teacher, students, task, tag
    admin.rpc("admin_activate_model", p_id=before)
    for m in admin.rpc("admin_models")["models"]:
        if tag in m["name"]:
            admin.rpc("admin_delete_model", p_id=m["id"])
    for id_ in ids[2:]:  # the students, with their sessions
        server("DELETE", f"/auth/v1/admin/users/{id_}")
    server("DELETE", f"/rest/v1/courses?id=eq.{course['id']}")
    for id_ in ids[:2]:
        server("DELETE", f"/auth/v1/admin/users/{id_}")


class FakeLlm:
    def label_probs(self, messages):
        assert [m["role"] for m in messages] == ["system", "user"]
        return {label: 0.93 if label == "int_division" else 0.01 for label in LABELS}

    def ask(self, messages):
        return "What kind of number is len(marks) / 2?"


def test_a_model_without_an_address(stack, world):
    url = stack[0]
    admin, teacher, (one, two), task, tag = world
    with pytest.raises(SystemExit, match="no_consent"):
        one.rpc("start_session", p_assignment=task["id"])
    one.rpc("give_consent", p_version=CONSENT)

    model = admin.rpc(
        "admin_save_model", p_id=None, p_name=f"Queue {tag}", p_kind="queue", p_base_url="",
        p_model_name="", p_threshold=0.75, p_secret=None,
    )  # fmt: skip
    key = admin.rpc("admin_create_key", p_model=model, p_name="test")
    functions = f"{url}/functions/v1/model-api"
    with pytest.raises(urllib.error.HTTPError, match="401"):
        model_worker.Api(functions, "cpk_wrong")("GET", "/model")
    api = model_worker.Api(functions, key)
    assert api("GET", "/model")["active"] is False
    admin.rpc("admin_activate_model", p_id=model)

    work = Typist(one, task, 10)
    work.write(MIDDLE_BAD)
    work.run("TypeError")
    work.wait(50_000)
    (d,) = work.detections
    assert (d["status"], d["detector"]) == ("waiting", "int_division")
    assert one.rpc("open_hints") == []
    # Somebody else's session is not reachable, and neither is the server's side of the gateway.
    with pytest.raises(SystemExit, match="unauthorized"):
        two("POST", "/functions/v1/gateway", {"session_id": work.id, "candidates": []})
    with pytest.raises(SystemExit, match="permission denied"):
        two.rpc("gateway_detections", p_session=work.id)

    assert api("GET", "/model")["waiting"] >= 1
    while model_worker.work(api, FakeLlm(), 8):
        pass
    work.refresh()
    (d,) = work.detections
    assert (d["status"], d["label"], d["flagged"]) == ("answered", "int_division", True)
    assert d["model"] == f"Queue {tag}"
    work.wait(20_000)
    (hint,) = one.rpc("open_hints")
    assert (hint["label"], hint["level"]) == ("int_division", 1)

    (cell,) = teacher.rpc("course_dashboard", p_course=task["course_id"])["cells"][:1]
    assert "int_division" in json.dumps(cell)
    assert one.rpc("withdraw_consent") == 1
    assert teacher.rpc("course_dashboard", p_course=task["course_id"])["students"] == 0


def test_an_address_that_does_not_answer(world):
    admin, _, (_, two), task, tag = world
    two.rpc("give_consent", p_version=CONSENT)
    model = admin.rpc(
        "admin_save_model", p_id=None, p_name=f"Down {tag}", p_kind="vllm",
        p_base_url="http://host.docker.internal:9/v1", p_model_name="m", p_threshold=0.75,
        p_secret="not-a-real-key",
    )  # fmt: skip
    assert "not-a-real-key" not in json.dumps(admin.rpc("admin_models"))
    test = admin("POST", "/functions/v1/gateway", {"test_model": model})
    assert test["ok"] is False and "no answer" in test["error"]
    with pytest.raises(SystemExit, match="unauthorized"):  # only for administrators
        two("POST", "/functions/v1/gateway", {"test_model": model})
    admin.rpc("admin_activate_model", p_id=model)
    work = Typist(two, task, 10)
    work.write(MIDDLE_BAD)
    work.wait(50_000)
    assert [d["status"] for d in work.detections] == ["waiting"]  # asked again later
    (m,) = [m for m in admin.rpc("admin_models")["models"] if m["id"] == model]
    assert m["has_secret"] and "no answer" in m["last_error"]
