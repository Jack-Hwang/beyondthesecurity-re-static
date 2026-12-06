/* m2_null_check.c -- RDL-001 위반/통과 골든
 * 위반: NULL 체크 없는 역참조 3건 / 통과: 체크 후 역참조 4건
 */
struct item { int value; };

int deref_param_unchecked(int *p) {
    return *p;
}

int deref_field_unchecked(struct item *it) {
    return it->value;
}

int deref_subscript_unchecked(int *buf) {
    return buf[0];
}

int deref_after_eq_zero(int *p) {
    if (p == 0) {
        return -1;
    }
    return *p;
}

int deref_after_not_null(struct item *it) {
    if (it != NULL) {
        return it->value;
    }
    return -1;
}

int deref_after_logical_not(int *buf, int n) {
    if (!buf) {
        return -1;
    }
    buf[1] = n;
    return buf[1];
}

int deref_after_bare_cond(int *p) {
    if (p) {
        return *p;
    }
    return 0;
}
