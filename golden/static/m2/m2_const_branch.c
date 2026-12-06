/* m2_const_branch.c -- RDL-002 위반/통과 골든
 * 위반: if(0) then, if(1) else, while(0) 본문 / 통과: 동적 조건
 */
int dynamic_branch(int mode) {
    if (mode == 1) {
        return 10;
    }
    return 20;
}

int const_zero_then(int x) {
    int r = x - 1;
    if (0) { x + 1; }
    return r;
}

int const_one_else(int x) {
    int r = x + 2;
    if (1) { r = r * 2; }
    else { x + 3; }
    return r;
}

int const_while_body(int n) {
    int total = n;
    while (0) { n + 1; }
    return total;
}
