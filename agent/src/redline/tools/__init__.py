"""Commands beyond bug review: describe, ask, improve, docs, changelog.

Every tool gets the same inputs as the review (the PR's diff plus related code
found with tree-sitter) and returns a typed result that a formatter turns into
GitHub markdown.
"""

from dataclasses import dataclass

from redline.core.diff import FileDiff
from redline.core.review import build_user_prompt


@dataclass
class PRContext:
    title: str
    body: str
    files: list[FileDiff]
    context: str | None
    extra_instructions: str = ""

    def messages(self, system: str, task: str = "") -> list[dict]:
        header = f"## Pull request\nTitle: {self.title}\n\n{(self.body or '(no description)').strip()[:3000]}\n\n"
        if self.extra_instructions:
            system += f"\n\nRepository guidance from the maintainers:\n{self.extra_instructions}"
        user = header + build_user_prompt(self.files, self.context)
        if task:
            user += f"\n\n## Task\n{task}"
        return [{"role": "system", "content": system}, {"role": "user", "content": user}]
