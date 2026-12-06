/* m2_self_assign.c -- RDL-004 위반/통과 골든
 * 위반: x = x / 통과: x = y, x = x + 1 (자기 값 갱신)
 */
int self_assign_bad(int x) {
    x = x;
    return x;
}

int update_from_self_ok(int base) {
    int other = base;
    other = other + 1;
    return other;
}

int cross_assign_ok(int x, int y) {
    x = y;
    return x + y;
}
