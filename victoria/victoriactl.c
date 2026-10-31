/*
 * victoriactl - talk to Victoria's control socket.
 *
 *   victoriactl                 -> status
 *   victoriactl status|json
 *   victoriactl start|stop|restart <service>
 *
 * One request per connection: send the command line, print the reply.
 */
#define _GNU_SOURCE
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include <sys/socket.h>
#include <sys/un.h>

#define SOCK_PATH "/run/victoria/control.sock"

int main(int argc, char **argv) {
    char cmd[256] = {0};
    if (argc < 2) {
        snprintf(cmd, sizeof(cmd), "status");
    } else {
        for (int i = 1; i < argc; i++) {
            if (i > 1) strncat(cmd, " ", sizeof(cmd) - strlen(cmd) - 1);
            strncat(cmd, argv[i], sizeof(cmd) - strlen(cmd) - 1);
        }
    }
    strncat(cmd, "\n", sizeof(cmd) - strlen(cmd) - 1);

    const char *path = getenv("VICTORIA_SOCK");
    if (!path || !*path) path = SOCK_PATH;

    int fd = socket(AF_UNIX, SOCK_STREAM, 0);
    if (fd < 0) { perror("victoriactl: socket"); return 1; }
    struct sockaddr_un a;
    memset(&a, 0, sizeof(a));
    a.sun_family = AF_UNIX;
    snprintf(a.sun_path, sizeof(a.sun_path), "%s", path);
    if (connect(fd, (struct sockaddr *)&a, sizeof(a)) < 0) {
        perror("victoriactl: connect (is Victoria running?)");
        return 1;
    }
    if (write(fd, cmd, strlen(cmd)) < 0) { perror("victoriactl: write"); return 1; }

    char buf[4096];
    ssize_t r;
    while ((r = read(fd, buf, sizeof(buf))) > 0)
        if (write(1, buf, r) < 0) break;
    close(fd);
    return 0;
}
