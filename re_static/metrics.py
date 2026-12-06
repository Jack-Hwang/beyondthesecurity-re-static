"""SA-10 -- 코드 메트릭 수집(결정론).

정의:
- cyclomatic complexity (CC) = 1 + 분기 지점 수. 분기 지점 = if·while·for·do
  문, 값을 가진 case 라벨, && / || (단락 연산), 3항 조건 연산. (McCabe)
  CFG v0(ir_build)는 switch 를 선형 배치하고 단락 연산은 라벨 기록만 하므로,
  분기 지점 계수는 CST 에서 한다 -- CFG 분기 지점 수와 동일한 정의다.
- loc = 함수 정의 노드 시작~끝 줄 수(포함).
- params = parameter_declaration 개수(단일 void 파라미터는 0).
- calls = 함수 본문 안 call_expression 개수(중첩 포함).
- callees = 서로 다른 callee 이름 수.
- 파일 단위: functions = function_definition 수, globals = 파일 스코프
  변수 선언 개수. 프로토타입(function_declarator)·typedef 는 제외하고
  extern 선언은 포함한다(v0 근사 -- 정직 표기).

관계 테이블(계약): metric_func(name, file, metric, value) + 보조
metric_file(file, metric, value). 메트릭 이름은 결정적 순서
("cc","calls","callees","loc","params")로 적재한다.

v0 한계(정직): 중첩 함수·K&R 스타일 정의는 다루지 않는다. 같은 이름의
함수가 파일마다 있으면 name+file 로 구별한다(테이블 키가 아니다).
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from re_static.frontend_ts import ParsedFile

METRIC_ORDER = ("cc", "calls", "callees", "loc", "params")


@dataclass
class FuncMetrics:
    name: str
    file: str
    loc: int
    params: int
    calls: int
    callees: int
    cc: int

    def value(self, metric: str) -> int:
        return {"cc": self.cc, "calls": self.calls, "callees": self.callees,
                "loc": self.loc, "params": self.params}[metric]


@dataclass
class FileMetrics:
    file: str
    functions: int
    globals: int


@dataclass
class MetricsResult:
    funcs: list[FuncMetrics]
    files: list[FileMetrics]


def _text(n: Any) -> str:
    raw: bytes = n.text
    return raw.decode("utf-8", "replace")


def _walk(node: Any) -> Any:
    """frontend_ts.walk 의 타입 완충(미타입 헬퍼 호출 방지)."""
    from re_static.frontend_ts import walk
    fn: Any = walk
    return fn(node)


def _deep(node: Any, target: str) -> list[Any]:
    results: list[Any] = []
    for ch in node.children:
        if ch.type == target:
            results.append(ch)
        results.extend(_deep(ch, target))
    return results


def _fn_declarator(node: Any) -> Any | None:
    """함수 정의의 function_declarator 노드(직접 또는 자식 사슬)."""
    decl = node.child_by_field_name("declarator")
    if decl is None:
        return None
    if decl.type == "function_declarator":
        return decl
    subs = _deep(decl, "function_declarator")
    return subs[0] if subs else None


def _fn_name(node: Any) -> str:
    fd = _fn_declarator(node)
    if fd is not None:
        d2 = fd.child_by_field_name("declarator")
        if d2 is not None:
            if d2.type == "identifier":
                return _text(d2)
            for ident in _deep(d2, "identifier"):
                return _text(ident)
    return "?"


def _param_count(node: Any) -> int:
    fd = _fn_declarator(node)
    if fd is None:
        return 0
    params = fd.child_by_field_name("parameters")
    if params is None:
        return 0
    pd = [c for c in params.children if c.type == "parameter_declaration"]
    if len(pd) == 1 and _text(pd[0]) == "void":
        return 0
    return len(pd)


def _cyclomatic(fn_node: Any) -> int:
    """CC = 1 + 분기 지점 수(if·loop·case·&&·||·3항)."""
    decisions = 0
    for n in _walk(fn_node):
        t = n.type
        if t in ("if_statement", "while_statement", "for_statement",
                 "do_statement", "conditional_expression"):
            decisions += 1
        elif t == "case_statement":
            if n.child_by_field_name("value") is not None:
                decisions += 1
        elif t == "binary_expression":
            for ch in n.children:
                if _text(ch) in ("&&", "||"):
                    decisions += 1
                    break
    return 1 + decisions


def _callee_name(call_node: Any) -> str:
    fn = call_node.child_by_field_name("function")
    return _text(fn) if fn is not None else "?"


def _global_count(root: Any) -> int:
    """파일 스코프 변수 선언 수(프로토타입·typedef 제외, extern 포함)."""
    n = 0
    for child in root.children:
        if child.type != "declaration":
            continue
        if _deep(child, "function_declarator"):
            continue                      # 함수 프로토타입
        inits = [c for c in child.children if c.type == "init_declarator"]
        if inits:
            n += len(inits)               # 초기화 선언 1개당 변수 1개
            continue
        for c in child.children:          # 초기화 없는 선언
            if c.type == "identifier":
                n += 1
            elif c.type in ("pointer_declarator", "array_declarator"):
                n += 1
    return n


def compute_metrics(parsed_files: list[ParsedFile]) -> MetricsResult:
    """파싱된 파일 목록 -> 메트릭(결정적: 파일 정렬 순, 함수 선언 순)."""
    funcs: list[FuncMetrics] = []
    files: list[FileMetrics] = []
    for pf in sorted(parsed_files, key=lambda p: str(p.path)):
        root = pf.tree.root_node
        fname = Path(pf.path).name
        fn_nodes = [n for n in _walk(root) if n.type == "function_definition"]
        for node in fn_nodes:
            calls = _deep(node, "call_expression")
            funcs.append(FuncMetrics(
                name=_fn_name(node), file=fname,
                loc=node.end_point[0] - node.start_point[0] + 1,
                params=_param_count(node),
                calls=len(calls),
                callees=len({_callee_name(c) for c in calls}),
                cc=_cyclomatic(node)))
        files.append(FileMetrics(file=fname, functions=len(fn_nodes),
                                 globals=_global_count(root)))
    return MetricsResult(funcs=funcs, files=files)


def write_metric_tables(db_path: str | Path, result: MetricsResult) -> None:
    """관계 테이블 metric_func(name, file, metric, value) 적재.

    보조로 metric_file(file, metric, value) 에 파일 단위 메트릭을 쌓는다.
    결정론: 메트릭 이름 순서 METRIC_ORDER 고정, 매번 전체 재적재.
    """
    from re_common.storage import Store
    store = Store(db_path)
    store.execute("CREATE TABLE IF NOT EXISTS metric_func ("
                  " name TEXT, file TEXT, metric TEXT, value INTEGER)")
    store.execute("CREATE TABLE IF NOT EXISTS metric_file ("
                  " file TEXT, metric TEXT, value INTEGER)")
    store.execute("DELETE FROM metric_func")
    store.execute("DELETE FROM metric_file")
    for f in result.funcs:
        for m in METRIC_ORDER:
            store.execute("INSERT INTO metric_func VALUES (?,?,?,?)",
                          (f.name, f.file, m, f.value(m)))
    for fm in result.files:
        store.execute("INSERT INTO metric_file VALUES (?,?,?)",
                      (fm.file, "functions", fm.functions))
        store.execute("INSERT INTO metric_file VALUES (?,?,?)",
                      (fm.file, "globals", fm.globals))
    store.close()
