/* m2_suppressed.c -- 억제 주석 계약 골든
 * 억제는 삭제가 아니라 SARIF suppressions 표기로 남는다.
 * 첫 발견: // re-static: ignore RDL-004 스코프(next) -- suppressions 표기.
 * 둘째 발견: 억제 선언 없음 -- suppressions 없음.
 */
int suppressed_self_assign(int x) {
    // re-static: ignore RDL-004 [intentional identity]
    x = x;
    return x;
}

int unsuppressed_self_assign(int y) {
    y = y;
    return y;
}
