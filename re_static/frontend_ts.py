"""SA-03 프런트엔드 1단계 -- tree-sitter(tree-sitter-c) 파싱.

계약(R3_63 M1): 누락 노트(매크로 확장 부재 등)를 파일별로 기록. 파서가
ERROR 노드를 내면 해당 파일은 not_checked -- 전체가 파서 실패면
FrontendError(종료 코드 3)로 승격한다.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterator

from re_common.errors import FrontendError


@dataclass
class ParsedFile:
    path: Path
    tree: Any = None            # tree_sitter.Tree (타입 지연 참조)
    notes: list[str] = field(default_factory=list)
    src_bytes: bytes = b""

    def text(self, node: Any) -> str:
        return self.src_bytes[node.start_byte:node.end_byte].decode(
            "utf-8", errors="replace")


def _has_error(node: Any) -> bool:
    if node.type == "ERROR" or node.is_missing:
        return True
    for child in node.children:
        if _has_error(child):
            return True
    return False


def _count_preproc(node: Any) -> int:
    n = 0
    if node.type.startswith("preproc"):
        n += 1
    for child in node.children:
        n += _count_preproc(child)
    return n


def parse_file(path: str | Path) -> ParsedFile:
    """단일 파일 파싱. ERROR 노드 존재 = 프런트엔드 실패(FrontendError)."""
    from tree_sitter import Language, Parser
    import tree_sitter_c

    p = Path(path)
    src = p.read_bytes()
    parser = Parser(Language(tree_sitter_c.language()))
    tree = parser.parse(src)
    pf = ParsedFile(path=p, tree=tree, src_bytes=src)
    if _has_error(tree.root_node):
        raise FrontendError(
            f"파싱 실패(ERROR 노드): {p.name} (매크로 확장 부재 등)",
            files_not_checked=[p.name])
    preproc = _count_preproc(tree.root_node)
    if preproc > 0:
        pf.notes.append(f"전처리 노드 {preproc}개 -- 매크로 확장 부재(누락 노트)")
    return pf


def parse_all(paths: list[Path]) -> tuple[list[ParsedFile], list[str]]:
    """전수 파싱. 개별 실패는 not_checked 목록으로 수집 -- 전부 실패 시
    FrontendError 승격(종료 코드 3 계약)."""
    parsed: list[ParsedFile] = []
    not_checked: list[str] = []
    for p in sorted(paths, key=lambda x: str(x)):
        try:
            parsed.append(parse_file(p))
        except FrontendError:
            not_checked.append(Path(p).name)
    if parsed and not_checked:
        # 부분 실패: 성공분만 분석하고 not_checked 를 정직 노출한다
        return parsed, not_checked
    if not parsed:
        raise FrontendError("모든 파일 파싱 실패",
                            files_not_checked=not_checked)
    return parsed, not_checked


def walk(node: Any) -> Iterator[Any]:
    """깊이 우선 순회(결정적: children 순)."""
    yield node
    for child in node.children:
        yield from walk(child)
