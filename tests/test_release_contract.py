from pathlib import Path

try:
    import tomllib
except ModuleNotFoundError:  # pragma: no cover - exercised on Python 3.10
    import tomli as tomllib

from click.testing import CliRunner

from chatserve.cli import main

ROOT = Path(__file__).resolve().parents[1]


def _text_blocks(path: Path) -> list[str]:
    text = path.read_text(encoding="utf-8")
    return [chunk.split("```", 1)[0].rstrip() for chunk in text.split("```text\n")[1:]]


def test_package_metadata_uses_current_bounded_runtime():
    metadata = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    project = metadata["project"]

    assert project["scripts"] == {"chatserve": "chatserve.cli:main"}
    assert set(project["dependencies"]) == {
        "click>=8.0,<9.0",
        "chatstyle>=0.2.0,<0.3.0",
        "chatenv>=0.2.15,<0.3.0",
        "chatlogin[web]>=0.2.2,<0.3",
        "uvicorn>=0.30,<1",
        "bcrypt>=4.2,<6",
    }
    assert project["entry-points"]["chatenv.configs"]["chatserve"] == "chatserve.config"
    assert (
        "tomli>=2.0,<3.0; python_version < '3.11'"
        in project["optional-dependencies"]["dev"]
    )
    assert project["urls"] == {
        "Homepage": "https://github.com/ChatArch/ChatServe",
        "Repository": "https://github.com/ChatArch/ChatServe",
        "Documentation": "https://arch.gh.wzhecnu.cn/ChatServe/",
    }
    assert "mkdocs-material>=9.5,<9.7" in project["optional-dependencies"]["docs"]
    assert "mkdocs-static-i18n>=1.2,<2.0" in project["optional-dependencies"]["docs"]


def test_bilingual_cli_tree_docs_match_registered_outputs():
    full = CliRunner().invoke(main, ["--tree"])
    brief = CliRunner().invoke(main, ["--tree-brief"])

    assert full.exit_code == 0, full.output
    assert brief.exit_code == 0, brief.output
    expected = [full.output.rstrip(), brief.output.rstrip()]
    for path in (ROOT / "docs" / "cli-tree.md", ROOT / "docs" / "cli-tree.en.md"):
        assert _text_blocks(path)[:2] == expected


def test_public_docs_expose_full_and_brief_tree_commands():
    checked = [
        ROOT / "README.md",
        ROOT / "README.en.md",
        ROOT / "docs" / "index.md",
        ROOT / "docs" / "index.en.md",
        ROOT / "docs" / "cli-tree.md",
        ROOT / "docs" / "cli-tree.en.md",
    ]
    for path in checked:
        text = path.read_text(encoding="utf-8")
        assert "chatserve --tree" in text, path
        assert "chatserve --tree-brief" in text, path


def test_ci_checks_supported_pythons_cli_distributions_and_docs():
    workflow = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")

    assert 'python-version: ["3.10", "3.11", "3.12"]' in workflow
    assert "chatserve --version" in workflow
    assert "chatserve --tree" in workflow
    assert "chatserve --tree-brief" in workflow
    assert "python -m build" in workflow
    assert "python -m twine check dist/*" in workflow
    assert '"$RUNNER_TEMP/chatserve-wheel/bin/python" -m pip install dist/*.whl' in workflow
    assert "mkdocs build --strict" in workflow


def test_publish_workflow_is_tag_only_oidc_and_default_branch_guarded():
    workflow = (ROOT / ".github" / "workflows" / "publish.yml").read_text(
        encoding="utf-8"
    )

    assert "tags:" in workflow
    assert "branches:" not in workflow
    assert "workflow_dispatch" not in workflow
    assert "id-token: write" in workflow
    assert "pypa/gh-action-pypi-publish@release/v1" in workflow
    assert "git fetch --no-tags origin master:refs/remotes/origin/master" in workflow
    assert 'git merge-base --is-ancestor "${GITHUB_SHA}" refs/remotes/origin/master' in workflow
    assert "Create release tag" not in workflow


def test_docs_configuration_and_preview_use_the_chatarch_site_url():
    config = (ROOT / "mkdocs.yml").read_text(encoding="utf-8")
    preview = (ROOT / ".github" / "workflows" / "preview.yaml").read_text(
        encoding="utf-8"
    )

    assert "site_url: https://arch.gh.wzhecnu.cn/ChatServe/" in config
    assert "repo_url: https://github.com/ChatArch/ChatServe" in config
    assert "cli-tree.md" in config
    assert "i18n:" in config
    assert "CHATARCH_PREVIEW_URL" in preview
    assert "site_url=$(python" in preview
    assert "github.io" not in preview
    assert "site/" in (ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()
