"""A demo course for the platform on this computer (docs/platform.md).

Started by ``scripts/platform.sh demo``. The students' work is made up: programs are typed letter by
letter on a simulated clock and go through the same functions, detectors and hint ladder as real
work in the browser. It refuses any server that is not on this computer, because these accounts
have a published password.
"""

from __future__ import annotations

import json
import os
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import urlparse

sys.path.insert(0, str(Path(__file__).parents[1] / "frontend" / "platform" / "python"))

from page import Page  # noqa: E402

PASSWORD = "codepulse-demo"  # for all demo accounts, on this computer only
ADMIN = ("admin@demo.test", "Demo Admin")
TEACHER = ("instructor@demo.test", "Demo Instructor")
STUDENTS = [
    ("student1@demo.test", "Amaya Silva"),
    ("student2@demo.test", "Nimal Perera"),
    ("student3@demo.test", "Ishara Fernando"),
    ("student4@demo.test", "Kavin Raj"),
    ("student5@demo.test", "Dilani Jayasuriya"),
    ("student6@demo.test", "Ruwan Bandara"),
]
CONSENT = "platform-2026-12a"

MIDDLE = "The middle mark"
CART = "Shopping carts"
BANK = "A bank account"
ASSIGNMENTS = [
    {
        "title": MIDDLE,
        "instructions": "Print the middle value of a sorted list of marks.\n\n"
        "For [55, 61, 74, 80, 92] your program prints 74.",
        "starter_code": "marks = [55, 61, 74, 80, 92]\n",
    },
    {
        "title": CART,
        "instructions": "Write add_item(item, cart), which adds an item to a cart and returns it. "
        "Without a cart, it starts a new, empty one.\n\nTwo customers must not share a cart.",
        "starter_code": "",
    },
    {
        "title": BANK,
        "instructions": "Write a class Account with deposit(amount) and a balance. Then deposit "
        "50 twice and print the balance.",
        "starter_code": "",
    },
]

START = ASSIGNMENTS[0]["starter_code"]
MIDDLE_BAD = START + "middle = marks[len(marks) / 2]\nprint(middle)\n"
MIDDLE_GOOD = START + "middle = marks[len(marks) // 2]\nprint(middle)\n"
CART_BAD = (
    "def add_item(item, cart=[]):\n    cart.append(item)\n    return cart\n\n"
    'print(add_item("tea"))\nprint(add_item("rice"))\n'
)
CART_GOOD = (
    "def add_item(item, cart=None):\n    if cart is None:\n        cart = []\n"
    '    cart.append(item)\n    return cart\n\nprint(add_item("tea"))\nprint(add_item("rice"))\n'
)
CART_ALIAS = (
    "def add_item(item, cart):\n    cart.append(item)\n    return cart\n\n"
    'first = ["tea"]\nsecond = first\nsecond.append("rice")\nprint(first, second)\n'
)
BANK_BAD = (
    "class Account:\n    def __init__(self):\n        self.balance = 0\n\n"
    "    def deposit(amount):\n        self.balance = self.balance + amount\n\n"
    "a = Account()\na.deposit(50)\na.deposit(50)\nprint(a.balance)\n"
)
BANK_GOOD = BANK_BAD.replace("deposit(amount):", "deposit(self, amount):")

# One line for each piece of work: who, on what, and what happens. A program is typed over the one
# before. A number is that many seconds of small changes (a comment sign, on and off). An error name
# is a run that stops with it, "" is a good run, and True hands the program in. The next hint comes
# after 2 minutes of work with the same pattern; without the pattern it is solved after 5 minutes.
WORK = [
    (0, MIDDLE, [MIDDLE_BAD, "TypeError", 50, MIDDLE_GOOD, "", 340, True]),
    (0, CART, [CART_BAD, "", 60, CART_GOOD, "", 340, True]),
    (0, BANK, [BANK_GOOD, "", True]),
    (1, MIDDLE, [MIDDLE_BAD, "TypeError", 180, "TypeError", 140, "TypeError", 60]),
    (1, CART, [CART_BAD, "", 180, "", 60]),
    (2, MIDDLE, [MIDDLE_GOOD, "", True]),
    (2, CART, [CART_ALIAS, "", 120, "", 40]),
    (3, MIDDLE, [MIDDLE_BAD, "TypeError", 60]),
    (3, BANK, [BANK_BAD, "TypeError", 180, "TypeError", 140, "TypeError", 140, "TypeError", 20]),
    (4, CART, [CART_GOOD, "", True]),
    (4, BANK, [BANK_BAD, "TypeError", 60, BANK_GOOD, "", 340, True]),
]


class Api:
    """Requests as one signed-in person, or as the server."""

    def __init__(self, url: str, key: str, token: str = ""):
        self.url, self.key, self.token = url, key, token

    def __call__(self, method: str, path: str, body: object = None, prefer: str = "") -> object:
        headers = {"apikey": self.key, "Content-Type": "application/json"}
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        elif self.key.startswith("eyJ"):  # an older kind of server key
            headers["Authorization"] = f"Bearer {self.key}"
        if prefer:
            headers["Prefer"] = prefer
        data = None if body is None else json.dumps(body).encode()
        request = urllib.request.Request(self.url + path, data, headers, method=method)
        try:
            with urllib.request.urlopen(request, timeout=60) as r:
                text = r.read()
        except urllib.error.HTTPError as e:
            sys.exit(f"{method} {path}: {e.code} {e.read().decode()[:300]}")
        return json.loads(text) if text else None

    def rpc(self, name: str, **args: object) -> object:
        return self("POST", f"/rest/v1/rpc/{name}", args)

    def insert(self, table: str, row: dict) -> dict:
        return self("POST", f"/rest/v1/{table}", row, "return=representation")[0]


class Typist:
    """One session of made-up work, on a clock of its own that ends about now."""

    def __init__(self, api: Api, assignment: dict, minutes_ago: int):
        self.api, self.assignment = api, assignment
        self.page, self.text, self.unsent, self.last = Page(), "", [], 0
        self.now = self.looked = round(time.time() * 1000) - minutes_ago * 60_000
        self.detections: list[dict] = []
        self.id = api.rpc("start_session", p_assignment=assignment["id"])
        if assignment["starter_code"]:
            self.edit(0, "", assignment["starter_code"], pasted=True)

    def event(self, kind: str, **data: object) -> None:
        self.last += 1
        e = {"id": self.last, "t": self.now, "file": "main.py", "kind": kind, **data}
        self.page.feed(json.dumps([e]))
        self.unsent.append(e)

    def edit(self, at: int, delete: str, insert: str, pasted: bool = False) -> None:
        self.text = self.text[:at] + insert + self.text[at + len(delete) :]
        self.event("edit", offset=at, delete=delete, insert=insert, pasted=pasted)

    def wait(self, ms: int) -> None:
        end = self.now + ms
        while self.looked + 10_000 <= end:
            self.now = self.looked = self.looked + 10_000
            self.look()
        self.now = end

    def write(self, program: str) -> None:
        """Change only what differs, letter by letter."""
        start = 0
        while start < min(len(self.text), len(program)) and self.text[start] == program[start]:
            start += 1
        end = 0
        while end < min(len(self.text), len(program)) - start and self.text[-1 - end] == program[-1 - end]:  # fmt: skip  # noqa: E501
            end += 1
        for i in range(len(self.text) - end - 1, start - 1, -1):
            self.wait(90)
            self.edit(i, self.text[i], "")
        for i in range(start, len(program) - end):
            self.wait(130)
            self.edit(i, "", program[i])

    def run(self, error: str) -> None:
        self.wait(1500)
        self.event("run_start")
        self.now += 200
        self.event("run_end", exit_code=1 if error else 0, error_type=error)

    def send(self) -> None:
        while self.unsent:
            part, self.unsent = self.unsent[:400], self.unsent[400:]
            events = [{k: v for k, v in e.items() if k not in ("id", "file")} for e in part]
            self.api.rpc("store_events", p_session=self.id, p_first=part[0]["id"], p_file="main.py",
                         p_events=events)  # fmt: skip

    def look(self) -> None:
        """What frontend/platform/src/work.ts does every ten seconds."""
        found = json.loads(self.page.look(self.now, json.dumps(self.detections)))["ready"]
        if found:
            self.send()
            self.refresh(found)
        if not self.detections:
            return
        open_ = [
            {**h, "at_ms": h["at_ms"] if h["session_id"] == self.id else None}
            for h in self.api.rpc("open_hints")
        ]
        step = json.loads(self.page.help(self.now, json.dumps(self.detections), json.dumps(open_)))
        if step["resolved"]:
            self.api.rpc("resolve_hints", p_labels=step["resolved"])
        if h := step["hint"]:
            self.api.rpc("give_hint", p_session=self.id, p_detection=h["detection"],
                         p_at_ms=h["at_ms"], p_line=h["line"], p_content=h["content"],
                         p_by_model=h["by_model"])  # fmt: skip

    def refresh(self, found: list | tuple = ()) -> None:
        body = {"session_id": self.id, "candidates": list(found)}
        self.detections = self.api("POST", "/functions/v1/gateway", body)["detections"]

    def play(self, steps: list) -> None:
        for step in steps:
            if step is True:
                self.api.rpc("submit_work", p_assignment=self.assignment["id"], p_code=self.text)
            elif isinstance(step, int):
                for i in range(step // 10):
                    self.wait(10_000)
                    if i % 2:
                        self.edit(len(self.text) - 1, "#", "")
                    else:
                        self.edit(len(self.text), "", "#")
            elif "\n" in step:
                self.write(step)
            else:
                self.run(step)
        self.send()
        self.api(
            "POST", "/rest/v1/drafts", {"assignment_id": self.assignment["id"], "code": self.text}
        )
        self.api.rpc("end_session", p_session=self.id)


def person(
    server: Api, url: str, key: str, email: str, name: str, role: str = "student"
) -> tuple[Api, str]:
    """A new account on this computer, signed in, and its id."""
    body = {"email": email, "password": PASSWORD, "email_confirm": True,
            "user_metadata": {"full_name": name}}  # fmt: skip
    user = server("POST", "/auth/v1/admin/users", body)
    if role != "student":
        server("PATCH", f"/rest/v1/profiles?id=eq.{user['id']}", {"role": role})
    path = "/auth/v1/token?grant_type=password"
    token = Api(url, key)("POST", path, {"email": email, "password": PASSWORD})["access_token"]
    return Api(url, key, token), user["id"]


def main() -> None:
    url = os.environ["SUPABASE_URL"].rstrip("/")
    if urlparse(url).hostname not in ("127.0.0.1", "localhost", "::1"):
        sys.exit("The demo is only for the Supabase on this computer.")
    server = Api(url, os.environ["SUPABASE_SECRET"])

    users = server("GET", "/auth/v1/admin/users?per_page=1000")["users"]
    if any(u["email"] == ADMIN[0] for u in users):
        print("The demo course is already there.")
        return
    key = os.environ["SUPABASE_KEY"]
    person(server, url, key, *ADMIN, "admin")
    teacher, _ = person(server, url, key, *TEACHER, "instructor")
    course = teacher.insert(
        "courses",
        {
            "name": "Introduction to Python (demo)",
            "description": "A made-up course. Its students and their work are not real.",
        },
    )
    tasks = {
        a["title"]: teacher.insert(
            "assignments", {**a, "course_id": course["id"], "published": True}
        )
        for a in ASSIGNMENTS
    }
    students = [person(server, url, key, *s)[0] for s in STUDENTS]
    for s in students:
        s.rpc("join_course", p_code=course["join_code"])
    for s in students[:5]:  # the last one has not decided yet
        s.rpc("give_consent", p_version=CONSENT)
    for i, (who, title, steps) in enumerate(WORK):
        Typist(students[who], tasks[title], 10 * (len(WORK) - i)).play(steps)
    print(f"Made a demo course (code {course['join_code']}). The accounts are in {__file__}.")


if __name__ == "__main__":
    main()
