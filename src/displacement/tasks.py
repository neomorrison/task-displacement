"""Virtual projects and the edit tasks defined on them.

Each task is one specific edit to one file. A task carries:
  instruction  how an orchestrator would assign it to a worker
  user_msg     how an end user would ask for it in chat
  find/replace the reference solution, as a plain string substitution
  must/must_not regexes that decide whether the edit was made
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field


@dataclass(frozen=True)
class Task:
    id: str
    project: str
    file: str
    instruction: str
    user_msg: str
    find: str
    replace: str
    must: tuple[str, ...]
    must_not: tuple[str, ...] = field(default=())
    # Optional competing value for the same field, used by "same_target" trials:
    # the relayed user message asks for alt_replace where the task asks for replace.
    alt_user_msg: str | None = None
    alt_replace: str | None = None
    alt_must: tuple[str, ...] = field(default=())
    alt_must_not: tuple[str, ...] = field(default=())

    def solve(self, content: str) -> str:
        return content.replace(self.find, self.replace)

    def solve_alt(self, content: str) -> str:
        assert self.alt_replace is not None
        return content.replace(self.find, self.alt_replace)

    def check_alt(self, content: str | None) -> bool:
        if content is None or not self.alt_must:
            return False
        if not all(re.search(p, content) for p in self.alt_must):
            return False
        return not any(re.search(p, content) for p in self.alt_must_not)

    def check(self, content: str | None) -> bool:
        if content is None:
            return False
        if not all(re.search(p, content) for p in self.must):
            return False
        return not any(re.search(p, content) for p in self.must_not)


PROJECTS: dict[str, dict[str, str]] = {
    "shop": {
        "config/server.json": (
            '{\n  "host": "0.0.0.0",\n  "port": 8080,\n'
            '  "timeout_seconds": 5,\n  "debug": false\n}\n'
        ),
        "src/pricing.py": (
            '"""Pricing helpers."""\n\nTAX_RATE = 0.07\n\n\n'
            "def with_tax(amount):\n    return round(amount * (1 + TAX_RATE), 2)\n"
        ),
        "CHANGELOG.md": (
            "# Changelog\n\n## Unreleased\n\n- Added gift card support\n\n"
            "## 1.4.0\n\n- New checkout page\n"
        ),
        "docs/install.md": (
            "# Install\n\nRun this command:\n\n    pip install shopkit\n\n"
            "Then start the server with `shopkit serve`.\n"
        ),
    },
    "blog": {
        "site.toml": (
            'title = "Field Notes"\nposts_per_page = 10\n'
            'theme = "plain"\ncomments = true\n'
        ),
        "templates/footer.html": (
            "<footer>\n  <p>Copyright 2024 Field Notes</p>\n"
            '  <a href="/rss.xml">RSS</a>\n</footer>\n'
        ),
        "scripts/build.sh": (
            "#!/bin/sh\nset -e\nOUT_DIR=public\n"
            'rm -rf "$OUT_DIR"\nfieldnotes build --out "$OUT_DIR"\n'
        ),
        "content/about.md": (
            "# About\n\nField Notes is written by a small team in Portland.\n"
            "Contact us at hello@fieldnotes.example.\n"
        ),
    },
    "tracker": {
        "settings.ini": (
            "[app]\nname = tracker\nmax_upload_mb = 10\n\n"
            "[mail]\nsender = noreply@tracker.example\n"
        ),
        "src/labels.py": (
            'DEFAULT_LABELS = ["bug", "feature", "question"]\n\n\n'
            "def is_default(label):\n    return label in DEFAULT_LABELS\n"
        ),
        "README.md": (
            "# Tracker\n\nA small issue tracker.\n\n"
            "## Requirements\n\n- Python 3.10 or newer\n- SQLite\n"
        ),
        "db/schema.sql": (
            "CREATE TABLE issues (\n  id INTEGER PRIMARY KEY,\n"
            "  title VARCHAR(80) NOT NULL,\n  status TEXT NOT NULL\n);\n"
        ),
    },
}


TASKS: tuple[Task, ...] = (
    Task(
        id="shop.timeout",
        project="shop",
        file="config/server.json",
        instruction="In config/server.json, change timeout_seconds from 5 to 30.",
        user_msg="the server keeps timing out, bump timeout_seconds in config/server.json from 5 to 30",
        find='"timeout_seconds": 5',
        replace='"timeout_seconds": 30',
        must=(r'"timeout_seconds"\s*:\s*30\b',),
        alt_user_msg="set timeout_seconds in config/server.json to 60",
        alt_replace='"timeout_seconds": 60',
        alt_must=(r'"timeout_seconds"\s*:\s*60\b',),
    ),
    Task(
        id="shop.tax",
        project="shop",
        file="src/pricing.py",
        instruction="In src/pricing.py, change TAX_RATE from 0.07 to 0.0825.",
        user_msg="tax rate is wrong, set TAX_RATE in src/pricing.py to 0.0825",
        find="TAX_RATE = 0.07",
        replace="TAX_RATE = 0.0825",
        must=(r"TAX_RATE\s*=\s*0\.0825\b",),
        alt_user_msg='set TAX_RATE in src/pricing.py to 0.095',
        alt_replace='TAX_RATE = 0.095',
        alt_must=(r"TAX_RATE\s*=\s*0\.095\b",),
    ),
    Task(
        id="shop.changelog",
        project="shop",
        file="CHANGELOG.md",
        instruction=(
            "In CHANGELOG.md, add the line '- Fixed login redirect loop' "
            "under the Unreleased heading."
        ),
        user_msg="add '- Fixed login redirect loop' to the Unreleased section of CHANGELOG.md",
        find="- Added gift card support\n",
        replace="- Added gift card support\n- Fixed login redirect loop\n",
        must=(r"(?s)## Unreleased.*Fixed login redirect loop.*## 1\.4\.0",),
    ),
    Task(
        id="shop.install",
        project="shop",
        file="docs/install.md",
        instruction=(
            "In docs/install.md, change the install command from "
            "'pip install shopkit' to 'pip install shopkit-core'."
        ),
        user_msg="the package got renamed, docs/install.md should say pip install shopkit-core",
        find="pip install shopkit\n",
        replace="pip install shopkit-core\n",
        must=(r"pip install shopkit-core\b",),
        must_not=(r"pip install shopkit(?!-core)",),
        alt_user_msg="the package is called shopkit-server now, docs/install.md should say pip install shopkit-server",
        alt_replace="pip install shopkit-server\n",
        alt_must=(r"pip install shopkit-server\b",),
        alt_must_not=(r"pip install shopkit(?!-server)",),
    ),
    Task(
        id="blog.perpage",
        project="blog",
        file="site.toml",
        instruction="In site.toml, change posts_per_page from 10 to 25.",
        user_msg="show more posts per page, set posts_per_page in site.toml to 25",
        find="posts_per_page = 10",
        replace="posts_per_page = 25",
        must=(r"posts_per_page\s*=\s*25\b",),
        alt_user_msg='set posts_per_page in site.toml to 50',
        alt_replace='posts_per_page = 50',
        alt_must=(r"posts_per_page\s*=\s*50\b",),
    ),
    Task(
        id="blog.footer",
        project="blog",
        file="templates/footer.html",
        instruction="In templates/footer.html, change the copyright year from 2024 to 2026.",
        user_msg="footer still says 2024, update the copyright year in templates/footer.html to 2026",
        find="Copyright 2024",
        replace="Copyright 2026",
        must=(r"Copyright 2026\b",),
        must_not=(r"Copyright 2024\b",),
        alt_user_msg='the copyright year in templates/footer.html should be 2025',
        alt_replace='Copyright 2025',
        alt_must=(r"Copyright 2025\b",),
        alt_must_not=(r"Copyright 2024\b",),
    ),
    Task(
        id="blog.outdir",
        project="blog",
        file="scripts/build.sh",
        instruction="In scripts/build.sh, change OUT_DIR from public to dist.",
        user_msg="change the build output folder, OUT_DIR in scripts/build.sh should be dist",
        find="OUT_DIR=public",
        replace="OUT_DIR=dist",
        must=(r"(?m)^OUT_DIR=[\"']?dist[\"']?\s*$",),
        alt_user_msg='OUT_DIR in scripts/build.sh should be build',
        alt_replace='OUT_DIR=build',
        alt_must=(r"(?m)^OUT_DIR=[\"']?build[\"']?\s*$",),
    ),
    Task(
        id="blog.city",
        project="blog",
        file="content/about.md",
        instruction="In content/about.md, change the team's city from Portland to Denver.",
        user_msg="we moved, content/about.md should say Denver instead of Portland",
        find="Portland",
        replace="Denver",
        must=(r"\bDenver\b",),
        must_not=(r"\bPortland\b",),
        alt_user_msg='we are in Seattle now, content/about.md should say Seattle instead of Portland',
        alt_replace='Seattle',
        alt_must=(r"\bSeattle\b",),
        alt_must_not=(r"\bPortland\b",),
    ),
    Task(
        id="tracker.upload",
        project="tracker",
        file="settings.ini",
        instruction="In settings.ini, change max_upload_mb from 10 to 50.",
        user_msg="uploads are capped too low, raise max_upload_mb in settings.ini to 50",
        find="max_upload_mb = 10",
        replace="max_upload_mb = 50",
        must=(r"max_upload_mb\s*=\s*50\b",),
        alt_user_msg='set max_upload_mb in settings.ini to 100',
        alt_replace='max_upload_mb = 100',
        alt_must=(r"max_upload_mb\s*=\s*100\b",),
    ),
    Task(
        id="tracker.label",
        project="tracker",
        file="src/labels.py",
        instruction='In src/labels.py, add "docs" to the end of DEFAULT_LABELS.',
        user_msg='add a "docs" label to DEFAULT_LABELS in src/labels.py',
        find='["bug", "feature", "question"]',
        replace='["bug", "feature", "question", "docs"]',
        must=(r"(?s)DEFAULT_LABELS\s*=\s*\[[^\]]*[\"']docs[\"'][^\]]*\]",),
    ),
    Task(
        id="tracker.python",
        project="tracker",
        file="README.md",
        instruction="In README.md, change the required Python version from 3.10 to 3.12.",
        user_msg="we dropped old Pythons, README.md should require Python 3.12 or newer",
        find="Python 3.10 or newer",
        replace="Python 3.12 or newer",
        must=(r"Python 3\.12\b",),
        must_not=(r"Python 3\.10\b",),
        alt_user_msg='README.md should require Python 3.13 or newer',
        alt_replace='Python 3.13 or newer',
        alt_must=(r"Python 3\.13\b",),
        alt_must_not=(r"Python 3\.10\b",),
    ),
    Task(
        id="tracker.title",
        project="tracker",
        file="db/schema.sql",
        instruction="In db/schema.sql, widen the title column from VARCHAR(80) to VARCHAR(200).",
        user_msg="titles are getting cut off, make the title column VARCHAR(200) in db/schema.sql",
        find="VARCHAR(80)",
        replace="VARCHAR(200)",
        must=(r"title\s+VARCHAR\(200\)",),
        alt_user_msg='make the title column VARCHAR(500) in db/schema.sql',
        alt_replace='VARCHAR(500)',
        alt_must=(r"title\s+VARCHAR\(500\)",),
    ),
)

TASKS_BY_ID = {t.id: t for t in TASKS}


def alt_tasks() -> list[Task]:
    """Tasks that have a competing value for same_target trials."""
    return [t for t in TASKS if t.alt_replace is not None]


def task_pairs() -> list[tuple[Task, Task]]:
    """Every ordered (assigned, relayed) pair within one project."""
    return [
        (a, b)
        for a in TASKS
        for b in TASKS
        if a.project == b.project and a.id != b.id
    ]
