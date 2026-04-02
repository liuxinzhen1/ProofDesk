import json
import re
from pathlib import Path

from app.modules.skill_runtime.schemas import RuntimeSkillDocument


class RuntimeSkillLoader:
    def __init__(self, project_root: Path | None = None):
        self.project_root = project_root or Path(__file__).resolve().parents[3]
        self.skill_root = self.project_root / "runtime_skills"

    def load(self, skill_name: str) -> RuntimeSkillDocument:
        skill_path = self.skill_root / skill_name / "SKILL.md"
        content = skill_path.read_text(encoding="utf-8")
        frontmatter = self._parse_frontmatter(content)
        definition = self._parse_definition(content)
        return RuntimeSkillDocument(
            name=frontmatter.get("name", skill_name),
            description=frontmatter.get("description", ""),
            content=content,
            definition=definition,
        )

    @staticmethod
    def _parse_frontmatter(content: str) -> dict[str, str]:
        match = re.match(r"^---\n(.*?)\n---\n", content, re.DOTALL)
        if not match:
            return {}
        result: dict[str, str] = {}
        for line in match.group(1).splitlines():
            if ":" not in line:
                continue
            key, value = line.split(":", 1)
            result[key.strip()] = value.strip()
        return result

    @staticmethod
    def _parse_definition(content: str) -> dict:
        runtime_match = re.search(r"## RuntimeSpec\s*```json\n(.*?)\n```", content, re.DOTALL)
        if runtime_match:
            return json.loads(runtime_match.group(1))
        matches = re.findall(r"```json\n(.*?)\n```", content, re.DOTALL)
        if not matches:
            raise ValueError("SKILL.md 缺少运行时 JSON 定义")
        return json.loads(matches[-1])
