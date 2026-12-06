# beyondthesecurity-re-static

clean-room self SAST (re-static) + dynamic test tool (re-test) — R3_63 pack.

## Quick start
```bash
pip install -e ".[parse,dev]"
python -m re_static.cli check --project golden/sample.proj.yaml
python -m pytest tests/static tests/dynamic -q
```

## Milestones (R3_63 pack)
- M0: skeleton + config + CLI + levels + suppression (DONE)
- M1: frontend + IR + 10 compile checkers + SARIF (DONE)
- re-test M0: xUnit core + verdict verbs + plugins (DONE)
