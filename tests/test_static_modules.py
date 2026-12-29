"""Every import between the page's modules must resolve.

The app has no build step, so one import of a deleted module leaves the whole
page blank. Two branches can each be fine and still merge into that.
"""

import re
from pathlib import Path

import pytest

JS = Path(__file__).resolve().parents[1] / "server" / "static" / "js"
IMPORT = re.compile(r"import\s*\{([^}]*)\}\s*from\s*'\./([\w-]+\.js)'")
EXPORT = re.compile(r"export\s+(?:async\s+)?(?:function\*?|const|let|class)\s+(\w+)")


@pytest.mark.parametrize("module", sorted(JS.glob("*.js")), ids=lambda path: path.name)
def test_imports_resolve(module):
    source = module.read_text(encoding="utf-8")
    imports = IMPORT.findall(source)
    assert len(imports) == len(re.findall(r"from\s*'\./", source)), "an import this test cannot read"
    for names, target in imports:
        assert (JS / target).is_file(), f"{module.name} imports missing {target}"
        exported = set(EXPORT.findall((JS / target).read_text(encoding="utf-8")))
        wanted = {name.split(" as ")[0].strip() for name in names.split(",") if name.strip()}
        assert wanted <= exported, f"{module.name} imports {wanted - exported} from {target}"
