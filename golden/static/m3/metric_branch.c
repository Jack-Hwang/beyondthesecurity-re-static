/* metric golden 2: branches -- if/else, while, switch cases, && and ternary */

int classify(int x)
{
    if (x > 0 && x < 100) {
        return 1;
    } else if (x < 0 || x > 1000) {
        return -1;
    }
    return 0;
}

int loop_sum(int n)
{
    int s = 0;
    int i = 0;
    while (i < n) {
        s = s + i;
        i = i + 1;
    }
    return s;
}

int pick(int mode, int a)
{
    int r = 0;
    switch (mode) {
    case 1:
        r = a;
        break;
    case 2:
    case 3:
        r = a * 2;
        break;
    default:
        r = 0;
        break;
    }
    return r > 0 ? r : -r;
}
