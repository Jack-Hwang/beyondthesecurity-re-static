"""M0 인수시험: 설정 로더·CLI·결정론·억제·종료 코드."""
import json
import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))


def test_config_load_minimal():
    from re_common.config import load_config
    cfg = load_config(ROOT / "golden" / "sample.proj.yaml")
    assert cfg.project.name == "sample-minimal"
    assert cfg.analysis.level == "L0"
    assert cfg.output.format_version == "2.1.0"


def test_config_missing_file():
    from re_common.errors import ConfigError
    from re_common.config import load_config
    with pytest.raises(ConfigError, match="설정 파일이 없다"):
        load_config(ROOT / "nonexistent.yaml")


def test_config_unknown_key():
    import tempfile
    from re_common.errors import ConfigError
    from re_common.config import load_config
    with tempfile.NamedTemporaryFile("w", suffix=".yaml",
                                     delete=False) as f:
        f.write("project: {name: x, bad_key: 1}\n")
        f.flush()
        with pytest.raises(ConfigError, match="알 수 없는 키"):
            load_config(f.name)


def test_config_bad_level():
    import tempfile
    from re_common.errors import ConfigError
    from re_common.config import load_config
    with tempfile.NamedTemporaryFile("w", suffix=".yaml",
                                     delete=False) as f:
        f.write("analysis: {level: L99}\n")
        f.flush()
        with pytest.raises(ConfigError, match="level"):
            load_config(f.name)


def test_cli_check_exit_0():
    from re_static.cli import main
    rc = main(["check", "--project",
               str(ROOT / "golden" / "sample.proj.yaml")])
    assert rc == 0


def test_cli_missing_glob_exit_2():
    import tempfile
    from re_static.cli import main
    cfg_file = tempfile.mktemp(suffix=".yaml")
    Path(cfg_file).write_text(
        "project: {name: x, root: '.', sources: ['nonexistent/**/*.c']}\n"
        "output: {sarif: /tmp/x.sarif, sqlite: /tmp/x.db}\n",
        encoding="utf-8")
    rc = main(["check", "--project", cfg_file])
    assert rc == 2
    os.unlink(cfg_file)


def test_cli_rules_exit_0():
    from re_static.cli import main
    rc = main(["rules"])
    assert rc == 0


def test_sarif_deterministic_2_runs():
    from re_static.cli import main
    sarif_path = ROOT / "golden" / "out.sarif.json"
    rc1 = main(["check", "--project",
                str(ROOT / "golden" / "sample.proj.yaml")])
    assert rc1 == 0
    bytes1 = sarif_path.read_bytes()
    rc2 = main(["check", "--project",
                str(ROOT / "golden" / "sample.proj.yaml")])
    assert rc2 == 0
    bytes2 = sarif_path.read_bytes()
    assert bytes1 == bytes2, "2회 실행 SARIF 바이트 동일 계약 위반"


def test_sarif_structure():
    sarif_path = ROOT / "golden" / "out.sarif.json"
    doc = json.loads(sarif_path.read_text(encoding="utf-8"))
    assert doc["version"] == "2.1.0"
    assert "$schema" in doc
    assert isinstance(doc["runs"], list)
    for run in doc["runs"]:
        assert run["tool"]["driver"]["name"] == "re-static"
        assert isinstance(run.get("results", []), list)
