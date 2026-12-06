/* m2_suspicious_cmp.c -- RDL-005 위반/통과 골든
 * 위반: x == x, x != x / 통과: 서로 다른 변수·상수 비교
 */
int eq_self_bad(int x) {
    return x == x;
}

int ne_self_bad(int x) {
    int r = 0;
    if (x != x) { r = r + 1; }
    return r;
}

int cmp_distinct_ok(int x, int y) {
    return x == y;
}

int cmp_const_ok(int x) {
    return x != 0;
}
