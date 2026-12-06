/* m2_dead_store.c -- RDL-003 위반/통과 골든
 * 위반: 읽기 전 재할당, 끝까지 미사용 할당 / 통과: 정상 할당-사용 흐름
 * 참고: 위반 위치는 '죽은 저장'이 발생한 첫 번째 쓰기(덮어써지거나 버려진 값).
 */
int overwrite_without_read(int base) {
    int value = base;
    value = base + 1;
    return value;
}

int assigned_never_used(int base) {
    int orphan = base + 2;
    return base;
}

int assign_then_use(int base) {
    int value = base + 3;
    return value;
}

int reassigned_after_read(int base) {
    int value = base;
    int doubled = value * 2;
    value = doubled + 1;
    return value;
}

int compound_read_ok(int base) {
    int total = base;
    total += 4;
    return total;
}
