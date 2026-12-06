/* m2_clean.c -- 전 룰(CC-001~010 + RDL-001~005) 클린 골든
 * 재귀(fact) 포함 -- 분석기 종료 보장(반복 상한 MAX_ITER=100) 대상.
 */
static int helper(int v) {
    return v * 2;
}

int fact(int n) {
    if (n <= 1) {
        return 1;
    }
    return n * fact(n - 1);
}

int sum_to(int n) {
    int total = 0;
    int i;
    for (i = 1; i <= n; i = i + 1) {
        total = total + i;
    }
    return total;
}

int checked_load(int *p) {
    if (p == 0) {
        return -1;
    }
    return *p;
}

int dispatch(int mode, int a, int b) {
    if (mode == 1) {
        return helper(a);
    }
    if (mode == 2) {
        return fact(b);
    }
    return a + b;
}
