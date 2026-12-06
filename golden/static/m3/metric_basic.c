/* metric golden 1: straight-line code (no branches, no calls) */
int g_ticks = 0;

int add(int a, int b)
{
    int sum = a + b;
    return sum;
}

void reset(void)
{
    g_ticks = 0;
}
