/*
 * Small CLI over the master's IoTDA code, driven by test_master_iotda_auth.py
 * to compare it with Python (hmac/hashlib and nube/puente/serial_bridge.py).
 *
 *   test_master_iotda_cli creds <device_id> <secret> <unix_seconds>
 *       -> client_id, username, password (one per line)
 *   test_master_iotda_cli wrap   < lines
 *       -> per input line: "<class> <payload>" (class: drop/normal/critical/bulk)
 */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "iotda_proto.h"
#include "offline_queue.h"
#include "uplink_msg.h"

int main(int argc, char **argv)
{
    if (argc == 5 && strcmp(argv[1], "creds") == 0) {
        iotda_creds_t c;
        if (!iotda_build_credentials(argv[2], argv[3], strtoll(argv[4], NULL, 10), &c)) {
            return 2;
        }
        printf("%s\n%s\n%s\n", c.client_id, c.username, c.password);
        return 0;
    }
    if (argc == 2 && strcmp(argv[1], "wrap") == 0) {
        static char line[GLQ_BULK_MAX_LEN];
        static char out[GLQ_BULK_MAX_LEN];
        static const char *names[] = { "drop", "normal", "critical", "bulk" };
        while (fgets(line, sizeof(line), stdin) != NULL) {
            size_t len = strlen(line);
            gl_line_info_t info;
            gl_classify_line(line, len, &info);
            int n = iotda_wrap_message(info.type, line, len, out, sizeof(out));
            printf("%s %s\n", names[info.cls], n > 0 ? out : "-");
        }
        return 0;
    }
    fprintf(stderr, "usage: creds <device_id> <secret> <unix_s> | wrap\n");
    return 2;
}
