/*
 * Copyright (C) 2026 The Athenadria Project (Hmjm). GPL-3.0 with attribution; see LICENSE.
 * Originally created by The Athenadria Project.
 */
#include <stdio.h>

int main(void) {
    unsigned char bytes[] = { 'h', 'i', '/n'};

    FILE *f = fopen("out.txt", "wb");
    fwrite(bytes, 1, sizeof bytes, f);
    fclose(f);
    return 0;
}