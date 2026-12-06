/* metric golden 3: calls and globals */

int g_total = 0;
int g_step = 1;

static int helper(int v)
{
    return v + 1;
}

int compute(int base, int scale)
{
    int h = helper(base);
    g_total = h * scale + g_step;
    return g_total;
}

void run(void)
{
    compute(helper(g_step), g_total);
}
