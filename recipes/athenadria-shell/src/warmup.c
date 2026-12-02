#include <stdio.h>

int main(void) {
    unsigned char bytes[] = { 'h', 'i', '/n'};

    FILE *f = fopen("out.txt", "wb");
    fwrite(bytes, 1, sizeof bytes, f);
    fclose(f);
    return 0;
}