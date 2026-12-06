/* m2_combined.c -- 복합 위반 골든 (5종 룰 전부 + 재귀 함수)
 * 재귀(fib)가 있어도 순회는 CST 단일 패스라 반복 상한(MAX_ITER=100) 내
 * 항상 종료한다(무한 루프 없음 계약).
 */
static int depth = 0;

int fib(int n) {
    if (n < 2) {
        return n;
    }
    return fib(n - 1) + fib(n - 2);
}

int leak(int *p) {
    return *p;
}

int mixed(int x, int y, int *out) {
    int acc = 0;
    int stale = acc;
    stale = y;
    x = x;
    if (x == x) { acc = acc + y; }
    if (0) { y + 1; }
    if (out != 0) {
        acc = acc + 1;
        *out = acc;
    }
    return acc + x + stale;
}
